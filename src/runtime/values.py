"""表ごとの値の一覧に合わせて、来た値をそろえる(R9。実行時の設計書 v0.2)。

`possible_values`(層3)は条文をまたいだ**和集合**なので、層3にあるという理由だけで
値を DMN に渡すと、別の条文の値が黙って既定の行(許可)に落ちる。例えば「妊産婦」は
第21条第4項の値で、第21条第3項は「妊娠中の女性」を挙げている。第21条第3項の表に
「妊産婦」をそのまま渡すと、どの行にも当たらず許可になる。

そこで、判定の表ごとに自分の値の一覧(`column_values`)を持たせ、一覧に無い値は
**人が確認した値の関係**(`value_relations`。承認者つき)に従って扱う。

| 来た値 | 扱い |
|---|---|
| その表の一覧にある／予約語「その他」 | そのまま渡す |
| 一覧の値の1つと承認済みの `synonym` | その値に直して渡す |
| 一覧のすべての値と承認済みの `distinct` | **予約語「その他」**に直して渡す |
| それ以外(`overlap`・未確認・未承認・同義の相手が2つ以上) | 人に回す |

「別物」を元の語のまま渡さないのは、「〜以外は禁止」の行(セルが「その他」。P48 の
補集合)に当たらず許可に落ちるからである。
"""
from __future__ import annotations

from typing import Optional

from src.stage3_generate.ir_schema import (
    OTHER_VALUE,
    RELATION_DISTINCT,
    RELATION_SYNONYM,
)

#: 直した内容の種別(記録に残す。R7)
ADJUST_SYNONYM = "synonym"
ADJUST_OTHER = "distinct_to_other"
#: 人に回った理由の内訳(R9)。理由コードは `unknown_fact_value`
UNCONFIRMED_KIND = "unconfirmed_values"


def approved_relations_of(fact: dict) -> dict[frozenset, str]:
    """バインディング設定の fact から、承認済みの値の関係だけを取り出す(R9)。"""
    out: dict[frozenset, str] = {}
    for relation in fact.get("value_relations") or []:
        if not relation.get("approved_by"):
            continue
        values = list(relation.get("values") or [])
        if len(values) != 2:
            continue
        out[frozenset(values)] = relation.get("relation")
    return out


def align_for_table(
    value: str, listed: list[str], relations: dict[frozenset, str]
) -> tuple[Optional[str], str, list[str]]:
    """1つの列について、その表に渡してよい値を決める(R9)。

    戻り値は `(渡す値, 直した種別, 未確認の相手)`。渡す値が `None` なら人に回す。
    """
    if value == OTHER_VALUE or value in listed:
        return value, "", []
    others = [v for v in listed if v != OTHER_VALUE]
    synonyms = [
        v for v in others if relations.get(frozenset((value, v))) == RELATION_SYNONYM
    ]
    if len(synonyms) == 1:
        return synonyms[0], ADJUST_SYNONYM, []
    if len(synonyms) > 1:
        # 同義の相手が2つ以上あるのは、関係の付け方そのものが怪しい。人に回す
        return None, "", synonyms
    unconfirmed = [
        v
        for v in others
        if relations.get(frozenset((value, v))) != RELATION_DISTINCT
    ]
    if not unconfirmed and OTHER_VALUE in listed:
        # すべての値と「別物」と確認済み。その表には「その他」として渡す
        return OTHER_VALUE, ADJUST_OTHER, []
    return None, "", unconfirmed or others
