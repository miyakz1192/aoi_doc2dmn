"""第4要素「レベル判定」のテスト(前段設計書 v0.24 12章・第82回)。

決定ごとに1つずつ確かめる。HANDOFF（第82回 パートA）が名指しした点を押さえる。

- 同じ action の表が無ければ `compared_table_id` は None（P57）
- 列の重なりが最も大きい表を選ぶ（同点は登録順。P57）
- 列集合の4つの関係それぞれ（D58）
- `exact_match` で `level_merge_candidate`（P58）
- 未登録のプリミティブで `level_new_primitive`（P59）
- 中間判定の入力の fact で `level_intermediate_candidate`（P60）
- `final.action` は常に `new_table`、`intermediate` は常に空（P56・P60）

完了の条件もここで固定する。

- パートB（P62 (1)）：正解 IR 5件で `final.action`・`atomic_fact`・`intermediate` が
  5件とも一致する（`compared_table_id`・`relation` は記録の欄なので参考。12.4節）
- パートC（P62 (2)）：合成の確かめで**穴0件**
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.stage3_generate.ir_schema import (  # noqa: E402
    DESIGN_CHECK_GATES,
    SUSPICION_GATES,
    ReviewGates,
    gate_kind,
)
from src.stage3_generate.registry import Registry, action_ancestors  # noqa: E402
from src.stage3_frontstage.level_builder import (  # noqa: E402
    REGISTERED_PRIMITIVES,
    build_level,
    column_set_relation,
    final_tables_of,
    find_compared_table,
    intermediate_input_facts,
    level_target,
    unregistered_primitives,
)
from src.stage3_frontstage.run_level_eval import (  # noqa: E402
    load_registry,
    run_compose,
    run_ir_gold,
)

ACTOR = "あおい"


def table(table_id: str, columns: list[str]) -> dict:
    """第3要素の出力の形(K114 の ID と入力列だけ使う)。"""
    return {
        "decision_table_id": f"dt_{table_id}",
        "decision_id": f"decision_{table_id}",
        "decision_name": "見本の判定",
        "input_columns": list(columns),
        "rule_rows": [],
    }


def registered(
    table_id: str, columns: list[str], *, action: str = "使用", actor: str = ACTOR
) -> dict:
    """層1に登録済みの**最終判定**の表(entry_points を持つ。D16)。"""
    return {
        "decision_table_id": table_id,
        "decision_id": f"decision_{table_id}",
        "dmn_model": table_id,
        "entry_points": [{"actor": actor, "action": action}],
        "input_columns": list(columns),
    }


def intermediate(table_id: str, columns: list[str]) -> dict:
    """層1に登録済みの**中間判定**の表(entry_points は空。D16)。"""
    return {
        "decision_table_id": table_id,
        "decision_id": f"decision_{table_id}",
        "dmn_model": "sample",
        "entry_points": [],
        "input_columns": list(columns),
    }


def facts(new: list[tuple[str, str]] = (), referenced: list[str] = ()) -> dict:
    """IR の facts 欄(確定した facts)。`new` は (変数, プリミティブ)。"""
    return {
        "new_facts": [
            {"variable": name, "primitive": primitive, "possible_values": ["値"]}
            for name, primitive in new
        ],
        "referenced_facts": list(referenced),
        "value_additions": {},
    }


def build(
    *,
    columns: list[str],
    registry: Registry,
    action: str = "使用",
    actor: str = ACTOR,
    fact_payload: dict | None = None,
):
    return build_level(
        table=table("sample_clause", columns),
        actor=actor,
        action=action,
        facts=fact_payload if fact_payload is not None else facts(new=[("col_a", "passthrough")]),
        registry=registry,
    )


# --------------------------------------------------------------------------
# P57: 比べる相手と列集合の関係
# --------------------------------------------------------------------------


def test_the_compared_table_is_none_when_the_action_has_no_table_yet():
    """P57: 同じ actor × action の既存の最終判定が無ければ相手は無い。"""
    registry = Registry(decision_tables=[registered("dt_other", ["x"], action="送信")])
    out = build(columns=["col_a"], registry=registry)
    assert out.compared_table_id is None
    assert out.relation is None
    assert out.compared_candidates == []
    # 行為が違えば相手にしない（第14条の予想される食い違い。12.4節）
    assert final_tables_of(registry, ACTOR, "使用") == []


def test_the_compared_table_is_the_one_with_the_largest_overlap():
    """P57: 決め手は列の重なりで、名前の近さではない。"""
    registry = Registry(
        decision_tables=[
            registered("dt_small", ["col_a"]),
            registered("dt_big", ["col_a", "col_b", "col_c"]),
        ]
    )
    out = build(columns=["col_a", "col_b"], registry=registry)
    assert out.compared_table_id == "dt_big"
    assert out.relation == "proper_subset"
    assert [c["overlap"] for c in out.compared_candidates] == [1, 2]


def test_the_first_registered_table_wins_a_tie():
    """P57: 重なりが同じなら登録順で先。"""
    registry = Registry(
        decision_tables=[
            registered("dt_first", ["col_a", "col_x"]),
            registered("dt_second", ["col_a", "col_y"]),
        ]
    )
    out = build(columns=["col_a", "col_b"], registry=registry)
    assert out.compared_table_id == "dt_first"
    assert out.relation == "intersecting_non_subset"


@pytest.mark.parametrize(
    "new_columns, existing_columns, relation",
    [
        (["a", "b"], ["a", "b"], "exact_match"),
        (["a"], ["a", "b"], "proper_subset"),
        (["a", "c"], ["a", "b"], "intersecting_non_subset"),
        # 既存の列すべてに加えて新しい列も使う形は、部分集合ではない
        (["a", "b", "c"], ["a", "b"], "intersecting_non_subset"),
        (["c"], ["a", "b"], "disjoint"),
    ],
)
def test_the_four_column_set_relations(new_columns, existing_columns, relation):
    """D58: 列集合の関係は4つ。disjoint は「相手が無い」(None)と区別する。"""
    assert column_set_relation(new_columns, existing_columns) == relation


def test_a_disjoint_table_is_still_recorded_as_the_compared_one():
    """D58: 重ならなくても、比べた相手は compared_table_id に書く。"""
    registry = Registry(decision_tables=[registered("dt_other", ["x", "y"])])
    out = build(columns=["col_a"], registry=registry)
    assert out.compared_table_id == "dt_other"
    assert out.relation == "disjoint"
    assert out.gates.level_merge_candidate is False


# --------------------------------------------------------------------------
# P58: 統合の提案
# --------------------------------------------------------------------------


def test_an_exact_match_raises_the_merge_candidate_gate_but_keeps_new_table():
    """P58: 提案だけで、出力は new_table のまま(P33 と同じ)。"""
    registry = Registry(decision_tables=[registered("dt_same", ["col_a", "col_b"])])
    out = build(columns=["col_a", "col_b"], registry=registry)
    assert out.relation == "exact_match"
    assert out.gates.level_merge_candidate is True
    assert out.final_action == "new_table"
    assert out.merge_suggestion == "既存の表 dt_same に行として足せる（列集合が完全一致）"
    assert gate_kind("level_merge_candidate") == "design_check"


# --------------------------------------------------------------------------
# P59: 事実の層
# --------------------------------------------------------------------------


def test_registered_comparison_primitives_are_covered():
    """P59: 比較型が全部登録済みなら covered=True。passthrough は対象にしない。"""
    registry = Registry()
    out = build(
        columns=["col_a"],
        registry=registry,
        fact_payload=facts(new=[("col_a", "passthrough"), ("col_b", "exact_match")]),
    )
    assert out.level_determination["atomic_fact"] == {
        "covered": True,
        "new_primitives": [],
    }
    assert out.gates.level_new_primitive is False
    assert "passthrough" not in REGISTERED_PRIMITIVES
    assert "exact_match" in REGISTERED_PRIMITIVES


def test_an_unregistered_primitive_raises_the_new_primitive_gate():
    """P59: 未登録の比較型があれば covered=False・new_primitives・疑いのゲート。"""
    registry = Registry()
    out = build(
        columns=["col_a"],
        registry=registry,
        fact_payload=facts(new=[("col_a", "distance_within")]),
    )
    assert out.level_determination["atomic_fact"] == {
        "covered": False,
        "new_primitives": ["distance_within"],
    }
    assert out.gates.level_new_primitive is True
    assert gate_kind("level_new_primitive") == "suspicion"


def test_an_existing_fact_reads_its_primitive_from_the_registry():
    """P59: 既存の fact(referenced_facts)のプリミティブは層3から読む。"""
    registry = Registry(
        fact_registry=[
            {"variable": "birth_match", "primitive": "date_match", "possible_values": []},
            {"variable": "radius", "primitive": "distance_within", "possible_values": []},
        ]
    )
    assert unregistered_primitives(facts(referenced=["birth_match"]), registry) == []
    assert unregistered_primitives(facts(referenced=["radius"]), registry) == [
        "distance_within"
    ]
    # 層3に無い既存の fact は、プリミティブが分からないので未登録として扱う
    assert unregistered_primitives(facts(referenced=["unknown_fact"]), registry) == [
        "（unknown_fact のプリミティブが層3に無い）"
    ]


# --------------------------------------------------------------------------
# P60: 中間判定の層
# --------------------------------------------------------------------------


def test_a_fact_used_by_an_intermediate_table_raises_the_candidate_gate():
    """P60: 中間判定は変えない(D49)。候補を人に回すだけ。"""
    registry = Registry(
        decision_tables=[intermediate("dt_identity", ["name_match", "birth_match"])],
        fact_registry=[
            {"variable": "birth_match", "primitive": "date_match", "possible_values": []}
        ],
    )
    out = build(
        columns=["birth_match"],
        registry=registry,
        fact_payload=facts(referenced=["birth_match"]),
    )
    assert out.gates.level_intermediate_candidate is True
    assert out.level_determination["intermediate"] == []
    assert gate_kind("level_intermediate_candidate") == "design_check"
    # 中間判定は entry_points が空なので、比べる相手(最終判定)にはならない
    assert out.compared_table_id is None


def test_the_dotted_output_of_another_decision_is_not_a_fact():
    """「本人確認判定.identity_level」は別の判定の出力で、fact ではない。"""
    registry = Registry(
        decision_tables=[
            intermediate("dt_mid", ["本人確認判定.identity_level", "contact_consent"])
        ]
    )
    assert intermediate_input_facts(registry) == {"contact_consent": ["dt_mid"]}


def test_no_gate_stands_on_a_plain_new_action():
    """新しい行為・新しい passthrough の fact だけなら、ゲートは1つも立たない。"""
    out = build(columns=["col_a"], registry=Registry())
    assert out.gates.gate_names() == []
    assert out.gate_reasons == []


# --------------------------------------------------------------------------
# P56・P60・P61: 出力の形
# --------------------------------------------------------------------------


def test_the_final_action_is_always_new_table_and_intermediate_always_empty():
    """P56・P60: 相手や関係がどうでも、結論は new_table で中間判定は空。"""
    registries = [
        Registry(),
        Registry(decision_tables=[registered("dt_same", ["col_a"])]),
        Registry(decision_tables=[registered("dt_other", ["x"])]),
    ]
    for registry in registries:
        out = build(columns=["col_a"], registry=registry)
        assert out.final_action == "new_table"
        assert out.level_determination["intermediate"] == []
        assert out.to_json()["level_determination"]["final"]["action"] == "new_table"


def test_the_target_is_made_from_the_third_element_table_id():
    """P61: target は K114 の ID から機械的に作る(名前は評価に使わない)。"""
    assert level_target(table("sample_clause", ["a"])) == {
        "dmn_model": "sample_clause",
        "entry_decision_id": "decision_sample_clause",
    }


def test_an_abstract_action_only_leaves_a_routing_mark():
    """P61・D76: 抽象的な Action はルーティング表に自分の行を作らない。"""
    registry = Registry(
        action_ledger=[
            {"name": "提供", "kind": "abstract", "parent": None},
            {"name": "送信", "kind": "concrete", "parent": "提供"},
        ]
    )
    out = build(columns=["col_a"], registry=registry, action="提供")
    assert out.routing["abstract"] is True
    assert out.routing["expands_to"] == ["送信"]
    concrete = build(columns=["col_a"], registry=registry, action="送信")
    assert concrete.routing["abstract"] is False
    assert concrete.routing["expands_to"] == []


def test_the_three_level_gates_are_split_into_suspicion_and_design_check():
    assert "level_new_primitive" in SUSPICION_GATES
    assert {"level_merge_candidate", "level_intermediate_candidate"} <= set(
        DESIGN_CHECK_GATES
    )
    gates = ReviewGates(
        level_merge_candidate=True,
        level_new_primitive=True,
        level_intermediate_candidate=True,
    )
    assert gates.gate_names() == [
        "level_merge_candidate",
        "level_new_primitive",
        "level_intermediate_candidate",
    ]
    assert len(gates.reasons()) == 3


def test_the_element_never_calls_an_llm():
    """12.2節: 第4要素は規則だけで決まる(同じ入力なら同じ出力)。"""
    registry = load_registry(ROOT / "registry" / "registry.json", ROOT / "testdata" / "ir_gold" / "action_ledger.json")
    first = build(columns=["col_a", "col_b"], registry=registry).to_json()
    second = build(columns=["col_a", "col_b"], registry=registry).to_json()
    assert first == second


# --------------------------------------------------------------------------
# パートB（P62 (1)）: 正解 IR 5件
# --------------------------------------------------------------------------


def test_the_five_gold_irs_agree_on_the_three_compared_fields():
    """パートB の完了の条件: final.action・atomic_fact・intermediate が5件とも一致。"""
    out = run_ir_gold(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / "testdata" / "row_gold" / "row_gold_dev_v3.json",
        verbose=False,
    )
    s = out["summary"]
    assert s["items"] == 5
    assert s["agrees"] == 5
    assert s["final_action_agrees"] == 5
    assert s["atomic_fact_agrees"] == 5
    assert s["intermediate_agrees"] == 5
    assert out["llm_calls"] == 0
    # 12.4節の予想される食い違い: 第14条だけ compared_table_id・relation が違う
    assert s["compared_table_id_agrees"] == 4
    assert s["relation_agrees"] == 4
    by_id = {i["gold_id"]: i for i in out["items"]}
    art14 = by_id["aoi_johokanri_art14"]
    assert art14["gold"]["level_determination"]["final"]["compared_table_id"] == "dt_transmission"
    assert art14["out"]["level_determination"]["final"]["compared_table_id"] is None
    # P60: 第14条は既存の中間判定(本人確認判定)の fact を使うのでゲートが立つ
    assert art14["out"]["gates"] == ["level_intermediate_candidate"]
    assert all(i["out"]["level_determination"]["final"]["action"] == "new_table" for i in out["items"])


# --------------------------------------------------------------------------
# パートC（P62 (2)）: 合成の確かめ
# --------------------------------------------------------------------------


def test_the_composition_of_the_37_gold_tables_has_no_hole():
    """パートC の完了の条件: 穴0件（合成がその条文の表だけより緩くならない）。"""
    out = run_compose(ROOT / "registry" / "registry.json", root=ROOT, verbose=False)
    s = out["summary"]
    assert s["items"] == 37
    assert s["holes"] == 0
    assert s["items_with_hole"] == 0
    assert out["llm_calls"] == 0
    # LU3: 継承のある件（提供の子＝送信・伝達・共有）が含まれる
    assert s["items_with_inheritance"] == 8
    by_id = {i["gold_id"]: i for i in out["items"]}
    assert by_id["aoi_johokanri_art14"]["ancestors"] == ["提供"]
    assert by_id["ipa_secguide_v4_personnel_2"]["action_kind"] == "abstract"


def test_the_over_prohibition_of_the_composition_is_recorded_here():
    """禁止しすぎは直さずに記録する（第82回 パートC3・LU4）。"""
    out = run_compose(ROOT / "registry" / "registry.json", root=ROOT, verbose=False)
    s = out["summary"]
    assert (s["over_prohibited"], s["items_with_over"]) == (6, 2)
    offenders = {
        i["gold_id"]: i["over_sources"] for i in out["items"] if i["over_prohibited"]
    }
    assert offenders == {
        "ipa_secguide_v4_6_7_1": {"ipa_secguide_v4_6_1_5": 3},
        "mhlw_r7dec_art43_1": {"mhlw_r7dec_art47_1": 3},
    }
    # 参考(LU4): ほかの表の比較型の列が自分の値を取ると、持出しの2件で出る
    assert s["over_if_comparison_varies"] == 6
    assert s["items_with_comparison_others"] == 2
    # LU1: 列集合が完全一致する組（P58 の統合の提案）
    assert s["merge_candidates"] == 2
    assert [(m["gold_id"], m["merge_into"]) for m in out["merge_candidate_items"]] == [
        ("ipa_secguide_v4_2_3_3_send", "ipa_secguide_v4_2_3_3_forward"),
        ("mhlw_r7dec_art21_4", "mhlw_r7dec_art21_3"),
    ]


# --------------------------------------------------------------------------
# 第84回 パートA（第83回 Q3）: 初期登録の「送信」の親
# --------------------------------------------------------------------------


def test_the_initial_registry_gives_the_transmission_action_its_approved_parent():
    """第83回 Q3: 初期登録の「送信」の親は、承認済みの台帳どおり「提供」。"""
    registry = Registry.load(ROOT / "registry" / "registry.json")
    entry = registry.find_action("送信")
    assert entry is not None
    assert (entry["kind"], entry["parent"]) == ("concrete", "提供")
    # 親の「提供」そのものは初期登録には無い（承認済みの Action 正解を覆さないため）。
    # たどる先が無くても祖先の名前は返り、止まるだけで害は無い
    assert registry.find_action("提供") is None
    assert action_ancestors(registry.action_ledger, "送信") == ["提供"]
    # 直した記録は review.history に残る
    history = (registry.review or {}).get("history") or []
    assert [h["scope"] for h in history] == ["action_ledger"]
    assert history[0]["changed_at"] == "2026-12-13"
    assert history[0]["approved_by"] == "Kazuhiro"


def test_the_inheritance_works_without_overriding_the_ledger():
    """パートA の完了の条件: 上書きなしでも継承8件・穴0件（K147 の上書きに頼らない）。"""
    registry = load_registry(
        ROOT / "registry" / "registry.json",
        ROOT / "testdata" / "ir_gold" / "action_ledger.json",
        override_existing=False,
    )
    entry = registry.find_action("送信")
    assert entry is not None and entry["parent"] == "提供"
    out = run_compose(
        ROOT / "registry" / "registry.json",
        root=ROOT,
        verbose=False,
        override_existing=False,
    )
    s = out["summary"]
    assert out["ledger_override"] is False
    assert s["items"] == 37
    assert s["holes"] == 0
    assert s["items_with_inheritance"] == 8
