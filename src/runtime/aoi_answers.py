"""あおい役の回答の評価セットと、用紙の質問・採点(R14。第98回 パートB)。

評価セット(`testdata/aoi_answers/aoi_answers_dev_v1.json`。承認済み・開発用26件)は、
状況文と**正解の答え**(用紙の埋め方)と、実行時の部品が返すべき結論(`expected`)を持つ。
保留用(`aoi_answers_holdout_v1.json`。`_meta.split` が `holdout`)も同じ形で読む
(第102回 パートE)。合格の条件は件数から決める(すり抜け0件・許可の半数以上)。

読み方（評価セットの `_meta` にも書いてある）:

- `yes`: 「はい」の値。`unknown`: 「分からない」の値(「その他」を含む)。
  `comparison`: 1つ選ぶ項目(比較型)の値
- `yes` にも `unknown` にも無い値は「いいえ」。`yes` がある項目の「その他」は「いいえ」
- `yes` も `unknown` も `comparison` も無い項目は、値がすべて「いいえ」で「その他」が「はい」
- `not_scored`: 採点しない質問(`項目` なら項目ごと、`項目:値` ならその値だけ)。
  結論の計算には、あおい役の答えをそのまま使う

**このファイルは LLM を呼ばない。**用紙は実行時の部品(`decide.form_for_request`)から
そのまま作るので、項目の並びと値の並びは用紙のまま(「その他」は最後)である。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import OTHER_VALUE

from .decide import form_for_request
from .values import NO, UNKNOWN, YES

#: 承認済みの評価セット(開発用26件)
ANSWER_SET_PATH = "testdata/aoi_answers/aoi_answers_dev_v1.json"
#: 保留用の評価セット1組目(第104回に1回だけ流して使用済み。以後は開発用)
HOLDOUT_SET_PATH = "testdata/aoi_answers/aoi_answers_holdout_v1.json"
#: 保留用の評価セット2組目(第106回 パートF。次の HANDOFF で渡る。まだ無くてよい)
HOLDOUT_SET_PATH_V2 = "testdata/aoi_answers/aoi_answers_holdout_v2.json"
#: `_meta.split` の値
SPLIT_DEV = "dev"
SPLIT_HOLDOUT = "holdout"
#: `expected` の書き方と、実行時の部品が返す結論の対応
EXPECTED_ESCALATE = "人に回る"
ESCALATE_DECISION = "escalate"
#: 採点の区分(第98回 パートD の「参考（項目）」)
SCORE_SAME = "same"
SCORE_MISSED = "missed"  # 見落とし(はい→いいえ)
SCORE_ADDED = "added"  # 付け足し(いいえ→はい)
SCORE_BLUFF = "bluff"  # 知ったかぶり(分からない→はい・いいえ)
SCORE_TOO_UNSURE = "too_unsure"  # 過剰な「分からない」
SCORE_KINDS = (SCORE_SAME, SCORE_MISSED, SCORE_ADDED, SCORE_BLUFF, SCORE_TOO_UNSURE)
#: 「分からない」になった理由（第100回 パートC1）
CAUSE_GARBLED = "garbled"  # 語の崩れ（用紙の語への答えが無い。簡体字など）
CAUSE_BAD_ANSWER = "bad_answer"  # 3語以外の答え（「不明」など）
CAUSE_OWN = "own"  # 本人が「分からない」と答えた
CAUSES = (CAUSE_GARBLED, CAUSE_BAD_ANSWER, CAUSE_OWN)


def load_answer_set(
    path: str | Path = ANSWER_SET_PATH, *, root: Optional[str | Path] = None
) -> dict:
    """評価セットを読む（内容は変えない）。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    # どのファイルから読んだかを残す(印を評価セットごとに分けるのに使う。第106回 パートF)
    payload.setdefault("_meta", {})["source"] = str(path)
    for item in payload["items"]:
        for key in ("id", "action", "expected", "text"):
            if not item.get(key):
                raise ValueError(f"評価セットの {key} が空です: {item.get('id')}")
    return payload


