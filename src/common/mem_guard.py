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
  なる。2026年12月4日に割り当てを 62.75 GiB → 33.26 GiB に下げ、バルーンの
  free page reporting も入れた。これで**割り当てそのものが歯止め**になっている。
- 2026年12月13日、ホストの別の VM に 8 GiB 戻すため、割り当てを 33.26 GiB →
  23.46 GiB(24 GiB)に下げた。**自己規制の上限(既定 32 GiB)は割り当てより大きいので
  無効**になり(`usable_bytes` が `budget=None` を返す)、歯止めは割り当てだけになる。
  14b は要る見込み 12.9 GiB に対して空き 22.1 GiB で通り、**32b は要る見込み
  26.7 GiB で割り当てを超えるので必ず止まる**(狙いどおり)。
- **残る弱み**: `check` は「これから使うモデルがすでに載っている」分を差し引かない。
  前の評価の直後(`OLLAMA_KEEP_ALIVE` の既定は5分)に次を始めると、空きが約 12 GiB に
  下がって要る見込みを下回り、載っているのに「足りない」で止まる。`ollama stop` を
  先に打つか5分待てばよい。差し引く直しは次の回の宿題。

そこで、LLM を使う評価を流す前にこのモジュールで確かめ、足りなければ**流さずに
止める**。落ちてから気付くより、流す前に止まるほうがよい。

ただし、**ゲストの空きだけを見ても VM ホストは守れない**。VM の割り当てがホストの
実メモリより大きいままだと、ゲストから見た空きは十分に見えるのに、ホストには無い。
そのため、ゲスト自身が使う上限(`DEFAULT_BUDGET_GIB`。環境変数
`AOI_MEM_BUDGET_GIB` で変えられる)を決めて自己規制する。割り当てがこの上限より
小さい VM では、割り当てのほうが効く(上限は何もしない)。

同じ理由で、`OLLAMA_MAX_LOADED_MODELS` を 1 にできない(systemd の設定に sudo が
要る)間は、このモジュールが**要らないモデルを先に降ろす**。32b と 14b が同時に
載ったのが落ちた直接の原因なので、ここを塞ぐ。
"""
from __future__ import annotations

import json
import urllib.request
from typing import Optional

#: 匿名メモリへの写しと、CPU 用の重みの詰め替えの分。モデルのファイルの大きさに掛ける。
#: 実測は 14b が 1.15 倍(9.65 GiB / 8.38 GiB)、32b が 1.12 倍(19.74 GiB / 17.7 GiB)で、
#: 1.3 は安全側に多めである(落とすより止めるほうがよい)
MODEL_SIZE_FACTOR = 1.3
#: OS・Claude Code・評価ハーネス自身の分
HEADROOM_BYTES = 2 * 1024**3
#: ゲスト内で使ってよい上限(GiB)。VM ホストの実メモリを守るための自己規制。
#: 2026年12月1日の検討で、他の VM の実使用(約16 GiB)とホストの分を引いて決めた。
#: VM の割り当てがこれより小さければ、割り当てのほうが効く
DEFAULT_BUDGET_GIB = 32
#: 上限を変える環境変数(GiB。`0` を渡すと上限なし＝割り当てだけを見る)
BUDGET_ENV = "AOI_MEM_BUDGET_GIB"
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


def mem_total_bytes(path: str = "/proc/meminfo") -> Optional[int]:
    """`MemTotal`(VM の割り当て)を返す。"""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def budget_bytes() -> Optional[int]:
    """ゲスト内で使ってよい上限(バイト)。上限なしなら None。"""
    import os

    raw = os.environ.get(BUDGET_ENV)
    gib = DEFAULT_BUDGET_GIB
    if raw is not None:
        try:
            gib = float(raw)
        except ValueError:
            gib = DEFAULT_BUDGET_GIB
    if gib <= 0:
        return None
    return int(gib * GIB)


def usable_bytes(total: Optional[int], available: int) -> tuple[int, Optional[int]]:
    """モデルに回せる分と、効いている上限を返す。

    上限の中の残りは「上限 −(いま使っている分)」で見る。いま使っている分は
    `MemTotal − MemAvailable`(匿名メモリなど、取り返せない分)である。
    """
    budget = budget_bytes()
    if budget is None or total is None or budget >= total:
        return available, None
    used = max(total - available, 0)
    return max(min(available, budget - used), 0), budget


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


def release_others(model: str, base_url: str) -> list[str]:
    """これから使うモデル以外を降ろす(`OLLAMA_MAX_LOADED_MODELS` の代わり)。"""
    dropped = []
    for name, _size in loaded_models(base_url):
        if name != model and release(name, base_url):
            dropped.append(name)
    return dropped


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
    drop_others: bool = True,
    verbose: bool = True,
) -> dict:
    """足りれば内訳を返し、足りなければ `NotEnoughMemory` を投げる。

    `drop_others` が真なら、これから使うモデル以外を先に降ろす(落ちた直接の原因は
    32b と 14b が同時に載ったことだった)。

    モデルの大きさや空きが分からないときは**止めない**(評価を流せなくなるのを
    避ける)。その場合は `checked: False` を返す。
    """
    from .ollama_client import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL

    model = model or DEFAULT_MODEL
    base_url = base_url or DEFAULT_OLLAMA_BASE_URL

    dropped: list[str] = []
    if drop_others:
        dropped = release_others(model, base_url)
        if dropped and verbose:
            print(f"要らないモデルを降ろした: {', '.join(dropped)}")

    size = model_size_bytes(model, base_url)
    available = mem_available_bytes()
    total = mem_total_bytes()
    if size is None or available is None:
        return {"checked": False, "model": model, "dropped": dropped}

    usable, budget = usable_bytes(total, available)
    need = required_bytes(size, factor=factor, headroom=headroom)
    info = {
        "checked": True,
        "model": model,
        "model_size_bytes": size,
        "required_bytes": need,
        "available_bytes": available,
        "usable_bytes": usable,
        "budget_bytes": budget,
        "loaded": loaded_models(base_url),
        "dropped": dropped,
    }
    if usable < need:
        others = [n for n, _ in info["loaded"] if n != model]
        hint = (
            f" いま載っているモデル({', '.join(others)})を "
            f"`ollama stop` で降ろすと空きが増える。"
            if others
            else ""
        )
        limit = (
            f"自己規制の上限 {budget / GIB:.0f} GiB の中で使える分は "
            f"{usable / GIB:.1f} GiB しかない"
            if budget is not None
            else f"空きは {usable / GIB:.1f} GiB しかない"
        )
        raise NotEnoughMemory(
            f"空きメモリが足りないので評価を流さない: モデル {model} "
            f"({size / GIB:.1f} GiB) には {need / GIB:.1f} GiB 要るが、{limit}"
            f"(モデルの {factor} 倍＋余裕 {headroom / GIB:.0f} GiB)。{hint}"
        )
    if verbose:
        scope = (
            f"上限 {budget / GIB:.0f} GiB の中で使える分 {usable / GIB:.1f} GiB"
            if budget is not None
            else f"空きメモリ {usable / GIB:.1f} GiB"
        )
        print(f"OK: {scope}（モデル {model} に要る見込み {need / GIB:.1f} GiB）")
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
