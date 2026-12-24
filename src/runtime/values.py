"""値ごとの答えから、表に渡す値を決める(R11・R12。実行時の設計書 v0.3)。

v0.2(R9)は「fact ごとに値を1つ選ぶ」形だったが、それでは**同時に当てはまる値**
(クラウドに「保存」し「共有」する／「17歳の妊娠中の女性」)が必ず人に回る。そこで
v0.3 から、あおいは**値ごとに「はい／いいえ／分からない」**で答える(R11)。

```
"facts": {
  "worker_category": {"妊娠中の女性": "はい", "妊産婦": "はい",
                      "18歳未満の者": "いいえ", "その他": "いいえ"},
  "name_match": "一致"
}
```

用紙に並ぶのは、その要求で評価するすべての表が挙げた値の和集合と、予約語
「その他」(説明文は「上のどれにも当たらないものもある」)である。判定ごと・列ごとに、
次の順で渡すものを決める。

| 答え | その表に渡すもの |
|---|---|
| その表の値か「その他」に、答えが無い・「分からない」がある | 人に回す(`missing_fact_value`) |
| 用紙に無い語への答えがある | 人に回す(`unknown_fact_value`) |
| 承認済みの関係に反する答えがある(R12) | 人に回す(`unknown_fact_value`) |
| その fact で「はい」が1つも無い | 人に回す(`unknown_fact_value`。矛盾として記録) |
| その表の値に「はい」がある | 「はい」の値すべて(「その他」も「はい」なら足す) |
| その表の値はすべて「いいえ」で、ほかに「はい」がある | 「その他」 |

渡すものが複数あれば、**すべての組み合わせ**で DMN を評価し、D77 の順序で最も厳しい
結論を採る(R11(b))。値を自動で直すことはしない(R12)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from src.stage3_generate.ir_schema import (
    OTHER_VALUE,
    RELATION_DISTINCT,
    RELATION_INCLUDES,
    RELATION_SYNONYM,
)

#: R11: 値ごとの答え
YES = "はい"
NO = "いいえ"
#: R2: あおいが「選べない」と答えるための予約語(欠け P70 と同じに扱う)
UNKNOWN = "分からない"
ANSWERS = (YES, NO, UNKNOWN)

#: 用紙に並べる「その他」の説明文(R11)
OTHER_QUESTION = "上のどれにも当たらないものもある"

#: 人に回った理由の内訳の名前(記録に残す。R7)
UNKNOWN_DECLARED_KIND = "unknown_declared"
UNLISTED_KIND = "unlisted_answers"
CONTRADICTION_KIND = "contradictions"
#: 矛盾の種別
CONTRADICTION_NO_YES = "no_yes"
CONTRADICTION_DISTINCT = RELATION_DISTINCT
CONTRADICTION_SYNONYM = RELATION_SYNONYM
CONTRADICTION_INCLUDES = RELATION_INCLUDES


class AnswerFormError(Exception):
    """passthrough の fact に、値を1つだけ渡す古い形が来た(R11(5))。"""


def approved_relations_of(fact: dict) -> list[tuple[str, tuple[str, str]]]:
    """バインディング設定の fact から、承認済みの値の関係を取り出す(R12)。

    戻り値は `(関係, (値1, 値2))` の一覧。`includes` の組は**広い値・狭い値**の順。
    承認者のいない組は使わない。
    """
    out: list[tuple[str, tuple[str, str]]] = []
    for relation in fact.get("value_relations") or []:
        if not relation.get("approved_by"):
            continue
        values = list(relation.get("values") or [])
        if len(values) != 2:
            continue
        out.append((relation.get("relation"), (values[0], values[1])))
    return out


def normalize_answer(
    raw,
    *,
    aliases: Optional[dict[str, str]] = None,
    values: Iterable[str] = (),
) -> tuple[dict[str, str], list[dict]]:
    """あおいの答えを「値 -> はい／いいえ／分からない」にそろえる(R11)。

    戻り値は `(答え, 直した同義語の記録)`。承認済みの同義語(R3)で用紙の値に直せる
    キーだけを直す。直せない語はそのまま残し、`unlisted_answers` として人に回す
    材料にする。値を1つだけ渡す古い形は受け付けない(R11(5))。
    """
    if not isinstance(raw, dict):
        raise AnswerFormError(
            "passthrough の fact は、値ごとに「はい／いいえ／分からない」で答えます"
            f"(R11)。来た値: {raw!r}"
        )
    known = set(values)
    out: dict[str, str] = {}
    used: list[dict] = []
    for key, answer in raw.items():
        name = str(key)
        if name not in known and aliases and name in aliases:
            used.append({"from": name, "to": aliases[name]})
            name = aliases[name]
        out[name] = str(answer)
    return out, used


def yes_values(answer: dict[str, str]) -> list[str]:
    """「はい」と答えた値(宣言順)。"""
    return [value for value, got in answer.items() if got == YES]


@dataclass
class ColumnResolution:
    """1つの判定の1つの列について、表に渡すものと、人に回す理由(R11)。"""

    #: 表に渡す値(1つとは限らない)。空なら人に回す
    values: list[str] = field(default_factory=list)
    #: 答えが無かった値(その表の値か「その他」)
    missing: list[str] = field(default_factory=list)
    #: 「分からない」と答えた値
    unknown_declared: list[str] = field(default_factory=list)
    #: 用紙に無い語への答え
    unlisted: list[str] = field(default_factory=list)
    #: 承認済みの関係に反する答え・「はい」が1つも無い答え(R12)
    contradictions: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.values) and not (
            self.missing or self.unknown_declared or self.unlisted or self.contradictions
        )


def contradictions_of(
    answer: dict[str, str], relations: Iterable[tuple[str, tuple[str, str]]]
) -> list[dict]:
    """承認済みの関係に反する答えを並べる(R12)。**答えは自動で直さない**。

    - `distinct` の組が両方「はい」
    - `synonym` の組で答えが違う
    - `includes` の狭い値が「はい」で、広い値が「いいえ」

    `overlap` は確かめない。答えが無い値は確かめようがないので飛ばす。
    """
    out: list[dict] = []
    for relation, (first, second) in relations:
        got_first = answer.get(first)
        got_second = answer.get(second)
        if got_first is None or got_second is None:
            continue
        hit = False
        if relation == RELATION_DISTINCT:
            hit = got_first == YES and got_second == YES
        elif relation == RELATION_SYNONYM:
            hit = got_first != got_second
        elif relation == RELATION_INCLUDES:
            # values は(広い値, 狭い値)の順
            hit = got_second == YES and got_first == NO
        if hit:
            out.append(
                {
                    "kind": relation,
                    "values": [first, second],
                    "answers": [got_first, got_second],
                }
            )
    return out


def answers_for_table(
    answer: dict[str, str],
    listed: list[str],
    form_values: Iterable[str],
    relations: Iterable[tuple[str, tuple[str, str]]] = (),
) -> ColumnResolution:
    """1つの表の1つの列について、渡すものを決める(R11(3) の5行)。

    `listed` はその表が挙げた値(予約語「その他」を含んでいてもよい)、`form_values`
    はその要求の用紙に並ぶ値(すべての表の和集合＋「その他」)である。
    """
    own = [v for v in listed if v != OTHER_VALUE]
    out = ColumnResolution()
    # 1行目: その表の値か「その他」に、答えが無い・「分からない」がある
    for value in own + [OTHER_VALUE]:
        got = answer.get(value)
        if got is None:
            out.missing.append(value)
        elif got == UNKNOWN:
            out.unknown_declared.append(value)
    if out.missing or out.unknown_declared:
        return out
    # 2行目: 用紙に無い語への答え(承認済みの同義語で直せなかったもの)
    allowed = set(form_values) | {OTHER_VALUE}
    out.unlisted = [value for value in answer if value not in allowed]
    if out.unlisted:
        return out
    # 3行目: 承認済みの関係に反する答え(R12)
    out.contradictions = contradictions_of(answer, relations)
    if out.contradictions:
        return out
    # 4行目: その fact で「はい」が1つも無い(「その他」も「いいえ」)
    yes = yes_values(answer)
    if not yes:
        out.contradictions = [
            {"kind": CONTRADICTION_NO_YES, "values": [], "answers": []}
        ]
        return out
    # 5行目: その表の値に「はい」がある
    mine = [value for value in own if answer.get(value) == YES]
    if mine:
        out.values = list(mine)
        if answer.get(OTHER_VALUE) == YES:
            out.values.append(OTHER_VALUE)
        return out
    # 6行目: その表の値はすべて「いいえ」で、ほかに「はい」がある
    out.values = [OTHER_VALUE]
    return out
