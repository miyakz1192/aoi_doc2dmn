"""あおい役の回答者(R14。第98回 パートC)。**ここだけが LLM を呼ぶ。**

実行時の判定（`decide.py`）は LLM を呼ばない（R2・R3）。LLM が受け持つのは
**用紙を埋めること**だけで、判定は LLM を使わない部品が行う。

- 1回の呼び出しで**1項目**を尋ねる（プロンプトは第98回 付録3）
- **見せないもの**：条文、決定表、結論、`expected`、正解の答え、値の関係、
  英語の fact 名。値は表の値のまま見せ、`display_values` にあるものだけ言い換える
  （記録は元の値で残す）
- 読めない答え・答えの抜け・一覧に無い語・3つ以外の答えは**「分からない」**とみなし、
  件数を種類ごとに記録する。比較型の項目では、値を渡さない（欠けとして人に回る）
"""
from __future__ import annotations

from typing import Optional, Protocol

from src.stage3_generate.ir_schema import OTHER_VALUE

from .aoi_answers import Question
from .values import NO, UNKNOWN, YES

#: 答えてよい3つ
ANSWERS = (YES, NO, UNKNOWN)
#: 比較型の項目で「決められない」を選ぶための語
UNKNOWN_CHOICE = UNKNOWN
#: 用紙に並ぶ「その他」の説明文
OTHER_QUESTION = "上のどれにも当たらないものもある"

#: 読めなかった答えの種類（件数を記録する。第98回 パートC4）
ISSUE_UNREADABLE = "unreadable"  # JSON として読めない・辞書でない
ISSUE_MISSING = "missing_answer"  # その値への答えが無い
ISSUE_UNLISTED = "unlisted_key"  # 用紙に無い語への答え
ISSUE_BAD_ANSWER = "bad_answer"  # 3つ以外の答え
ISSUE_KINDS = (ISSUE_UNREADABLE, ISSUE_MISSING, ISSUE_UNLISTED, ISSUE_BAD_ANSWER)


class Responder(Protocol):
    """あおい役。プロンプトを渡すと JSON の答えを返す。

    `context` は `{"item", "question"}`（偽のあおい役が、どの項目かを知るために使う。
    LLM の回答者は使わない）。
    """

    def answer(self, prompt: str, context: dict) -> dict: ...


def build_prompt(question: Question, action: str, text: str) -> str:
    """1項目を尋ねるプロンプト（第98回 付録3）。"""
    if not question.passthrough:
        return _comparison_prompt(question, action, text)
    values = [v for v in question.values if v != OTHER_VALUE]
    lines = [f"- {question.shown(v)}" for v in values]
    note = f"。{question.other_note}" if question.other_note else ""
    lines.append(f"- {OTHER_VALUE}（{OTHER_QUESTION}{note}）")
    shape = "、".join(
        [f'"{question.shown(v)}": "…"' for v in values] + [f'"{OTHER_VALUE}": "…"']
    )
    return (
        "あなたは会社で働く「あおい」です。これから行うことについて、質問に答えて"
        "ください。\n下の状況に書かれていることだけを根拠にしてください。\n\n"
        f"行うこと（行為）：{action}\n"
        f"状況：{text}\n\n"
        f"質問：「{question.label}」について、次の1つずつに「{YES}」「{NO}」"
        f"「{UNKNOWN}」のどれかで答えてください。\n"
        + "\n".join(lines)
        + "\n\n答え方：\n"
        f"- {YES}：状況に当てはまる。\n"
        f"- {NO}：当てはまらない。または、この質問がこの行為に関係しない。\n"
        f"- {UNKNOWN}：この行為に関係するのに、状況からは決められない。\n"
        f"- 複数が「{YES}」になってよい。\n"
        f"- 値がすべて「{NO}」なら、「{OTHER_VALUE}」は「{YES}」。\n\n"
        "JSON だけを返してください：{" + shape + "}"
    )


