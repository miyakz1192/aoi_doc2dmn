"""4つの要素の通し運転のテスト(前段設計書 v0.25 13章・第84回 パートB)。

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
   でも「取りこぼし2件」として出る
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
    assert item["element3"]["comparable"] is False
    assert item["element3"]["why_not_comparable"] == "列の名前が違う"
    # 2. 第4要素の比べる相手（12.4節の予想どおり。第82回 パートB と同じ）
    assert want["level_determination"]["final"]["compared_table_id"] == "dt_transmission"
    assert ir["level_determination"]["final"]["compared_table_id"] is None
    assert ir["level_determination"]["final"]["action"] == "new_table"


def test_the_summary_counts_what_part_c_reports(oracle_run):
    """集計の欄（P64・P65）がそろっていること。"""
    s = oracle_run["summary"]
    assert s["items"] == 5
    assert s["element4_new_table"] == 5
    assert s["not_comparable"] == 1
    assert s["routed_to_human"] == 5
    assert set(s["severe_by_element"]) == {
        "element1",
        "element2",
        "element3",
        "element4",
    }
    assert s["llm_calls_by_element"]["element4"] == 0
