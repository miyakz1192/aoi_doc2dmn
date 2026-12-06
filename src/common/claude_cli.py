"""claude コマンドのヘッドレスモード(`claude -p`)への共通呼び出しヘルパー。

**第56回の目的は「読解の上限を測る」ことだけである。** 本番で使う LLM は
ローカルのモデル(Ollama)のままで、P11 は変えない。開発の反復は 14b で続ける。

API キーはサーバに置けないので、**ログイン済みの claude コマンド**を使う
(`claude auth status` の `authMethod` が `claude.ai`)。そのため次の制約がある。

- **temperature を指定できない。** 14b・32b は temperature 0.0 の決定論的デコードだが、
  こちらは同じ入力でも答えが揺れる余地がある。再現性の前提が違うことを記録しておく。
- **`--bare` は使えない。** ANTHROPIC_API_KEY か apiKeyHelper だけを見る指定なので、
  claude.ai のログインでは認証が通らない。代わりに個別の指定で同じ範囲を落とす
  (下記 `_base_args`)。
- **利用の上限(プラン)に当たりうる。** 当たったらそこで止め、理由を報告する。

ツールは `--tools ""` で全部落とし、作業用の空のディレクトリで動かすので、
ファイルの読み書きもコマンドの実行も起こらない。評価のプロンプトは
`--system-prompt` で Claude Code 自身のシステムプロンプトを差し替えて渡す。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from typing import Optional

#: `--model` に渡す既定。別名で最新の Sonnet を指す
DEFAULT_CLAUDE_MODEL = "sonnet"

#: 評価のプロンプトを渡すときのシステムプロンプト。Claude Code 自身の
#: システムプロンプト(作業の進め方・ツールの使い方)を丸ごと差し替える
SYSTEM_PROMPT = (
    "あなたは条文から情報を取り出して JSON を返す変換器である。"
    "渡された指示にそのまま従い、JSON オブジェクトだけを返す。"
    "前置きも説明も、コードブロックの印も付けない。"
)


class ClaudeCliError(Exception):
    pass


class ClaudeCliLimitReached(ClaudeCliError):
    """プランの利用の上限に当たった(無理に再開しない。報告して止まる)。"""


def _base_args(model: str) -> list[str]:
    """ツールも設定も落とした、1回で終わる呼び出しの引数。"""
    return [
        "claude",
        "-p",
        "--model",
        model,
        # 答えを機械で取り出すため
        "--output-format",
        "json",
        # ツールを全部落とす(ファイルの読み書き・コマンドの実行をさせない)
        "--tools",
        "",
        # 何かが許可を求めてきたら、聞かずに拒否する
        "--permission-prompts",
        "none",
        # スキルとコマンド、MCP、ユーザ/プロジェクトの設定を読まない
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        # 75回呼ぶので、セッションをディスクに残さない
        "--no-session-persistence",
        # Claude Code 自身のシステムプロンプトを、評価用に差し替える
        "--system-prompt",
        SYSTEM_PROMPT,
    ]


_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def extract_json_object(text: str) -> dict:
    """答えの文字列から JSON オブジェクトを取り出す。

    `--system-prompt` で「JSON だけを返す」と指示しているが、前置きや
    コードブロックの印が付く余地は残るので、そこも剥がす。
    """
    candidates: list[str] = [text.strip()]
    m = _FENCE.search(text)
    if m:
        candidates.insert(0, m.group(1))
    # 最初の `{` から最後の `}` まで
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for cand in candidates:
        try:
            parsed = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ClaudeCliError(f"答えから JSON を取り出せなかった: {text[:300]!r}")


def call_claude_cli_json(
    prompt: str,
    model: str = DEFAULT_CLAUDE_MODEL,
    timeout: int = 600,
    cwd: Optional[str] = None,
) -> tuple[dict, dict]:
    """`claude -p` を1回呼び、(取り出した JSON, 呼び出しの記録) を返す。

    記録には所要時間・トークン数・費用の見込みが入る(プランの利用なので、費用は
    目安の値である)。
    """
    args = _base_args(model) + [prompt]
    workdir = cwd
    tmp: Optional[tempfile.TemporaryDirectory] = None
    if workdir is None:
        # 空のディレクトリで動かす。CLAUDE.md も読む対象のファイルも無い
        tmp = tempfile.TemporaryDirectory(prefix="aoi_claude_cli_")
        workdir = tmp.name
    try:
        env = dict(os.environ)
        # 親の Claude Code の文脈を持ち込まない
        env.pop("CLAUDE_CODE_SIMPLE", None)
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=workdir,
                env=env,
            )
        except subprocess.TimeoutExpired as e:
            raise ClaudeCliError(f"claude -p が {timeout} 秒で終わらなかった") from e
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-500:]
            if _looks_like_limit(tail):
                raise ClaudeCliLimitReached(tail)
            raise ClaudeCliError(
                f"claude -p が失敗した(終了コード {proc.returncode}): {tail!r}"
            )
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise ClaudeCliError(
                f"claude -p の出力が JSON ではない: {proc.stdout[:300]!r}"
            ) from e
        if envelope.get("is_error"):
            detail = str(envelope.get("result") or envelope.get("api_error_status") or "")
            if _looks_like_limit(detail):
                raise ClaudeCliLimitReached(detail)
            raise ClaudeCliError(f"claude -p がエラーを返した: {detail[:300]!r}")
        usage = envelope.get("usage") or {}
        record = {
            "duration_ms": envelope.get("duration_ms"),
            "cost_usd": envelope.get("total_cost_usd"),
            "input_tokens": usage.get("input_tokens"),
            "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "stop_reason": envelope.get("stop_reason"),
            "num_turns": envelope.get("num_turns"),
        }
        return extract_json_object(envelope.get("result") or ""), record
    finally:
        if tmp is not None:
            tmp.cleanup()


_LIMIT_WORDS = (
    "usage limit",
    "rate limit",
    "quota",
    "利用の上限",
    "上限に達し",
    "429",
)


def _looks_like_limit(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in _LIMIT_WORDS)
