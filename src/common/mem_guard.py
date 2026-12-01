"""評価を流す前に、空きメモリがモデルに足りるかを確かめる(事前チェック)。

2026年11月30日、サーバの VM が VM ホストの OOM killer に落とされた。原因は
ローカルの LLM のメモリの使い方である。

- Ollama は `llama-server --no-mmap` で起動するので、**重みが匿名メモリに丸ごと
  写される**(qwen2.5:14b で実測 RssAnon 9.7 GB)。
- そのうえ、読んだモデルのファイルがページキャッシュに残る(同 10 GB)。
- `OLLAMA_KEEP_ALIVE`(既定5分)と `OLLAMA_MAX_LOADED_MODELS`(既定3)のため、
  別のモデルに替えると**前のモデルが載ったまま**になる。32b と 14b が重なって
  約51 GB に達したのが、落ちた直接の原因だった。
- ゲストは解放したページをホストに返さないので、VM の割り当て量が唯一の歯止めに
  なる(2026年12月1日に 62.7 GiB → 24 GiB に下げた)。

そこで、LLM を使う評価を流す前にこのモジュールで確かめ、足りなければ**流さずに
止める**。落ちてから気付くより、流す前に止まるほうがよい。
"""
from __future__ import annotations

import json
import urllib.request
from typing import Optional

#: 匿名メモリへの写しと、CPU 用の重みの詰め替えの分。モデルのファイルの大きさに掛ける
MODEL_SIZE_FACTOR = 1.3
#: OS・Claude Code・評価ハーネス自身の分
HEADROOM_BYTES = 2 * 1024**3
GIB = 1024**3


class NotEnoughMemory(RuntimeError):
    """空きメモリがモデルに足りない。評価を流さずに止める。"""


def _get_json(url: str, timeout: int = 5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (localhost)
        return json.loads(resp.read().decode("utf-8"))


def mem_available_bytes(path: str = "/proc/meminfo") -> Optional[int]:
    """`MemAvailable`(すぐ使える分。再利用できるキャッシュを含む)を返す。"""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def model_size_bytes(model: str, base_url: str) -> Optional[int]:
    """Ollama が持っているモデルのファイルの大きさを返す(分からなければ None)。"""
    try:
        tags = _get_json(f"{base_url.rstrip('/')}/api/tags")
    except Exception:
        return None
    for entry in tags.get("models") or []:
        if entry.get("name") == model or entry.get("model") == model:
            size = entry.get("size")
            return int(size) if size else None
    return None


def loaded_models(base_url: str) -> list[tuple[str, int]]:
    """いま載っているモデルと、その大きさ(`ollama ps` と同じ)。"""
    try:
        running = _get_json(f"{base_url.rstrip('/')}/api/ps")
    except Exception:
        return []
    out = []
    for entry in running.get("models") or []:
        name = entry.get("name") or entry.get("model") or "?"
        out.append((name, int(entry.get("size") or 0)))
    return out


def required_bytes(
    size: int,
    *,
    factor: float = MODEL_SIZE_FACTOR,
    headroom: int = HEADROOM_BYTES,
) -> int:
    return int(size * factor) + headroom


def check(
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    *,
    factor: float = MODEL_SIZE_FACTOR,
    headroom: int = HEADROOM_BYTES,
    verbose: bool = True,
) -> dict:
    """足りれば内訳を返し、足りなければ `NotEnoughMemory` を投げる。

    モデルの大きさや空きが分からないときは**止めない**(評価を流せなくなるのを
    避ける)。その場合は `checked: False` を返す。
    """
    from .ollama_client import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL

    model = model or DEFAULT_MODEL
    base_url = base_url or DEFAULT_OLLAMA_BASE_URL

    size = model_size_bytes(model, base_url)
    available = mem_available_bytes()
    if size is None or available is None:
        return {"checked": False, "model": model}

    need = required_bytes(size, factor=factor, headroom=headroom)
    info = {
        "checked": True,
        "model": model,
        "model_size_bytes": size,
        "required_bytes": need,
        "available_bytes": available,
        "loaded": loaded_models(base_url),
    }
    if available < need:
        others = [n for n, _ in info["loaded"] if n != model]
        hint = (
            f" いま載っているモデル({', '.join(others)})を "
            f"`ollama stop` で降ろすと空きが増える。"
            if others
            else ""
        )
        raise NotEnoughMemory(
            f"空きメモリが足りないので評価を流さない: モデル {model} "
            f"({size / GIB:.1f} GiB) には {need / GIB:.1f} GiB 要るが、"
            f"空きは {available / GIB:.1f} GiB しかない"
            f"(モデルの {factor} 倍＋余裕 {headroom / GIB:.0f} GiB)。{hint}"
        )
    if verbose:
        print(
            f"OK: 空きメモリ {available / GIB:.1f} GiB "
            f"(モデル {model} に要る見込み {need / GIB:.1f} GiB)"
        )
    return info


def release(model: Optional[str] = None, base_url: Optional[str] = None) -> bool:
    """モデルを降ろす(`keep_alive: 0`)。評価の終わりに呼ぶ。

    次の評価や他の作業のために、匿名メモリを返させる。失敗しても評価の結果には
    関係しないので、False を返すだけにする。
    """
    from .ollama_client import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL

    model = model or DEFAULT_MODEL
    base_url = (base_url or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
    body = json.dumps({"model": model, "keep_alive": 0}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30):  # noqa: S310 (localhost)
            return True
    except Exception:
        return False


def main(argv: Optional[list[str]] = None) -> int:
    """`python -m src.common.mem_guard [モデル名]`。足りなければ 1 を返す。"""
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    model = argv[0] if argv else None
    try:
        check(model)
    except NotEnoughMemory as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
