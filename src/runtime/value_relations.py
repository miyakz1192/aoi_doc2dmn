"""承認済みの値の関係を読み込む(R12。第96回 パートB)。

Kazuhiro さんが承認した43組(第96回 HANDOFF 付録2)を
`testdata/value_relations/value_relations_v1.json` に置き、**評価の配線にだけ**
読み込む。`registry/` には反映しない(正解データの登録とは別物だから)。

使い道は**答えの矛盾を見つけて人に回すことだけ**である(R12)。関係に従って値を
直すことはしない。関係に誤りがあっても、人に回る件が増えるだけで、禁止が許可に
変わらない。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import VALUE_RELATIONS

#: 承認済みの値の関係(第96回 付録2)
VALUE_RELATIONS_PATH = "testdata/value_relations/value_relations_v1.json"


def load_value_relations(
    path: str | Path = VALUE_RELATIONS_PATH, *, root: Optional[str | Path] = None
) -> dict[str, list[dict]]:
    """fact -> 値の関係(バインディング設定に入れる形)を返す。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    out: dict[str, list[dict]] = {}
    for item in payload.get("relations") or []:
        relation = item["relation"]
        if relation not in VALUE_RELATIONS:
            raise ValueError(
                f"値の関係は {VALUE_RELATIONS} のどれかです(来た値: {relation!r})。"
            )
        values = list(item["values"])
        if len(values) != 2:
            raise ValueError(f"値の組は2つの値で書きます(来た値: {values})。")
        out.setdefault(item["variable"], []).append(
            {
                "values": values,
                "relation": relation,
                "approved_by": item.get("approved_by"),
            }
        )
    return out


def attach_relations(wiring, relations: dict[str, list[dict]]) -> int:
    """配線のバインディング設定に、承認済みの関係を足す(R12)。戻り値は足した組の数。

    同じ組がすでにあれば上書きしない(束の読み合わせの食い違いの検査を通ったものを
    そのまま残す)。
    """
    added = 0
    for variable, items in relations.items():
        fact = wiring.facts.get(variable)
        if fact is None:
            continue
        existing = list(fact.get("value_relations") or [])
        keys = {frozenset(r["values"]) for r in existing}
        for item in items:
            key = frozenset(item["values"])
            if key in keys:
                continue
            existing.append(dict(item))
            keys.add(key)
            added += 1
        fact["value_relations"] = existing
    return added
