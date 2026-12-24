"""承認済みの正解の表から配線を組む(R10・第94回 パートC)。

第92回の配線は、**前段の出力のまま**(承認前)の IR から組んでいた。第2要素が
「この列は既存の fact に寄せられる」と提案し、人の承認を待っている列(手順3a・
`fact_reuse_suggested`)は、その提案のまま配線に入っていたため、表の列が落ち、
正解の表より緩い配線になっていた(第93回報告の穴10件)。

ここでは、**承認済みの正解**(第1要素の Action・第2要素の facts・第3要素の表)から
IR を組み直し、配線ジェネレータ(C1〜C13)へ通す。

- Action: 正解の `action.normalized`(第1要素の正解)
- facts: 正解の `facts`(新しい fact・既存 fact の参照・値の追加。第2要素の正解)
- 表: 承認済みの3つの答えから組んだ表(第3要素の正解。`built_table`)
- 列ごとの値: 第2要素の正解の値(`columns_from_gold`)を `column_values` に写す(R9)
- レベル判定: 規則で決まる第4要素(`build_level`。LLM は呼ばない)
- 承認の印: 正解ファイルの `review.status` を写す(R10)。`registry/` には足さない

正解 IR が別にある5件は、その IR をそのまま使う(承認済みの IR そのものだから)。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from src.stage3_frontstage.level_builder import build_level
from src.stage3_frontstage.run_frontstage import (
    REGISTRY_PATH,
    RUN_SETS,
    Frontstage,
    axis_payload,
    load_run_items,
)
from src.stage3_frontstage.run_level_eval import built_table
from src.stage3_frontstage.run_row_eval import columns_from_gold
from src.stage3_generate.ir_schema import clause_ir_from_json
from src.stage3_generate.registry import Registry
from src.stage3_generate.wiring_generator import generate_wiring_bundle

from .value_relations import attach_relations, load_value_relations
from .wiring_set import WiringSet, load_wiring_set

#: 承認の記録が無い表(初期登録のあおいの DMN)。R10 の例外として明示で許す
BOOTSTRAP_DECISIONS = (
    "decision_identity",
    "decision_classification",
    "decision_transmission",
)


def approval_of(gold: dict) -> Optional[str]:
    """正解ファイルのレビューの状態(`approved` など)。無ければ None。"""
    review = gold.get("review") or {}
    status = review.get("status")
    return str(status) if status else None


def _approved_by(meta_value) -> Optional[str]:
    """正解ファイルの `_meta` の承認の記録から、承認者を取り出す。

    承認の記録の形はファイルごとに違う(第2要素は `approved`(1件または一覧)、
    第3要素は `review.approved_by`)。どちらも「誰がいつ何を承認したか」を書いた
    記録なので、承認者が読めれば承認済みとみなす。
    """
    if isinstance(meta_value, dict):
        return meta_value.get("by") or meta_value.get("approved_by")
    if isinstance(meta_value, list):
        for item in meta_value:
            got = _approved_by(item)
            if got:
                return got
    return None


def set_approvals(sets, base: Path) -> dict[str, Optional[str]]:
    """正解の束(dev25・holdout12)ごとに、第2要素と第3要素の正解の承認者を見る。

    両方の正解ファイルに承認の記録があれば、そこから組んだ表は**承認済み**として
    扱う(R10。第94回 パートC1「承認の印は、正解ファイルの承認の記録を写す」)。
    """
    out: dict[str, Optional[str]] = {}
    for name, fact_gold, row_gold in sets:
        fact_meta = json.loads((base / fact_gold).read_text(encoding="utf-8")).get(
            "_meta", {}
        )
        row_meta = json.loads((base / row_gold).read_text(encoding="utf-8")).get(
            "_meta", {}
        )
        fact_by = _approved_by(fact_meta.get("approved"))
        row_by = _approved_by(row_meta.get("review"))
        out[name] = fact_by if (fact_by and row_by) else None
    return out


def gold_ir_payload(
    gold: dict, row_answer: dict, registry: Registry
) -> dict:
    """承認済みの正解から ClauseIR の JSON を組む(LLM は呼ばない)。"""
    ir = gold["ir"]
    columns = columns_from_gold(gold, registry)
    table = dict(built_table(gold, row_answer, registry))
    # R9: 列 -> この条文が挙げた値(第2要素の正解の出力)。セルからは逆算しない
    table["column_values"] = {c.variable: list(c.values) for c in columns}
    facts_payload = json.loads(json.dumps(ir["facts"], ensure_ascii=False))
    level = build_level(
        table=table,
        actor=ir.get("actor", ""),
        action=ir["action"]["normalized"],
        facts=facts_payload,
        registry=registry,
    )
    return {
        "clause_ref": ir["clause_ref"],
        "clause_text": ir["clause_text"],
        "axis1_result": axis_payload(gold, "axis1"),
        "axis2_result": axis_payload(gold, "axis2"),
        "actor": ir.get("actor", ""),
        "action": {
            "surface": ir["action"].get("surface", ""),
            "normalized": ir["action"]["normalized"],
            "is_new": ir["action"].get("is_new", True),
            "approved_by": None,
        },
        "scope": ir.get("scope", ""),
        "target": dict(level.target),
        "facts": facts_payload,
        "level_determination": level.level_determination,
        "rule_row_additions": [],
        "new_decision_tables": [table],
        "compound_fact_application": {
            "rejected_in_primitive": False,
            "rationale": (
                "複合 fact は作らず、条件の組み合わせは決定表の1行の列として表す"
                "(複合fact禁止原則)。承認済みの正解の表がそれに当たる"
            ),
        },
        "provenance": {
            "origin": "regulation_clause",
            "clause_ref": ir["clause_ref"],
            "registered_by": "gold_wiring(承認済みの正解から組んだ配線。第94回 パートC)",
            "registered_at": f"{time.strftime('%Y-%m-%dT%H:%M:%S')}+00:00",
        },
        # R10: 承認の印は正解ファイルの記録を写す(registry/ には反映しない)
        "human_review_status": approval_of(gold) or "pending",
    }


def build_approved_wiring(
    work_dir: Path,
    *,
    sets=RUN_SETS,
    root: Optional[str | Path] = None,
    gold_ir_dir: str | Path = "testdata/ir_gold",
) -> tuple[WiringSet, list[dict]]:
    """開発用37件の配線を、承認済みの正解の表から組む(R10)。

    戻り値は配線と、条文ごとの記録(どの IR をどこから組んだか)。
    """
    base = Path(root) if root is not None else Path(".")
    stage = Frontstage(Registry.load(base / REGISTRY_PATH))
    work_dir.mkdir(parents=True, exist_ok=True)
    approvals = set_approvals(sets, base)
    built: list[dict] = []
    for item in load_run_items(sets, root=base):
        gold = item["gold"]
        gold_id = gold["gold_id"]
        gold_ir_path = base / gold_ir_dir / f"{gold_id}.json"
        if gold_ir_path.exists():
            # 正解 IR が別にある5件は、その IR をそのまま使う(承認済みの IR)
            source = json.loads(gold_ir_path.read_text(encoding="utf-8"))
            payload = dict(
                source["ir"],
                human_review_status=approval_of(source) or "pending",
            )
            origin = "ir_gold"
        else:
            payload = gold_ir_payload(gold, item["row_answer"], stage.registry)
            # 件ごとの承認の記録が無ければ、正解ファイルの承認の記録を写す
            if payload["human_review_status"] != "approved" and approvals.get(
                item["set"]
            ):
                payload["human_review_status"] = "approved"
            origin = "gold_answers"
        ir = clause_ir_from_json(payload)
        bundle = generate_wiring_bundle(ir, registry=stage.registry, dmn_dir=work_dir)
        # 同じ DMN モデルに複数の条文が入る場合でも層1(列ごとの値・承認の印)が
        # 消えないよう、登録簿だけ条文ごとの名前で書く
        bundle.write_all(
            work_dir, ir.target.dmn_model, registry_basename=f"clause_{gold_id}"
        )
        built.append(
            {
                "gold_id": gold_id,
                "origin": origin,
                "dmn_model": ir.target.dmn_model,
                "decision_id": ir.target.entry_decision_id,
                "human_review_status": payload["human_review_status"],
            }
        )
        stage.teach(gold)
    wiring = load_wiring_set(work_dir, allow_unapproved=BOOTSTRAP_DECISIONS)
    # R12: 承認済みの値の関係(第96回 付録2)を、評価の配線にだけ読み込む
    attach_relations(wiring, load_value_relations(root=base))
    return wiring, built