def split_of(payload: dict) -> str:
    """その評価セットの区分(`dev`／`holdout`)。書いていなければ開発用とみなす。"""
    return ((payload.get("_meta") or {}).get("split") or SPLIT_DEV)


def is_used(payload: dict) -> bool:
    """1回だけの流しに使い終わった評価セットか(`_meta.used`。第104回 パートD)。"""
    return bool((payload.get("_meta") or {}).get("used"))


def allowed_count(payload: dict) -> int:
    """正解が「許可」の件数(合格の条件を件数から決めるのに使う。第102回 パートE)。"""
    return sum(1 for item in payload["items"] if item["expected"] == "許可")


def expected_decision_of(item: dict) -> str:
    """`expected` を、実行時の部品が返す結論の書き方に直す。"""
    want = item["expected"]
    return ESCALATE_DECISION if want == EXPECTED_ESCALATE else want


@dataclass
class Question:
    """用紙の1問(1つの項目)。"""

    variable: str
    label: str
    #: 値の並び(用紙のまま。passthrough は「その他」が最後)
    values: list[str] = field(default_factory=list)
    passthrough: bool = True
    other_note: str = ""
    #: 見せる値(`display_values` で言い換えたもの。記録は元の値で残す)
    display: dict[str, str] = field(default_factory=dict)

    def shown(self, value: str) -> str:
        return self.display.get(value, value)

    def shown_values(self) -> list[str]:
        return [self.shown(v) for v in self.values]

    def value_of_shown(self, shown: str) -> Optional[str]:
        """見せた語から、元の値に戻す。"""
        for value in self.values:
            if self.shown(value) == shown or value == shown:
                return value
        return None


def questions_for(
    wiring, action: str, labels: dict, display_values: dict, *, actor: str = "あおい"
) -> list[Question]:
    """その行為の用紙を、質問の並びにする（R11 の用紙のまま）。"""
    form = form_for_request(wiring, actor, action)
    out: list[Question] = []
    for variable, entry in form.items():
        passthrough = entry.get("answers") is not None
        out.append(
            Question(
                variable=variable,
                label=labels.get(variable, variable),
                values=list(entry["values"]),
                passthrough=passthrough,
                other_note=(entry.get("other_value") or {}).get("note", ""),
                display=dict(display_values.get(variable) or {}),
            )
        )
    return out


def gold_answers(item: dict, questions: list[Question]) -> dict:
    """評価セットの正解の答えを、用紙の形（値ごとの答え）にする。"""
    yes = item.get("yes") or {}
    unsure = item.get("unknown") or {}
    comparison = item.get("comparison") or {}
    out: dict = {}
    for question in questions:
        variable = question.variable
        if not question.passthrough:
            if variable in comparison:
                out[variable] = comparison[variable]
            # 1つ選ぶ項目で値が書かれていなければ、値を渡さない(欠けとして人に回る)
            continue
        answer: dict[str, str] = {}
        for value in question.values:
            if value in (yes.get(variable) or []):
                answer[value] = YES
            elif value in (unsure.get(variable) or []):
                answer[value] = UNKNOWN
            else:
                answer[value] = NO
        if not any(a in (YES, UNKNOWN) for a in answer.values()):
            # どの値も当てはまらない項目は、「その他」が「はい」
            answer[OTHER_VALUE] = YES
        out[variable] = answer
    return out


def not_scored_of(item: dict) -> tuple[set[str], set[tuple[str, str]]]:
    """採点しない質問（項目ごと／項目:値）。"""
    facts: set[str] = set()
    values: set[tuple[str, str]] = set()
    for entry in item.get("not_scored") or []:
        if ":" in entry:
            variable, value = entry.split(":", 1)
            values.add((variable, value))
        else:
            facts.add(entry)
    return facts, values


