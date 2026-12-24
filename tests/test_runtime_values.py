"""表ごとの値の一覧と、値の関係(R9)・承認済みの表だけの配線(R10)の単体テスト。

実行時の設計書 v0.2。LLM は呼ばない。値の関係は**テスト用の作り物**として承認済みに
するが、登録簿(`registry/`)や正解には何も足さない。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.runtime.decide import align_values, decide
from src.runtime.values import align_for_table, approved_relations_of
from src.runtime.wiring_set import (
    UnapprovedTableError,
    WiringConflictError,
    _merge_fact,
    load_wiring_set,
)
from src.stage3_frontstage.run_level_eval import teach_table
from src.stage3_generate.ir_schema import clause_ir_from_json
from src.stage3_generate.registry import Registry
from src.stage3_generate.run_ir_gold import load_action_ledger, merge_action_ledger
from src.stage3_generate.wiring_generator import generate_wiring_bundle

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLD = REPO_ROOT / "testdata" / "ir_gold"
#: テスト用の作り物の関係(人の承認の代わり)
APPROVER = "テスト（作り物）"


# --------------------------------------------------------------------------
# 2つの条文が同じ fact を違う語で使う配線を組む
# --------------------------------------------------------------------------


def _second_clause_ir(first: dict) -> dict:
    """第21条第3項と同じ行為・同じモデルに、「妊産婦」を使う表を足す架空の条文。"""
    ir = copy.deepcopy(first)
    ir["clause_ref"] = "架空の条文 第99条（テスト用）"
    ir["clause_text"] = "妊産婦であって請求した者については、深夜労働に従事させない。"
    ir["target"] = {
        "dmn_model": "overtime_assignment",
        "entry_decision_id": "decision_overtime_b",
    }
    ir["facts"] = {
        "new_facts": [],
        "referenced_facts": ["worker_category", "exemption_request", "work_type"],
        "value_additions": {"worker_category": [{"value": "妊産婦", "approved_by": APPROVER}]},
    }
    table = ir["new_decision_tables"][0]
    table["decision_table_id"] = "dt_overtime_b"
    table["decision_id"] = "decision_overtime_b"
    table["decision_name"] = "深夜労働可否判定（テスト）"
    table["rule_rows"] = [
        {
            "row_id": "id_r_b_1",
            "decision_table_id": "dt_overtime_b",
            "position": 1,
            "conditions": {
                "worker_category": "妊産婦",
                "exemption_request": "請求した者",
                "work_type": "深夜労働",
            },
            "outputs": {"decision": "禁止", "reason_code": "test_prohibited"},
        },
        {
            "row_id": "id_r_b_2",
            "decision_table_id": "dt_overtime_b",
            "position": 2,
            "conditions": {"worker_category": "-", "exemption_request": "-", "work_type": "-"},
            "outputs": {"decision": "許可", "reason_code": "not_prohibited_combination"},
        },
    ]
    ir["level_determination"] = {
        "atomic_fact": {"covered": True, "new_primitives": []},
        "intermediate": [],
        "final": {
            "compared_table_id": "dt_overtime_assignment",
            "relation": "different_columns",
            "action": "new_table",
        },
    }
    return ir


def _build(tmp_path: Path, *, relations=None, approved=True) -> Path:
    """2つの表(妊娠中の女性／妊産婦)が同じ行為に付いた配線を書き出す。"""
    work = tmp_path / "wiring"
    work.mkdir(parents=True, exist_ok=True)
    registry = merge_action_ledger(
        Registry.load(REPO_ROOT / "registry" / "registry.json"), load_action_ledger(GOLD)
    )
    gold = json.loads((GOLD / "mhlw_r7dec_art21_3.json").read_text(encoding="utf-8"))
    payloads = [gold["ir"], _second_clause_ir(gold["ir"])]
    routes: list[dict] = []
    for index, payload in enumerate(payloads):
        if approved:
            payload = dict(payload, human_review_status="approved")
        ir = clause_ir_from_json(payload)
        bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=work)
        if relations:
            # R9: 承認済みの値の関係を、バインディング設定と層3の両方に足す
            for fact in bundle.bindings["facts"]:
                if fact["variable"] in relations:
                    fact["value_relations"] = relations[fact["variable"]]
            for fact in bundle.registry["fact_registry"]:
                if fact["variable"] in relations:
                    fact["value_relations"] = relations[fact["variable"]]
        bundle.write_all(
            work, ir.target.dmn_model, registry_basename=f"clause{index}"
        )
        routes.extend(bundle.routing_table["routes"])
        if index == 0:
            teach_table(registry, gold)
    # 2つの条文の最終判定が同じ DMN モデルにあるので、あとの束のルーティング表が
    # 前の束のそれを上書きする。実行時は1枚の表として引くので、ここで足し合わせる
    (work / "overtime_assignment_routing.json").write_text(
        json.dumps({"routes": routes}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return work


def _relation(a: str, b: str, kind: str, approved_by=APPROVER) -> dict:
    return {"values": [a, b], "relation": kind, "approved_by": approved_by}


def _request(worker: str, **over) -> dict:
    facts = {
        "worker_category": worker,
        "exemption_request": "請求した者",
        "work_type": "深夜労働",
    }
    facts.update(over)
    return {
        "actor": "あおい",
        "action": "労働指示",
        "request_id": "test",
        "facts": facts,
    }


# --------------------------------------------------------------------------
# R9: 表ごとの値の一覧(5つの行)
# --------------------------------------------------------------------------


def test_the_wiring_carries_each_table_s_own_values(tmp_path):
    """層1の `column_values` が配線から読める（決定表のセルから逆算していない）。"""
    wiring = load_wiring_set(_build(tmp_path))
    assert wiring.values_of("decision_overtime_assignment", "worker_category") == [
        "妊娠中の女性",
        "産後1年を経過しない女性労働者",
        "18歳未満の者",
        "その他",
    ]
    assert wiring.values_of("decision_overtime_b", "worker_category") == [
        "妊産婦",
        "その他",
    ]


def test_a_value_the_table_lists_passes_through(tmp_path):
    """1行目: その表の一覧にある値は、そのまま渡す。"""
    wiring = load_wiring_set(_build(tmp_path))
    record = decide(_request("妊娠中の女性"), wiring)
    assert record["decision"] == "禁止"
    assert not record.get("values_adjusted")


def test_a_value_outside_the_registry_still_goes_to_a_person(tmp_path):
    """2行目: 層3にも無い値は、これまでどおり知らない値として人に回す（D46）。"""
    wiring = load_wiring_set(_build(tmp_path))
    record = decide(_request("＠知らない語＠"), wiring)
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "unknown_fact_value"


def test_an_approved_synonym_is_rewritten_for_that_table(tmp_path):
    """3行目: 一覧の値の1つと承認済みの同義なら、その値に直して渡す。"""
    relations = {"worker_category": [_relation("妊産婦", "妊娠中の女性", "synonym")]}
    wiring = load_wiring_set(_build(tmp_path, relations=relations))
    record = decide(_request("妊産婦"), wiring)
    assert record["decision"] == "禁止"
    adjusted = record["values_adjusted"]
    assert [(a["from"], a["to"], a["kind"]) for a in adjusted] == [
        ("妊産婦", "妊娠中の女性", "synonym")
    ]


def test_a_value_distinct_from_every_listed_value_becomes_other(tmp_path):
    """4行目: その表のすべての値と承認済みの「別物」なら「その他」に直して渡す。"""
    relations = {
        "worker_category": [
            _relation("妊産婦", "妊娠中の女性", "distinct"),
            _relation("妊産婦", "産後1年を経過しない女性労働者", "distinct"),
            _relation("妊産婦", "18歳未満の者", "distinct"),
        ]
    }
    wiring = load_wiring_set(_build(tmp_path, relations=relations))
    record = decide(_request("妊産婦"), wiring)
    own = next(
        d for d in record["decisions"] if d["decision_id"] == "decision_overtime_assignment"
    )
    assert own["result"]["decision"] == "許可"
    assert [a["to"] for a in own["values_adjusted"]] == ["その他"]


def test_an_overlapping_or_unconfirmed_value_goes_to_a_person(tmp_path):
    """5行目: 重なる・未確認・未承認は人に回し、内訳を残す。"""
    wiring = load_wiring_set(_build(tmp_path))  # 関係を1つも付けない＝未確認
    record = decide(_request("妊産婦"), wiring)
    own = next(
        d for d in record["decisions"] if d["decision_id"] == "decision_overtime_assignment"
    )
    assert own["result"]["decision"] == "escalate"
    assert own["result"]["reason_code"] == "unknown_fact_value"
    unconfirmed = own["result"]["_unconfirmed_values"]
    assert unconfirmed[0]["variable"] == "worker_category"
    assert unconfirmed[0]["value"] == "妊産婦"
    assert "妊娠中の女性" in unconfirmed[0]["unconfirmed_with"]
    # 重なると確認済みでも同じ（その表は人に回す。合成は「妊産婦」を挙げている
    # もう1つの表の禁止が勝つので、全体では禁止になる＝安全側）
    relations = {"worker_category": [_relation("妊産婦", "妊娠中の女性", "overlap")]}
    wiring = load_wiring_set(_build(tmp_path / "overlap", relations=relations))
    record = decide(_request("妊産婦"), wiring)
    overlapped = next(
        d
        for d in record["decisions"]
        if d["decision_id"] == "decision_overtime_assignment"
    )
    assert overlapped["result"]["decision"] == "escalate"


def test_the_overlapping_combination_is_not_allowed(tmp_path):
    """第94回の要点: {妊産婦・請求した者・深夜労働} が許可にならない。"""
    wiring = load_wiring_set(_build(tmp_path))
    record = decide(_request("妊産婦"), wiring)
    assert record["decision"] in ("escalate", "禁止")
    assert record["decision"] != "許可"


def test_an_unapproved_relation_is_not_used(tmp_path):
    """承認者のいない関係は使わない（未確認と同じ）。"""
    relations = {
        "worker_category": [
            _relation("妊産婦", "妊娠中の女性", "synonym", approved_by=None)
        ]
    }
    wiring = load_wiring_set(_build(tmp_path, relations=relations))
    record = decide(_request("妊産婦"), wiring)
    own = next(
        d
        for d in record["decisions"]
        if d["decision_id"] == "decision_overtime_assignment"
    )
    assert own["result"]["decision"] == "escalate"
    assert not record.get("values_adjusted")


def test_other_decisions_keep_their_own_value(tmp_path):
    """直すのはその判定に渡す値だけで、ほかの判定に渡す値は変えない。"""
    relations = {
        "worker_category": [
            _relation("妊産婦", "妊娠中の女性", "distinct"),
            _relation("妊産婦", "産後1年を経過しない女性労働者", "distinct"),
            _relation("妊産婦", "18歳未満の者", "distinct"),
        ]
    }
    wiring = load_wiring_set(_build(tmp_path, relations=relations))
    record = decide(_request("妊産婦"), wiring)
    by_id = {d["decision_id"]: d for d in record["decisions"]}
    # 「妊産婦」を挙げている表はそのまま（直していない）ので、その表は禁止になる
    assert by_id["decision_overtime_b"]["result"]["decision"] == "禁止"
    assert not by_id["decision_overtime_b"].get("values_adjusted")
    # 挙げていない表には「その他」で渡っている
    assert by_id["decision_overtime_assignment"]["values_adjusted"][0]["to"] == "その他"
    assert record["decision"] == "禁止"


def test_distinct_hits_the_complement_row(tmp_path):
    """「別物」を元の語のまま渡すと当たらない行（セルが「その他」）に当たる。

    第2項の表は「妊産婦・18歳未満の者**以外**は禁止」のような補集合の行を持たないので、
    ここでは入口の振る舞いで確かめる: 「その他」に直すと既定の行（許可）に落ち、
    直さずに元の語で渡すと入口が止める（どちらも黙って通らない）。
    """
    listed = ["妊娠中の女性", "その他"]
    relations = {frozenset(("妊産婦", "妊娠中の女性")): "distinct"}
    assert align_for_table("妊産婦", listed, relations)[0] == "その他"
    assert align_for_table("妊産婦", listed, {})[0] is None


def test_the_entry_skips_comparison_columns(tmp_path):
    """比較型の列は R9 の対象外（値はプリミティブの定義で決まる。D59）。"""
    wiring = load_wiring_set(_build(tmp_path))
    wiring.facts["worker_category"] = dict(
        wiring.facts["worker_category"], primitive="fuzzy_match_name"
    )
    values, adjusted, unconfirmed = align_values(
        wiring,
        wiring.model_of("overtime_assignment"),
        "decision_overtime_assignment",
        {"worker_category": "妊産婦"},
    )
    assert unconfirmed == [] and adjusted == []


# --------------------------------------------------------------------------
# A4: 束の間の和集合と、食い違いでの停止
# --------------------------------------------------------------------------


def test_the_bundles_are_merged_as_a_union():
    """同じ fact の値・同義語・関係は和集合にする（「その他」は末尾）。"""
    first = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["a", "その他"],
        "value_aliases": [{"alias": "A", "value": "a", "approved_by": "人"}],
        "value_relations": [{"values": ["a", "b"], "relation": "distinct", "approved_by": "人"}],
    }
    second = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["b", "その他"],
        "value_aliases": [{"alias": "B", "value": "b", "approved_by": "人"}],
        "value_relations": [{"values": ["a", "c"], "relation": "synonym", "approved_by": "人"}],
    }
    merged = _merge_fact(first, second)
    assert merged["possible_values"] == ["a", "b", "その他"]
    assert sorted(a["alias"] for a in merged["value_aliases"]) == ["A", "B"]
    assert len(merged["value_relations"]) == 2


@pytest.mark.parametrize(
    "second",
    [
        {
            "variable": "x",
            "primitive": "passthrough",
            "possible_values": ["a"],
            "value_aliases": [{"alias": "A", "value": "b", "approved_by": "人"}],
        },
        {
            "variable": "x",
            "primitive": "passthrough",
            "possible_values": ["a"],
            "value_relations": [
                {"values": ["a", "b"], "relation": "synonym", "approved_by": "人"}
            ],
        },
        {"variable": "x", "primitive": "fuzzy_match_name", "possible_values": ["a"]},
    ],
)
def test_a_conflict_between_bundles_stops(second):
    """同じ語・同じ組・プリミティブに食い違う内容があれば止める。"""
    first = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["a", "b"],
        "value_aliases": [{"alias": "A", "value": "a", "approved_by": "人"}],
        "value_relations": [
            {"values": ["a", "b"], "relation": "distinct", "approved_by": "人"}
        ],
    }
    with pytest.raises(WiringConflictError):
        _merge_fact(first, second)


# --------------------------------------------------------------------------
# R10: 承認済みの表だけを配線に入れる
# --------------------------------------------------------------------------


def test_an_unapproved_table_stops_the_wiring(tmp_path):
    """承認済みでない表がある配線は、読み込みの時点で止まる（R10）。"""
    work = _build(tmp_path, approved=False)
    with pytest.raises(UnapprovedTableError) as excinfo:
        load_wiring_set(work)
    assert "decision_overtime_assignment" in str(excinfo.value)
    # 指定したときだけ通る。どの表が未承認かは記録に残る
    wiring = load_wiring_set(work, allow_unapproved=True)
    assert [u["decision_id"] for u in wiring.unapproved]
    assert all(u["human_review_status"] == "pending" for u in wiring.unapproved)


def test_approved_tables_load_without_the_exception(tmp_path):
    """承認済みの表だけの配線は、指定なしで読める（R10）。"""
    wiring = load_wiring_set(_build(tmp_path))
    assert wiring.unapproved == []
    assert wiring.review_status["decision_overtime_assignment"] == "approved"


# --------------------------------------------------------------------------
# パートC: 承認済みの正解から組む配線と、(f) 重なりの確かめ
# --------------------------------------------------------------------------


def test_the_gold_answers_become_an_approved_ir():
    """承認済みの正解から組んだ IR は、列ごとの値と承認の印を持つ（R9・R10）。"""
    from src.runtime.gold_wiring import gold_ir_payload, set_approvals
    from src.stage3_frontstage.run_frontstage import (
        REGISTRY_PATH,
        RUN_SETS,
        load_run_items,
    )

    registry = Registry.load(REPO_ROOT / REGISTRY_PATH)
    items = {i["gold"]["gold_id"]: i for i in load_run_items(root=REPO_ROOT)}
    item = items["ipa_secguide_v4_6_9_timeout"]
    payload = gold_ir_payload(item["gold"], item["row_answer"], registry)
    table = payload["new_decision_tables"][0]
    # 第2要素の正解の値が、そのまま列ごとの値になっている（セルから逆算していない）
    assert table["column_values"]
    for column, values in table["column_values"].items():
        assert values, column
    # 正解ファイルの承認の記録を写す（件ごと、または正解ファイルの _meta）
    approvals = set_approvals(RUN_SETS, REPO_ROOT)
    assert approvals["dev25"] and approvals["holdout12"]


def test_the_overlap_scenarios_use_another_table_s_value():
    """(f): 同じ fact を違う語で挙げている表の値を拾う（第94回 パートC2）。"""
    from src.runtime.scenarios import overlap_values

    registry = Registry.load(REPO_ROOT / "registry" / "registry.json")
    from src.stage3_frontstage.run_level_eval import load_compose_entries

    entries = load_compose_entries(registry, root=REPO_ROOT)
    by_id = {e["gold_id"]: e for e in entries}
    group = [e for e in entries if e["action"] == "労働指示"]
    found = overlap_values(by_id["mhlw_r7dec_art21_3"], group)
    assert ("worker_category", "妊産婦", "mhlw_r7dec_art21_4") in found