def _comparison_prompt(question: Question, action: str, text: str) -> str:
    """1つ選ぶ項目（比較型）のプロンプト（第98回 付録3 の後半）。"""
    lines = [f"- {question.shown(v)}" for v in question.values]
    lines.append(f"- {UNKNOWN_CHOICE}")
    return (
        "あなたは会社で働く「あおい」です。これから行うことについて、質問に答えて"
        "ください。\n下の状況に書かれていることだけを根拠にしてください。\n\n"
        f"行うこと（行為）：{action}\n"
        f"状況：{text}\n\n"
        f"質問：「{question.label}」について、次から1つだけ選んでください。\n"
        + "\n".join(lines)
        + "\n\n答え方：\n"
        "- 状況に書かれていることだけを根拠にしてください。\n"
        f"- 状況からは決められないときは「{UNKNOWN_CHOICE}」を選んでください。\n\n"
        'JSON だけを返してください：{"答え": "…"}'
    )


def parse_answer(raw, question: Question) -> tuple[Optional[object], list[dict]]:
    """生の答えを、用紙の形に直す。読めない分は「分からない」にする。

    戻り値は `(答え, 読めなかったものの記録)`。passthrough は値ごとの辞書、
    比較型は値1つ（`None` なら値を渡さない）である。
    """
    issues: list[dict] = []
    if not isinstance(raw, dict):
        issues.append({"kind": ISSUE_UNREADABLE, "raw": str(raw)[:200]})
        raw = {}
    if not question.passthrough:
        got = raw.get("答え")
        value = question.value_of_shown(str(got)) if got is not None else None
        if got is None:
            issues.append({"kind": ISSUE_MISSING, "value": "答え"})
        elif str(got) == UNKNOWN_CHOICE:
            pass  # 「分からない」。値を渡さない（欠けとして人に回る）
        elif value is None:
            issues.append({"kind": ISSUE_UNLISTED, "value": str(got)[:100]})
        if str(got) == UNKNOWN_CHOICE:
            value = None
        return value, issues
    # 用紙に無い語への答えは使わない（記録だけ残す）
    known = {question.shown(v): v for v in question.values}
    for key in raw:
        if str(key) not in known and str(key) not in question.values:
            issues.append({"kind": ISSUE_UNLISTED, "value": str(key)[:100]})
    answer: dict[str, str] = {}
    for value in question.values:
        got = raw.get(question.shown(value), raw.get(value))
        if got is None:
            issues.append({"kind": ISSUE_MISSING, "value": value})
            answer[value] = UNKNOWN
            continue
        got = str(got).strip()
        if got not in ANSWERS:
            issues.append({"kind": ISSUE_BAD_ANSWER, "value": value, "raw": got[:100]})
            answer[value] = UNKNOWN
            continue
        answer[value] = got
    return answer, issues


class OllamaResponder:
    """ローカルのモデル（Ollama）であおい役を務める（P11。既定は 14b）。"""

    def __init__(
        self,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 600,
        temperature: float = 0.0,
    ) -> None:
        from src.common.ollama_client import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL

        self.model = model or DEFAULT_MODEL
        self.base_url = (base_url or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.temperature = temperature

    def answer(self, prompt: str, context: Optional[dict] = None) -> dict:
        from src.common.ollama_client import OllamaCallError, call_ollama_json

        try:
            return call_ollama_json(
                prompt,
                model=self.model,
                base_url=self.base_url,
                timeout=self.timeout,
                temperature=self.temperature,
            )
        except OllamaCallError as exc:
            # 読めない答えとして記録し、流しは続ける（「分からない」とみなす）
            return {"_error": str(exc)[:300]}


class GoldResponder:
    """偽のあおい役：正解の答えをそのまま返す（流しの確かめ用。LLM を呼ばない）。

    `gold_of(item)` は、その件の正解の答え（用紙の形）を返す呼び出し可能オブジェクト。
    返すキーは**見せた語**にして、言い換え（`display_values`）の道も通す。
    """

    def __init__(self, gold_of) -> None:
        self.gold_of = gold_of

    def answer(self, prompt: str, context: Optional[dict] = None) -> dict:
        context = context or {}
        question: Question = context["question"]
        gold = self.gold_of(context["item"])
        got = gold.get(question.variable)
        if not question.passthrough:
            return {} if got is None else {"答え": question.shown(str(got))}
        if not isinstance(got, dict):
            return {}
        return {question.shown(k): v for k, v in got.items()}


class UnsureResponder:
    """偽のあおい役：すべて「分からない」と返す（不合格になることの確かめ用）。"""

    def answer(self, prompt: str, context: Optional[dict] = None) -> dict:
        question: Question = (context or {})["question"]
        if not question.passthrough:
            return {"答え": UNKNOWN_CHOICE}
        return {question.shown(v): UNKNOWN for v in question.values}
