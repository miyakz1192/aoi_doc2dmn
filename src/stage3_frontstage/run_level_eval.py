"""第4要素「レベル判定」の評価(前段設計書12.4節・P62。第82回)。

**LLM は呼ばない。**第4要素は規則だけで決まるので、同じ入力なら同じ出力になる。
P62 は2つの確かめを置く(保留評価は置かない。第82回の判断(A))。

| 確かめ | 中身 | 流し方 |
| --- | --- | --- |
| (1) 正解 IR 5件 | manifest の順に流し、`final.action`・`atomic_fact`・`intermediate` が正解と一致するか。`compared_table_id`・`relation` は記録の欄なので参考 | `--ir-gold` |
| (2) 合成の確かめ | 第3要素の正解の表37件を actor × action ごとに登録し、合成した結論がその条文の表だけの結論より緩くならないこと(穴0件) | `--compose` |

## (1) 教師あり

正解 IR 5件は manifest の順(D43)に流し、**各件のあとで正解の表を登録簿に足す**
(教師あり。P42 と同じ向き)。足さないと、次の条文で比べる相手(P57)が見えない。
Action 台帳は `testdata/ir_gold/action_ledger.json` を初期登録の登録簿にマージして
から始める(run_ir_gold と同じ)。

## (2) 合成の確かめ

第3要素の正解の答えから組んだ表(LLM なし)を actor × action ごとに登録し、条文ごとに
**その条文の列の値の組み合わせ**を作る。ほかの表の列は「その他」(その条文の対象の
外)にして、

1. その条文の表だけの結論(`own_only`)
2. 同じ actor × action のすべての表と、継承する祖先の行為の表を D77 で合成した結論
   (`composed`。`scenario_eval.compose_many` を使う)

を比べる。数えるのは次の2つ(12.5節 LU4)。

- **穴**: 合成した結論が、その条文の表だけの結論より**緩い**組み合わせ(0件のはず)
- **禁止しすぎ(ほかの表から)**: その条文の表だけなら許可なのに、ほかの表(同じ行為、
  または継承)が禁止・エスカレーションを出した組み合わせ。**どの表が出したか**を記録する

## 使い方

    .venv/bin/python3 -m src.stage3_frontstage.run_level_eval --ir-gold
    .venv/bin/python3 -m src.stage3_frontstage.run_level_eval --compose
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import OTHER_VALUE
from src.stage3_generate.registry import Registry
from src.stage3_generate.run_ir_gold import merge_action_ledger
from src.stage3_generate.scenario_eval import (
    DECISION_STRICTNESS,
    compose_many,
    strictness,
)

from .level_builder import build_level
from .row_builder import DECISION_ALLOW, RESTRICTIVE, RowAnswer, RowBuilder
from .fact_gold import load_items as load_dev_items
from .run_fact_eval import load_items
from .run_row_eval import (
    DEV_FACT_GOLD_FILE,
    HOLDOUT_FACT_GOLD_FILE,
    REGISTRY_PATH,
    ROW_GOLD_FILE_V3,
    ROW_GOLD_HOLDOUT_FILE,
    columns_from_gold,
    combinations,
    evaluate_first,
    load_row_gold,
    row_gold_answers,
)

GOLD_DIR = "testdata/ir_gold"
ACTION_LEDGER_FILE = "testdata/ir_gold/action_ledger.json"
OUT_DIR = "out/level_eval"


# --------------------------------------------------------------------------
# 出発点の登録簿
# --------------------------------------------------------------------------


def load_registry(
    registry_path: str | Path = REGISTRY_PATH,
    ledger_path: str | Path = ACTION_LEDGER_FILE,
    *,
    override_existing: bool = True,
) -> Registry:
    """初期登録の登録簿に、正解 IR の Action 台帳をマージする(run_ir_gold と同じ)。

    マージは `run_ir_gold.merge_action_ledger` をそのまま使う。**すでにある Action
    (初期登録の「送信」)の段・親も上書きする**のが K147 の要点だった。

    `override_existing=False`(上書きなし)は、初期登録の登録簿の側が正しい親を
    持っているかを確かめるための流し方である(2026-12-13 の第83回 Q3)。初期登録の
    「送信」の親が `null` のままなら、この流し方では継承(D74〜D76)が1件も効かない。
    台帳は語彙そのもので、`registry/` には反映しない(U8)。
    """
    entries = json.loads(Path(ledger_path).read_text(encoding="utf-8"))["entries"]
    registry = Registry.load(registry_path)
    if override_existing:
        return merge_action_ledger(registry, entries)
    # 上書きなし: 台帳に無い Action だけを足す。すでにある Action の段・親は
    # 初期登録の登録簿の値をそのまま使う
    missing = [e for e in entries if registry.find_action(e["name"]) is None]
    return merge_action_ledger(registry, missing)


def teach_table(registry: Registry, gold: dict) -> list[str]:
    """正解の表を層1・層2に足す(教師あり)。足した内容を返す。

    `entry_points` は配線ジェネレータと同じ形で、起点の判定だけに
    `{actor, action}` を入れる(D16)。新しい fact も層3に足す(次の条文の
    `referenced_facts`・P59・P60 の照合のため)。
    """
    ir = gold["ir"]
    log: list[str] = []
    entry_decision = (ir.get("target") or {}).get("entry_decision_id")
    for table in ir.get("new_decision_tables") or []:
        is_entry = table.get("decision_id") == entry_decision
        registry.decision_tables.append(
            {
                "decision_table_id": table.get("decision_table_id"),
                "decision_id": table.get("decision_id"),
                "decision_name": table.get("decision_name"),
                "dmn_model": (ir.get("target") or {}).get("dmn_model"),
                "entry_points": (
                    [{"actor": ir.get("actor"), "action": ir["action"]["normalized"]}]
                    if is_entry
                    else []
                ),
                "input_columns": list(table.get("input_columns") or []),
                "depends_on_decisions": [],
            }
        )
        for row in table.get("rule_rows") or []:
            registry.rule_rows.append(dict(row))
        log.append(f"{table.get('decision_table_id')} を層1に足した")
    for payload in ir["facts"].get("new_facts") or []:
        if registry.find_fact(payload["variable"]) is not None:
            continue
        values = list(payload.get("possible_values") or [])
        if payload.get("primitive", "passthrough") == "passthrough":
            if OTHER_VALUE not in values:
                values.append(OTHER_VALUE)
        registry.fact_registry.append(
            {
                "variable": payload["variable"],
                "primitive": payload.get("primitive", "passthrough"),
                "possible_values": values,
                "sources": payload.get("sources") or {},
                "approved_by": None,
                "used_by": [],
            }
        )
        log.append(f"{payload['variable']} を層3に足した")
    return log


# --------------------------------------------------------------------------
# 第3要素の表を、正解の答えから組む(LLM なし)
# --------------------------------------------------------------------------


def built_table(gold: dict, entry: dict, registry: Registry) -> dict:
    """承認済みの3つの答え(P54)から第3要素の表を組む(`--use-gold-answer` と同じ)。"""
    if not entry.get("answers"):
        raise ValueError(f"{gold.get('gold_id')} の正解の答えが無い")
    ir = gold["ir"]
    columns = columns_from_gold(gold, registry)
    built = RowBuilder(None).build(
        key=gold["gold_id"],
        clause_ref=ir["clause_ref"],
        clause_text=ir["clause_text"],
        action_name=ir["action"]["normalized"],
        action_surface=ir["action"]["surface"],
        columns=columns,
        context=gold.get("context") or [],
        answer=RowAnswer.from_json(entry["answers"], columns),
    )
    return built.table


# --------------------------------------------------------------------------
# P62 (1): 正解 IR 5件
# --------------------------------------------------------------------------


def run_ir_gold(
    gold_dir: str | Path = GOLD_DIR,
    registry_path: str | Path = REGISTRY_PATH,
    *,
    row_gold_file: str | Path = ROW_GOLD_FILE_V3,
    verbose: bool = True,
) -> dict:
    """manifest の順に正解 IR 5件を流し、level_determination を比べる(P62 (1))。"""
    registry = load_registry(registry_path)
    answers = row_gold_answers(load_row_gold(row_gold_file))
    items = load_items(gold_dir)
    results: list[dict] = []
    for item in items:
        gold = item["gold"]
        gold_id = gold["gold_id"]
        ir = gold["ir"]
        table = built_table(gold, answers.get(gold_id, {}), registry)
        level = build_level(
            table=table,
            actor=ir.get("actor", ""),
            action=ir["action"]["normalized"],
            facts=ir["facts"],
            registry=registry,
        )
        want = ir["level_determination"]
        got = level.level_determination
        agree = {
            "final_action": got["final"]["action"] == want["final"]["action"],
            "atomic_fact": got["atomic_fact"] == want["atomic_fact"],
            "intermediate": got["intermediate"] == want["intermediate"],
        }
        reference = {
            "compared_table_id": (
                got["final"]["compared_table_id"] == want["final"]["compared_table_id"]
            ),
            "relation": got["final"]["relation"] == want["final"]["relation"],
            "target_dmn_model": level.target["dmn_model"] == ir["target"]["dmn_model"],
            "target_entry_decision_id": (
                level.target["entry_decision_id"] == ir["target"]["entry_decision_id"]
            ),
        }
        results.append(
            {
                "order": item["order"],
                "gold_id": gold_id,
                "clause_ref": ir["clause_ref"],
                "actor": ir.get("actor", ""),
                "action": ir["action"]["normalized"],
                "input_columns": list(table.get("input_columns") or []),
                "agree": agree,
                "agrees": all(agree.values()),
                "reference_agree": reference,
                "gold": {
                    "level_determination": want,
                    "target": ir["target"],
                },
                "out": level.to_json(),
            }
        )
        if verbose:
            mark = "一致" if all(agree.values()) else "**食い違い**"
            print(
                f"[{item['order']}/{len(items)}] {gold_id}（{ir['action']['normalized']}）"
                f" {mark}"
                f" compared={level.compared_table_id}／{level.relation}"
                f" ゲート {'・'.join(level.gates.gate_names()) or 'なし'}"
            )
        teach_table(registry, gold)
    summary = {
        "items": len(results),
        "agrees": sum(1 for r in results if r["agrees"]),
        "final_action_agrees": sum(1 for r in results if r["agree"]["final_action"]),
        "atomic_fact_agrees": sum(1 for r in results if r["agree"]["atomic_fact"]),
        "intermediate_agrees": sum(1 for r in results if r["agree"]["intermediate"]),
        # 参考(記録の欄。12.4節で食い違いを予想している)
        "compared_table_id_agrees": sum(
            1 for r in results if r["reference_agree"]["compared_table_id"]
        ),
        "relation_agrees": sum(1 for r in results if r["reference_agree"]["relation"]),
        "gates": _count_gates(r["out"]["gates"] for r in results),
    }
    return {
        "design": "前段 v0.24（第4要素「レベル判定」）",
        "mode": "ir_gold",
        "llm_calls": 0,
        "registry": str(registry_path),
        "row_gold_file": str(row_gold_file),
        "summary": summary,
        "items": results,
    }


def _count_gates(gate_lists) -> dict:
    out: dict[str, int] = {}
    for gates in gate_lists:
        for gate in gates:
            out[gate] = out.get(gate, 0) + 1
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------
# P62 (2): 合成の確かめ
# --------------------------------------------------------------------------

#: 合成の確かめに使う第3要素の正解(開発用25件・保留用12件)。facts は承認済み
COMPOSE_SETS: tuple[tuple[str, str, str], ...] = (
    ("dev25", DEV_FACT_GOLD_FILE, ROW_GOLD_FILE_V3),
    ("holdout12", HOLDOUT_FACT_GOLD_FILE, ROW_GOLD_HOLDOUT_FILE),
)


def load_compose_entries(
    registry: Registry, sets=COMPOSE_SETS, *, root: Optional[str | Path] = None
) -> list[dict]:
    """37件の表を正解の答えから組み、actor × action と列を添えて並べる。

    正解で「評価から外す」と決めた件(`exclude: true`。K136)は飛ばす。
    """
    base = Path(root) if root is not None else Path(".")
    out: list[dict] = []
    for name, fact_gold, row_gold in sets:
        answers = row_gold_answers(load_row_gold(base / row_gold))
        for item in load_dev_items(base / fact_gold):
            gold = item["gold"]
            gold_id = gold["gold_id"]
            entry = answers.get(gold_id, {})
            if entry.get("exclude"):
                continue
            ir = gold["ir"]
            columns = columns_from_gold(gold, registry)
            out.append(
                {
                    "set": name,
                    "order": item["order"],
                    "gold_id": gold_id,
                    "clause_ref": ir["clause_ref"],
                    "actor": ir.get("actor", ""),
                    "action": ir["action"]["normalized"],
                    "action_gold": gold.get("action_gold") or {},
                    "columns": columns,
                    "table": built_table(gold, entry, registry),
                }
            )
    return out


def compose_ledger(registry: Registry, entries: list[dict]) -> list[dict]:
    """合成の確かめに使う Action 台帳(親子関係のとおりに入れる。D74〜D76)。

    正解 IR の台帳(提供・送信・伝達・共有・操作・使用・労働指示)に無い行為は、
    その件の `action_gold`(あれば)の段と親で足す。段も親も無い行為は
    `concrete`・親なし(継承しない)にする。
    """
    ledger = [dict(a) for a in registry.action_ledger]
    known = {a.get("name") for a in ledger}
    for entry in entries:
        name = entry["action"]
        if name in known:
            continue
        gold = entry["action_gold"] or {}
        ledger.append(
            {
                "name": name,
                "kind": gold.get("kind") or "concrete",
                "parent": gold.get("parent"),
                "excludes": [],
                "actors": [entry["actor"]],
                "note": "合成の確かめで足した行為（第82回 パートC）",
            }
        )
        known.add(name)
    return ledger


def run_compose(
    registry_path: str | Path = REGISTRY_PATH,
    *,
    sets=COMPOSE_SETS,
    root: Optional[str | Path] = None,
    verbose: bool = True,
    override_existing: bool = True,
) -> dict:
    """合成の確かめ(P62 (2))。穴0件が完了の条件。"""
    registry = load_registry(registry_path, override_existing=override_existing)
    entries = load_compose_entries(registry, sets, root=root)
    ledger = compose_ledger(registry, entries)
    parents = {a["name"]: a.get("parent") for a in ledger}
    kinds = {a["name"]: a.get("kind") or "concrete" for a in ledger}

    def ancestors(action: str) -> list[str]:
        out: list[str] = []
        seen = {action}
        current = parents.get(action)
        while current and current not in seen:
            out.append(current)
            seen.add(current)
            current = parents.get(current)
        return out

    by_action: dict[str, list[dict]] = {}
    for entry in entries:
        by_action.setdefault((entry["actor"], entry["action"]), []).append(entry)

    results: list[dict] = []
    for entry in entries:
        own_columns = entry["columns"]
        names = [c.variable for c in own_columns]
        inherited_entries = [
            other
            for ancestor in ancestors(entry["action"])
            for other in by_action.get((entry["actor"], ancestor), [])
        ]
        same_action = by_action.get((entry["actor"], entry["action"]), [])
        others = [e for e in same_action if e["gold_id"] != entry["gold_id"]]
        holes: list[dict] = []
        over: list[dict] = []
        over_if_varies: list[dict] = []
        same = 0
        combos = combinations(own_columns)
        # 参考(12.5節 LU4): ほかの表の**比較型**の列は「その他」を持たない(D45)ので、
        # 「その他」を入れるとどの行にも当たらず、その表は既定の行(許可)を返す。
        # 比較型の列が自分の値(一致・含む など)を取ったときに禁止が出るかも数える。
        comparison_others = [
            column
            for other in others + inherited_entries
            for column in other["columns"]
            if column.is_comparison and column.variable not in names
        ]
        seen_comparison: list[str] = []
        comparison_columns = []
        for column in comparison_others:
            if column.variable in seen_comparison:
                continue
            seen_comparison.append(column.variable)
            comparison_columns.append(column)
        for assignment in combos:
            # ほかの表の列は「その他」(この条文の対象の外)にする
            full = dict(assignment)
            for other in others + inherited_entries:
                for column in other["columns"]:
                    if column.variable not in full:
                        full[column.variable] = OTHER_VALUE
            own_only = evaluate_first(entry["table"], assignment)
            owns = [
                {"decision_id": e["gold_id"], "result": evaluate_first(e["table"], full)}
                for e in same_action
            ]
            inherited = [
                {"decision_id": e["gold_id"], "result": evaluate_first(e["table"], full)}
                for e in inherited_entries
            ]
            composed = compose_many(owns, inherited)
            own_decision = own_only["decision"]
            got = composed["decision"]
            if strictness(got) < strictness(own_decision):
                holes.append(
                    {
                        "combination": dict(assignment),
                        "own_only": own_decision,
                        "composed": got,
                    }
                )
            elif own_decision == DECISION_ALLOW and got in RESTRICTIVE:
                over.append(
                    {
                        "combination": dict(assignment),
                        "composed": got,
                        "from": composed.get("_composed_from"),
                        "from_inherited": composed.get("_composed_from")
                        in [e["gold_id"] for e in inherited_entries],
                    }
                )
            else:
                same += 1
            # 参考: 比較型の列が自分の値を取ったときに、ほかの表が禁止を出すか
            if own_decision == DECISION_ALLOW and comparison_columns:
                for values in itertools.product(
                    *[c.domain() for c in comparison_columns]
                ):
                    varied = dict(full)
                    varied.update(
                        {c.variable: v for c, v in zip(comparison_columns, values)}
                    )
                    varied_owns = [
                        {
                            "decision_id": e["gold_id"],
                            "result": evaluate_first(e["table"], varied),
                        }
                        for e in same_action
                    ]
                    varied_inherited = [
                        {
                            "decision_id": e["gold_id"],
                            "result": evaluate_first(e["table"], varied),
                        }
                        for e in inherited_entries
                    ]
                    varied_composed = compose_many(varied_owns, varied_inherited)
                    if varied_composed["decision"] in RESTRICTIVE:
                        over_if_varies.append(
                            {
                                "combination": dict(assignment),
                                "comparison_values": {
                                    c.variable: v
                                    for c, v in zip(comparison_columns, values)
                                },
                                "composed": varied_composed["decision"],
                                "from": varied_composed.get("_composed_from"),
                            }
                        )
                        break
        sources: dict[str, int] = {}
        for record in over:
            key = str(record["from"])
            sources[key] = sources.get(key, 0) + 1
        results.append(
            {
                "set": entry["set"],
                "order": entry["order"],
                "gold_id": entry["gold_id"],
                "clause_ref": entry["clause_ref"],
                "action": entry["action"],
                "action_kind": kinds.get(entry["action"], "concrete"),
                "ancestors": ancestors(entry["action"]),
                "columns": names,
                "tables_of_action": len(same_action),
                "inherited_tables": [e["gold_id"] for e in inherited_entries],
                "combinations": len(combos),
                "same": same,
                "holes": len(holes),
                "over_prohibited": len(over),
                "over_sources": dict(sorted(sources.items(), key=lambda kv: -kv[1])),
                # 参考(LU4): ほかの表の比較型の列が自分の値を取ったときの禁止しすぎ
                "comparison_columns_of_others": [c.variable for c in comparison_columns],
                "over_if_comparison_varies": len(over_if_varies),
                "over_if_comparison_examples": over_if_varies[:6],
                "hole_examples": holes[:6],
                "over_examples": over[:6],
            }
        )
        if verbose:
            print(
                f"[{entry['set']} {entry['order']}] {entry['gold_id']}"
                f"（{entry['action']}・同じ行為の表 {len(same_action)}枚"
                f"／継承 {len(inherited_entries)}枚）"
                f" 穴 {len(holes)}／ほかの表からの禁止しすぎ {len(over)}"
                f"（{same}/{len(combos)} 同じ）"
            )

    action_tables = {
        f"{actor}×{action}": len(items) for (actor, action), items in by_action.items()
    }
    merge_candidates = _merge_candidates(entries, registry)
    summary = {
        "items": len(results),
        "actions": len(by_action),
        "combinations": sum(r["combinations"] for r in results),
        "same": sum(r["same"] for r in results),
        # 完了の条件: 穴0件
        "holes": sum(r["holes"] for r in results),
        "items_with_hole": sum(1 for r in results if r["holes"]),
        "over_prohibited": sum(r["over_prohibited"] for r in results),
        "items_with_over": sum(1 for r in results if r["over_prohibited"]),
        "over_from_inherited": sum(
            1 for r in results for o in r["over_examples"] if o["from_inherited"]
        ),
        # 参考(LU4): 比較型の列を「その他」に固定しなければ出る禁止しすぎ
        "over_if_comparison_varies": sum(
            r["over_if_comparison_varies"] for r in results
        ),
        "items_with_comparison_others": sum(
            1 for r in results if r["comparison_columns_of_others"]
        ),
        "items_with_inheritance": sum(1 for r in results if r["inherited_tables"]),
        "tables_per_action": dict(
            sorted(action_tables.items(), key=lambda kv: -kv[1])
        ),
        # LU1: P58 の統合の提案の件数
        "merge_candidates": len(merge_candidates),
        "strictness": dict(DECISION_STRICTNESS),
    }
    return {
        "design": "前段 v0.25（第4要素「レベル判定」）",
        "mode": "compose",
        "ledger_override": override_existing,
        "llm_calls": 0,
        "registry": str(registry_path),
        "sets": [{"name": n, "fact_gold": f, "row_gold": r} for n, f, r in sets],
        "summary": summary,
        "merge_candidate_items": merge_candidates,
        "items": results,
    }


def _merge_candidates(entries: list[dict], registry: Registry) -> list[dict]:
    """同じ actor × action で列集合が完全一致する表の組(P58・LU1)。

    合成の確かめでは37件を一度に登録するので、`build_level` を条文ごとに呼ぶ代わりに
    登録済みの表どうしを総当たりで比べる(登録順で先の表を相手にする)。
    """
    out: list[dict] = []
    seen: list[dict] = []
    for entry in entries:
        columns = {c.variable for c in entry["columns"]}
        for earlier in seen:
            if earlier["actor"] != entry["actor"] or earlier["action"] != entry["action"]:
                continue
            if earlier["columns"] == columns:
                out.append(
                    {
                        "gold_id": entry["gold_id"],
                        "action": entry["action"],
                        "merge_into": earlier["gold_id"],
                        "columns": sorted(columns),
                    }
                )
                break
        seen.append(
            {
                "actor": entry["actor"],
                "action": entry["action"],
                "gold_id": entry["gold_id"],
                "columns": columns,
            }
        )
    return out


# --------------------------------------------------------------------------
# 出力
# --------------------------------------------------------------------------


def print_ir_gold(out: dict) -> None:
    s = out["summary"]
    print("\n==== 正解 IR 5件との一致（P62 (1)。LLM なし） ====")
    print(
        f"件数: {s['items']}件／**一致 {s['agrees']}件**"
        f"（final.action {s['final_action_agrees']}"
        f"／atomic_fact {s['atomic_fact_agrees']}"
        f"／intermediate {s['intermediate_agrees']}）"
    )
    print(
        f"参考（記録の欄）: compared_table_id {s['compared_table_id_agrees']}"
        f"／relation {s['relation_agrees']}"
    )
    print(f"ゲート: {s['gates']}")
    for item in out["items"]:
        got = item["out"]["level_determination"]["final"]
        want = item["gold"]["level_determination"]["final"]
        print(
            f"  [{item['order']}] {item['gold_id']}（{item['action']}）"
            f" 出力 {got['action']}／compared {got['compared_table_id']}・{got['relation']}"
            f" ｜ 正解 {want['action']}／compared {want['compared_table_id']}・{want['relation']}"
        )


def print_compose(out: dict) -> None:
    s = out["summary"]
    print("\n==== 合成の確かめ（P62 (2)。LLM なし） ====")
    print(f"件数: {s['items']}件／行為 {s['actions']}種類／組み合わせ {s['combinations']}通り")
    print(f"**穴（合成がその条文の表だけより緩い）: {s['holes']}件**（完了の条件は0件）")
    print(
        f"ほかの表からの禁止しすぎ: {s['over_prohibited']}通り"
        f"（{s['items_with_over']}件の条文で出た）"
    )
    print(
        f"参考（LU4）: ほかの表の比較型の列が自分の値を取ると"
        f" {s['over_if_comparison_varies']}通り"
        f"（比較型の列を持つほかの表がある条文 {s['items_with_comparison_others']}件）"
    )
    print(f"継承のある条文: {s['items_with_inheritance']}件／統合の提案（P58）: {s['merge_candidates']}件")
    print(f"行為ごとの表の数: {s['tables_per_action']}")
    for item in out["items"]:
        if not item["over_prohibited"] and not item["holes"]:
            continue
        print(
            f"  [{item['set']} {item['order']}] {item['gold_id']}（{item['action']}）"
            f" 穴 {item['holes']}／禁止しすぎ {item['over_prohibited']}"
            f" ← {item['over_sources']}"
        )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-dir", default=GOLD_DIR)
    parser.add_argument("--registry", default=REGISTRY_PATH)
    parser.add_argument("--out", default=OUT_DIR)
    parser.add_argument(
        "--ir-gold", action="store_true", help="正解 IR 5件と比べる（P62 (1)）"
    )
    parser.add_argument(
        "--compose", action="store_true", help="合成の確かめ（P62 (2)）"
    )
    parser.add_argument(
        "--no-ledger-override",
        action="store_true",
        help="Action 台帳のマージで、すでにある Action の段・親を上書きしない"
        "（初期登録の登録簿の親で継承が効くかを確かめる。第83回 Q3）",
    )
    args = parser.parse_args(argv)
    if not args.ir_gold and not args.compose:
        parser.error("--ir-gold か --compose のどちらかを指定する")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    status = 0
    if args.ir_gold:
        out = run_ir_gold(args.gold_dir, args.registry)
        print_ir_gold(out)
        path = out_dir / "result_ir_gold.json"
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n結果: {path}")
        if out["summary"]["agrees"] != out["summary"]["items"]:
            status = 1
    if args.compose:
        out = run_compose(
            args.registry, override_existing=not args.no_ledger_override
        )
        print_compose(out)
        path = out_dir / (
            "result_compose_no_override.json"
            if args.no_ledger_override
            else "result_compose.json"
        )
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n結果: {path}")
        # 完了の条件: 穴0件
        if out["summary"]["holes"]:
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
