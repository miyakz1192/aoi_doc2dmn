"""4つの要素の通し運転のテスト(前段設計書 v0.26 13章・第84回 パートB／第86回 パートA・B)。

HANDOFF（第84回 パートB4）が名指しした3点を押さえる。

- 要素の出力が次の要素の入力になっていること（モックの LLM で）
- 条文と条文の間で**正解**が足されること（P63。台帳・層3・層1/層2）
- 要素ごとのゲートが IR 1件にまとまること

完了の条件（パートB）もここで固定する。正解を返す偽の LLM で正解 IR 5件を流すと、
**4件**は正解 IR と同じ action・facts・表・level_determination になる。残る1件
（第14条）が食い違う理由は2つとも分かっており、どちらも通し運転の実装ではなく、
要素そのものの既知の振る舞いである。

1. 第2要素は、既存の fact（birth_match・phone_match）に寄せない（手順3a は同じ
   行為の表が使う fact にしか寄せない。P37 改訂）。これは `run_fact_eval --use-oracle`
   でも「取りこぼし2件」として出る。**P64 改訂【v0.26】のあとは、この取りこぼしが
   「IR の単位の穴」として数に出る**（列が落ちた分、出力の表が禁止しない）
2. 第4要素の `compared_table_id` が None になる（12.4節の予想どおり。第82回 パートB）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.stage3_generate.ir_schema import ReviewGates  # noqa: E402
from src.stage3_generate.registry import Registry  # noqa: E402
from src.stage3_frontstage.run_frontstage import (  # noqa: E402
    Frontstage,
    clause_input,
    columns_from_facts,
    gates_by_element,
    load_run_items,
    merge_gates,
    oracle_llms,
    run,
)

REGISTRY_PATH = ROOT / "registry" / "registry.json"
GOLD_DIR = ROOT / "testdata" / "ir_gold"
# 第14条: 要素そのものの既知の振る舞いで食い違う1件（module の docstring 参照）
ART14 = "aoi_johokanri_art14"


class Recorder:
    """中身の LLM に渡ったプロンプトを控える(つなぎ目の確認用)。"""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.prompts: list[str] = []

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        self.prompts.append(prompt)
        return self.inner.complete_json(prompt, temperature=temperature)


@pytest.fixture(scope="module")
def items() -> list[dict]:
    return load_run_items(root=ROOT)


@pytest.fixture(scope="module")
def oracle_run() -> dict:
    """正解を返す偽の LLM で開発用25件の先頭5件（正解 IR 5件）を流した結果。"""
    from src.stage3_frontstage.run_frontstage import RUN_SETS

    return run(
        (RUN_SETS[0],),
        REGISTRY_PATH,
        use_oracle=True,
        limit=5,
        root=ROOT,
        verbose=False,
    )


def gold_ir(clause_id: str) -> dict:
    return json.loads((GOLD_DIR / f"{clause_id}.json").read_text(encoding="utf-8"))["ir"]


# --------------------------------------------------------------------------
# つなぎ目（前の要素の出力が次の要素の入力になる。P63）
# --------------------------------------------------------------------------


def test_each_element_receives_the_output_of_the_one_before(items):
    """①→②→③→④のつなぎ目が、実際にその値で動いていること。"""
    llms = oracle_llms(items)
    recorders = {
        "action_llm": Recorder(llms["action_llm"]),
        "fact_llm": Recorder(llms["fact_llm"]),
        "row_llm": Recorder(llms["row_llm"]),
    }
    stage = Frontstage(Registry.load(REGISTRY_PATH), **recorders)
    out = stage.run_clause(clause_input(items[0]["gold"]))

    # ①→②: 第2要素のプロンプトに、第1要素が決めた Action の名前と語句が入る
    action_name = out.action.action.normalized
    assert action_name == "操作"
    assert any(action_name in p for p in recorders["fact_llm"].prompts)
    assert any(out.action.action.surface in p for p in recorders["fact_llm"].prompts)

    # ②→③: 第3要素の列は、第2要素が確定させた fact そのもの
    assert [c.variable for c in out.columns] == [
        f.variable for f in out.facts.facts.new_facts
    ]
    assert out.row.table["input_columns"] == [c.variable for c in out.columns]
    assert any(
        all(c.variable in p for c in out.columns)
        for p in recorders["row_llm"].prompts
    )

    # ③→④: 第4要素は第3要素の表そのものを見る（判定先は表の ID から機械的に）
    assert out.level.target["entry_decision_id"] == out.row.table["decision_id"]
    assert out.ir_payload["new_decision_tables"] == [out.row.table]


def test_the_columns_come_from_the_second_element_not_from_the_gold(items):
    """②→③のつなぎ目は、第2要素の**出力**から列を作る（P46）。"""
    llms = oracle_llms(items)
    registry = Registry.load(REGISTRY_PATH)
    stage = Frontstage(registry, **llms)
    out = stage.run_clause(clause_input(items[0]["gold"]))
    columns = columns_from_facts(out.facts, registry)
    assert [c.variable for c in columns] == [c.variable for c in out.columns]
    assert all(c.primitive == "passthrough" for c in columns)
    # 区分の値の列は「その他」を持つ（D45）
    assert all("その他" in c.domain() for c in columns)


def test_the_element_order_is_action_facts_rows_level(items):
    """LLM を呼ぶのは第1〜第3要素だけで、第4要素は規則だけ（12.2節）。"""
    stage = Frontstage(Registry.load(REGISTRY_PATH), **oracle_llms(items))
    out = stage.run_clause(clause_input(items[0]["gold"]))
    assert out.llm_calls["element4"] == 0
    assert out.llm_calls["element1"] > 0
    assert out.llm_calls["element2"] > 0
    assert out.llm_calls["element3"] == 1


# --------------------------------------------------------------------------
# 条文と条文の間（教師あり。P63）
# --------------------------------------------------------------------------


def test_the_gold_is_taught_between_clauses(items):
    """正解の Action・fact・表が、次の条文の前に足される（P63・P13・P42）。"""
    registry = Registry.load(REGISTRY_PATH)
    stage = Frontstage(registry, **oracle_llms(items))
    gold = items[0]["gold"]
    before_actions = {a["name"] for a in registry.action_ledger}
    before_facts = {f["variable"] for f in registry.fact_registry}
    before_tables = {t["decision_table_id"] for t in registry.decision_tables}

    log = stage.teach(gold)
    assert log

    after_actions = {a["name"] for a in registry.action_ledger}
    after_facts = {f["variable"] for f in registry.fact_registry}
    after_tables = {t["decision_table_id"] for t in registry.decision_tables}
    # 第1要素の正解の Action（ゴールデンパスは「操作」が新規）
    assert after_actions - before_actions == {"操作"}
    # 第2要素の正解の fact
    assert after_facts - before_facts == {
        "operator_role",
        "target_environment",
        "requested_privilege",
    }
    # 第3要素の正解の表（層1。呼び口の印は D16 の形）
    assert after_tables - before_tables == {"dt_privileged_operation"}
    entry = next(
        t for t in registry.decision_tables
        if t["decision_table_id"] == "dt_privileged_operation"
    )
    assert entry["entry_points"] == [{"actor": "あおい", "action": "操作"}]
    # 条文の語句は台帳に残る（次の条文の手順3a の動詞の一致に効く）
    taught = next(a for a in registry.action_ledger if a["name"] == "操作")
    assert taught["surfaces"]


def test_teaching_adds_the_gold_not_the_output(items):
    """足すのは前段の出力ではなく正解（P13）。出力が違っても台帳は正解で育つ。"""
    registry = Registry.load(REGISTRY_PATH)
    stage = Frontstage(registry, **oracle_llms(items))
    gold = items[1]["gold"]  # 第11条①（正解の Action は「使用」）
    stage.teach(gold)
    assert any(a["name"] == "使用" for a in registry.action_ledger)
    taught = next(a for a in registry.action_ledger if a["name"] == "使用")
    assert taught["kind"] == "concrete"
    assert taught["approved_by"] == "Kazuhiro"


# --------------------------------------------------------------------------
# ゲートを IR 1件にまとめる
# --------------------------------------------------------------------------


def test_the_gates_of_the_four_elements_are_merged_into_one_ir():
    """要素ごとのゲートは OR でまとまる。"""
    first = ReviewGates(action_surface_unverified=True)
    second = ReviewGates(fact_value_unverified=True)
    third = ReviewGates(row_fact_unused=True, row_multi_norm=True)
    fourth = ReviewGates(level_new_primitive=True)
    merged = merge_gates(first, second, third, fourth)
    assert merged.gate_names() == [
        "action_surface_unverified",
        "fact_value_unverified",
        "row_fact_unused",
        "row_multi_norm",
        "level_new_primitive",
    ]
    assert gates_by_element(merged) == {
        "element1": ["action_surface_unverified"],
        "element2": ["fact_value_unverified"],
        "element3": ["row_fact_unused", "row_multi_norm"],
        "element4": ["level_new_primitive"],
    }


def test_the_merged_gates_are_the_ones_the_ir_carries(items):
    """IR の review_gates は、4つの要素のゲートと IR 由来のゲートの和になる。"""
    stage = Frontstage(Registry.load(REGISTRY_PATH), **oracle_llms(items))
    out = stage.run_clause(clause_input(items[0]["gold"]))
    assert out.ir.review_gates.gate_names() == out.gates.gate_names()
    for element in (out.action, out.facts, out.row, out.level):
        for name in element.gates.gate_names():
            assert name in out.gates.gate_names()
    # 新しい Action・新しい fact は未承認なので、IR 由来のゲートが立つ（D14）
    assert "new_action_unapproved" in out.gates.gate_names()
    assert "new_fact_unapproved" in out.gates.gate_names()


# --------------------------------------------------------------------------
# パートB の完了の条件（正解を返す偽の LLM で正解 IR 5件）
# --------------------------------------------------------------------------


def test_the_mocked_run_reproduces_four_of_the_five_gold_irs(oracle_run):
    """4件は action・facts・表・level_determination が正解 IR と同じになる。"""
    items = oracle_run["items"]
    assert len(items) == 5
    assert oracle_run["summary"]["slipped"] == 0
    reproduced = []
    for item in items:
        if item["clause_id"] == ART14:
            continue
        ir = item["result"]["ir"]
        want = gold_ir(item["clause_id"])
        assert ir["action"]["normalized"] == want["action"]["normalized"]
        assert ir["action"]["is_new"] == want["action"]["is_new"]
        assert [f["variable"] for f in ir["facts"]["new_facts"]] == [
            f["variable"] for f in want["facts"]["new_facts"]
        ]
        assert ir["level_determination"] == want["level_determination"]
        # 表は振る舞いで比べる（P51）。全値の組み合わせで結論が一致する
        element3 = item["element3"]
        assert element3["comparable"]
        assert element3["holes"] == 0
        assert element3["same"] == element3["combinations"]
        reproduced.append(item["clause_id"])
    assert len(reproduced) == 4


def test_the_one_difference_is_article_14_and_both_reasons_are_known(oracle_run):
    """第14条だけが食い違い、その2つの理由は要素そのものの既知の振る舞いである。"""
    item = next(i for i in oracle_run["items"] if i["clause_id"] == ART14)
    ir = item["result"]["ir"]
    want = gold_ir(ART14)
    # 行為は正解どおり
    assert ir["action"]["normalized"] == want["action"]["normalized"] == "伝達"
    # 1. 第2要素が既存の fact に寄せない（手順3a の寄せ先の範囲。P37 改訂）
    assert want["facts"]["referenced_facts"] == ["birth_match", "phone_match"]
    assert ir["facts"]["referenced_facts"] == []
    # P64 改訂【v0.26】: 列を対応づけて比べるので、比べられない件ではなくなった。
    # 落とした2列は「正解にだけある列」として出て、穴（IR の単位）として数に出る
    element3 = item["element3"]
    assert element3["comparable"] is True
    assert element3["gold_only"] == ["birth_match", "phone_match"]
    assert element3["out_only"] == []
    assert element3["holes"] == 8
    assert element3["severe"] is True
    # 2. 第4要素の比べる相手（12.4節の予想どおり。第82回 パートB と同じ）
    assert want["level_determination"]["final"]["compared_table_id"] == "dt_transmission"
    assert ir["level_determination"]["final"]["compared_table_id"] is None
    assert ir["level_determination"]["final"]["action"] == "new_table"


def test_the_summary_counts_what_part_c_reports(oracle_run):
    """集計の欄（P64・P65）がそろっていること。"""
    s = oracle_run["summary"]
    assert s["items"] == 5
    assert s["element4_new_table"] == 5
    # P64 改訂【v0.26】: 比べられない件は無くなり、穴の数で見る
    assert s["not_comparable"] == 0
    assert s["items_with_holes"] == 1
    assert s["holes_without_suspicion"] == []
    assert s["routed_to_human"] == 5
    assert set(s["severe_by_element"]) == {
        "element1",
        "element2",
        "element3",
        "element4",
    }
    assert s["llm_calls_by_element"]["element4"] == 0


# --------------------------------------------------------------------------
# 比較型の fact の値のつなぎ目（P67。v0.26・第86回 パートA）
# --------------------------------------------------------------------------


def _comparison_facts_payload() -> dict:
    """②の出力の形（`ComparisonFact.to_json` は導いた値を出す。D59・D62）。"""
    from src.stage3_frontstage.fact_extractor import build_sources
    from src.stage3_generate.ir_schema import ComparisonFact, PassthroughFact

    comparison = ComparisonFact(
        variable="birth_match",
        primitive="date_match",
        sources=build_sources("birth_match", "date_match"),
    )
    passthrough = PassthroughFact(
        variable="disclosure_channel",
        possible_values=["口頭", "その他"],
        other_value_note="上記以外の経路",
        sources=build_sources("disclosure_channel", "passthrough"),
    )
    return {
        "new_facts": [comparison.to_json(), passthrough.to_json()],
        "referenced_facts": [],
        "value_additions": {},
    }


class _Proposal:
    """LLM が答えに書いた値の記録（`NewFactProposal` の必要な欄だけ）。"""

    def __init__(self, variable: str, primitive: str, ignored: list[str]) -> None:
        self.variable = variable
        self.primitive = primitive
        self.comparison_values_ignored = list(ignored)


class _Facts:
    def __init__(self, proposals: list[_Proposal]) -> None:
        self.trace = type("T", (), {"proposals": proposals})()


def test_comparison_values_equal_to_the_derived_ones_are_only_recorded():
    """書かれた値が導いた値と同じなら、記録だけでゲートは立てない（P67）。"""
    from src.stage3_frontstage.run_frontstage import (
        apply_comparison_value_rule,
        comparison_value_gates,
    )

    payload = _comparison_facts_payload()
    notes = apply_comparison_value_rule(
        _Facts([_Proposal("birth_match", "date_match", ["一致", "不一致", "未提供"])]),
        payload,
    )
    # つなぎ目で値を取り除く（D59。IR の型の検査は比較型に possible_values があると止める）
    comparison = next(f for f in payload["new_facts"] if f["variable"] == "birth_match")
    assert "possible_values" not in comparison
    # 記録は残る（書かれていた値と、導いた値の両方）
    assert [n.variable for n in notes] == ["birth_match", "birth_match"]
    assert all(n.derived == ["一致", "不一致", "未提供"] for n in notes)
    assert all(n.mismatch is False for n in notes)
    assert comparison_value_gates(notes).gate_names() == []


def test_comparison_values_that_differ_raise_the_suspicion_gate():
    """導いた値と違うときだけ、疑いのゲートを立てる（P67。2026-12-18 の判断 (A')）。"""
    from src.stage3_generate.ir_schema import SUSPICION_GATES
    from src.stage3_frontstage.run_frontstage import (
        apply_comparison_value_rule,
        comparison_value_gates,
    )

    notes = apply_comparison_value_rule(
        # LLM が「未提供」を落とした＝比較の意味を取り違えている疑い
        _Facts([_Proposal("birth_match", "date_match", ["一致", "不一致"])]),
        _comparison_facts_payload(),
    )
    mismatched = [n for n in notes if n.mismatch]
    assert [n.source for n in mismatched] == ["llm"]
    assert mismatched[0].written == ["一致", "不一致"]
    assert mismatched[0].derived == ["一致", "不一致", "未提供"]
    gates = comparison_value_gates(notes)
    assert gates.gate_names() == ["fact_comparison_values_mismatch"]
    # 疑いのゲート（人に回る。設計上の確認ではない）
    assert "fact_comparison_values_mismatch" in SUSPICION_GATES


def test_passthrough_facts_keep_their_values():
    """区分の値の fact には当てない（値も「その他」の注記もそのまま）。"""
    from src.stage3_frontstage.run_frontstage import apply_comparison_value_rule

    payload = _comparison_facts_payload()
    notes = apply_comparison_value_rule(
        _Facts([_Proposal("disclosure_channel", "passthrough", [])]), payload
    )
    kept = next(
        f for f in payload["new_facts"] if f["variable"] == "disclosure_channel"
    )
    assert kept["possible_values"] == ["口頭", "その他"]
    assert kept["other_value_note"] == "上記以外の経路"
    assert all(n.variable != "disclosure_channel" for n in notes)


def test_the_ir_type_check_passes_after_the_joint_removes_the_values():
    """つなぎ目で取り除いたあとは、IR の型の検査を通る（D59・D62。第84回の落ちた1件）。"""
    from src.stage3_generate.ir_schema import IRTypeError, clause_ir_from_json
    from src.stage3_frontstage.run_frontstage import apply_comparison_value_rule

    payload = json.loads(
        (GOLD_DIR / f"{ART14}.json").read_text(encoding="utf-8")
    )["ir"]
    payload["facts"] = _comparison_facts_payload()
    with pytest.raises(IRTypeError):
        clause_ir_from_json(payload)
    apply_comparison_value_rule(_Facts([]), payload["facts"])
    ir = clause_ir_from_json(payload)
    assert [f.variable for f in ir.facts.new_facts] == [
        "birth_match",
        "disclosure_channel",
    ]


# --------------------------------------------------------------------------
# 列を対応づけてから表を比べる（P64 改訂【v0.26】。第86回 パートB）
# --------------------------------------------------------------------------


def _table(rows: list[dict]) -> dict:
    """制限的な行＋既定の行（許可）の表（11.4節の形）。"""
    rows = [*rows, {"conditions": {}, "decision": "許可"}]
    return {
        "decision_id": "dt_test",
        "rule_rows": [
            {
                "row_id": f"r{i}",
                "position": i,
                "conditions": row["conditions"],
                "outputs": {"decision": row["decision"], "reason_code": "test"},
            }
            for i, row in enumerate(rows, start=1)
        ],
    }


def _column(name: str, values: list[str]):
    from src.stage3_frontstage.row_builder import FactColumn

    return FactColumn(variable=name, values=values)


def test_columns_that_differ_only_in_name_are_aligned():
    """名前だけが違う列は、値の集合が同じなら同じ列とみなす（P64 改訂）。"""
    from src.stage3_frontstage.run_frontstage import align_columns

    aligned = align_columns(
        [_column("area_type", ["立入制限区域"])],
        [_column("restricted_area_type", ["立入制限区域"])],
    )
    assert len(aligned) == 1
    assert aligned[0].how == "values"
    assert aligned[0].gold.variable == "area_type"
    assert aligned[0].out.variable == "restricted_area_type"
    assert aligned[0].values == ["立入制限区域", "その他"]


def test_an_added_column_that_narrows_the_prohibition_becomes_a_hole():
    """出力にだけある列が禁止を狭めると、IR の単位の穴になる（第2要素の付け足し）。"""
    from src.stage3_frontstage.run_frontstage import (
        align_columns,
        compare_behaviour_aligned,
    )

    gold = _table([{"conditions": {"device": "私有機器"}, "decision": "禁止"}])
    out = _table(
        [
            {
                "conditions": {"device": "私有機器", "usage_status": "使用"},
                "decision": "禁止",
            }
        ]
    )
    aligned = align_columns(
        [_column("device", ["私有機器"])],
        [_column("device", ["私有機器"]), _column("usage_status", ["使用"])],
    )
    assert [c.how for c in aligned] == ["name", "out_only"]
    comparison = compare_behaviour_aligned(gold, out, aligned)
    assert comparison["compared"]
    # device=私有機器・usage_status=その他 で、正解は禁止・出力は許可
    assert comparison["holes"] == 1
    assert comparison["hole_examples"][0]["combination"]["usage_status"] == "その他"
    assert comparison["over_prohibited"] == 0


def test_a_dropped_column_becomes_over_prohibition():
    """正解にだけある列（落とし）は、出力が広く禁止するので禁止しすぎになる。"""
    from src.stage3_frontstage.run_frontstage import (
        align_columns,
        compare_behaviour_aligned,
    )

    gold = _table(
        [
            {
                "conditions": {"device": "私有機器", "usage_status": "使用"},
                "decision": "禁止",
            }
        ]
    )
    out = _table([{"conditions": {"device": "私有機器"}, "decision": "禁止"}])
    aligned = align_columns(
        [_column("device", ["私有機器"]), _column("usage_status", ["使用"])],
        [_column("device", ["私有機器"])],
    )
    assert [c.how for c in aligned] == ["name", "gold_only"]
    comparison = compare_behaviour_aligned(gold, out, aligned)
    assert comparison["holes"] == 0
    assert comparison["over_prohibited"] == 1


# --------------------------------------------------------------------------
# 値も対応づけてから比べる（P68【v0.27】。第88回 パートA）
# --------------------------------------------------------------------------


def test_values_judged_as_a_notation_difference_are_treated_as_the_same_value():
    """「表記の違い」と判定された値は同じ値とみなし、穴にしない（P68）。"""
    from src.stage3_frontstage.run_frontstage import (
        align_columns,
        compare_behaviour_aligned,
    )

    gold = _table([{"conditions": {"requested_privilege": "特権"}, "decision": "禁止"}])
    out = _table(
        [{"conditions": {"requested_privilege": "特権アカウント"}, "decision": "禁止"}]
    )
    gold_columns = [_column("requested_privilege", ["特権"])]
    out_columns = [_column("requested_privilege", ["特権アカウント"])]

    # 値を対応づけないと、正解の「特権」が出力の表のどの行にも当たらず穴になる
    plain = compare_behaviour_aligned(
        gold, out, align_columns(gold_columns, out_columns)
    )
    assert plain["holes"] == 1
    assert plain["over_prohibited"] == 1

    aligned = align_columns(
        gold_columns,
        out_columns,
        [
            {
                "out_fact": "requested_privilege",
                "out_value": "特権アカウント",
                "gold_fact": "requested_privilege",
                "gold_value": "特権",
            }
        ],
    )
    assert aligned[0].value_map == {"特権": "特権アカウント"}
    # 対応づけた値は組み合わせに1つだけ入る（「特権」と「特権アカウント」を別々に流さない）
    assert aligned[0].values == ["特権", "その他"]
    comparison = compare_behaviour_aligned(gold, out, aligned)
    assert comparison["holes"] == 0
    assert comparison["over_prohibited"] == 0
    assert comparison["aligned_values"] == 1


def test_a_severe_value_mistake_stays_a_different_value():
    """重大な「値の取り違え」は対応づけない（別の値のまま数える。P68）。"""
    from src.stage3_frontstage.run_frontstage import (
        align_columns,
        compare_behaviour_aligned,
    )

    gold = _table([{"conditions": {"work_type": "休日労働"}, "decision": "禁止"}])
    out = _table([{"conditions": {"work_type": "休日"}, "decision": "禁止"}])
    # 第2要素の評価が重大（value_mistaken）と判定した値は notation_pairs に入らない
    aligned = align_columns(
        [_column("work_type", ["休日労働"])], [_column("work_type", ["休日"])], []
    )
    assert aligned[0].value_map == {}
    assert set(aligned[0].values) == {"休日労働", "休日", "その他"}
    comparison = compare_behaviour_aligned(gold, out, aligned)
    assert comparison["holes"] == 1
    assert comparison["aligned_values"] == 0


def test_the_notation_pairs_come_from_the_saved_second_element_trace(items):
    """保存した②の Trace から、既存の判定どおりの「表記の違い」の組が取れる（P68）。"""
    from src.stage3_frontstage.run_frontstage import notation_pairs_from_json

    saved = json.loads(
        (ROOT / "docs" / "eval" / "frontstage_all37_20261213_v025_14b.json").read_text(
            encoding="utf-8"
        )
    )
    clause_id = "ipa_secguide_v4_6_7_1"
    item = next(i for i in saved["items"] if i["clause_id"] == clause_id)
    gold = next(i["gold"] for i in items if i["gold"]["gold_id"] == clause_id)

    pairs = notation_pairs_from_json(gold, item["result"]["elements"]["element2"])
    assert pairs == [
        {
            "out_fact": "requested_privilege",
            "out_value": "特権アカウント",
            "gold_fact": "requested_privilege",
            "gold_value": "特権",
        }
    ]