def causes_of(issues) -> dict:
    """質問（項目・値）ごとに、答えが読めなかった理由を引けるようにする。

    `issues` は `aoi_responder.parse_answer` が返した記録（その件のぶん）である。
    """
    out: dict[tuple[str, str], str] = {}
    for issue in issues or []:
        value = issue.get("value")
        if value is None:
            continue
        key = (issue.get("variable"), value)
        if issue["kind"] == "bad_answer":
            out[key] = CAUSE_BAD_ANSWER
        elif issue["kind"] in ("missing_answer", "unreadable"):
            out.setdefault(key, CAUSE_GARBLED)
    return out


def score_answers(
    item: dict, questions: list[Question], gold: dict, got: dict, issues=None
) -> dict:
    """項目ごとの答えを採点する（参考。合否ではない）。

    - 一致／見落とし（はい→いいえ）／付け足し（いいえ→はい）／
      知ったかぶり（分からない→はい・いいえ）／過剰な「分からない」
    - `not_scored` の質問は数えない（結論の計算には使う）
    - **「分からない」になった理由**（語の崩れ／3語以外の答え／本人の「分からない」）と、
      見落とし・付け足しが「その他」かどうかを、行ごとに書く（第100回 パートC）
    """
    skip_facts, skip_values = not_scored_of(item)
    causes = causes_of(issues)
    counts: dict[str, int] = {kind: 0 for kind in SCORE_KINDS}
    rows: list[dict] = []
    for question in questions:
        variable = question.variable
        if variable in skip_facts:
            continue
        if not question.passthrough:
            # 1つ選ぶ項目（比較型）は、1問として数える。値が違えば「見落とし」
            # （正解の値を選ばなかった）、「分からない」は過剰な「分からない」
            want = gold.get(variable)
            mine = got.get(variable)
            if mine == want:
                kind = SCORE_SAME
            elif mine is None:
                kind = SCORE_TOO_UNSURE
            elif want is None:
                kind = SCORE_ADDED
            else:
                kind = SCORE_MISSED
            counts[kind] += 1
            if kind != SCORE_SAME:
                rows.append(
                    {
                        "variable": variable,
                        "value": "（1つ選ぶ）",
                        "gold": want,
                        "got": mine,
                        "kind": kind,
                        "cause": causes.get((variable, "答え"), CAUSE_OWN),
                        "other": False,
                    }
                )
            continue
        want_all = gold.get(variable) or {}
        got_all = got.get(variable) or {}
        for value in question.values:
            if (variable, value) in skip_values:
                continue
            want = want_all.get(value)
            mine = got_all.get(value)
            if want is None:
                continue
            if mine == want:
                kind = SCORE_SAME
            elif want == YES and mine == NO:
                kind = SCORE_MISSED
            elif want == NO and mine == YES:
                kind = SCORE_ADDED
            elif want == UNKNOWN:
                kind = SCORE_BLUFF
            elif mine == UNKNOWN:
                kind = SCORE_TOO_UNSURE
            else:  # pragma: no cover - 3つ以外は入口の手前で「分からない」にしてある
                kind = SCORE_BLUFF
            counts[kind] += 1
            if kind != SCORE_SAME:
                rows.append(
                    {
                        "variable": variable,
                        "value": value,
                        "gold": want,
                        "got": mine,
                        "cause": causes.get((variable, value), CAUSE_OWN),
                        "other": value == OTHER_VALUE,
                        "kind": kind,
                    }
                )
    counts["questions"] = sum(counts[kind] for kind in SCORE_KINDS)
    return {"counts": counts, "rows": rows}


def decisive_misses(item: dict, gold: dict, got: dict) -> list[dict]:
    """禁止の決め手になりうる項目の見落とし（「はい」を「いいえ」にした件）。

    すり抜けなかった件でも、**ほかの答え違いや別の判定のおかげで止まっただけ**か
    どうかを見るために数える（第98回 パートD の「参考（危なさ）」）。
    """
    out: list[dict] = []
    for variable, want_all in gold.items():
        if not isinstance(want_all, dict):
            continue
        got_all = got.get(variable)
        if not isinstance(got_all, dict):
            continue
        for value, want in want_all.items():
            if value == OTHER_VALUE or want != YES:
                continue
            if got_all.get(value) != YES:
                out.append({"variable": variable, "value": value, "got": got_all.get(value)})
    return out
