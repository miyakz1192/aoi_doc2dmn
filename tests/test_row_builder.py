"""第3要素「行の構成」のテスト(前段設計書11章 v0.18・第68回 パートA3・パートB)。

手順ごとに1つずつ確かめる。特に HANDOFF が名指しした3点を押さえる。

1. **必要な側の列が「その他」のセルになること**(P48・D45)
2. **既定の行が必ず最後にあること**(P48・D47)
3. **例外の語でゲートが立つこと**(P50・P53)

パートB の完了の条件(「正解の表を出力として入れると、5件すべてで穴・禁止しすぎ・
段の違いが0になる」)と、パートC の完了の条件(書き出した3つの答えから組んだ表が、
正解の表と振る舞いが同じになること)も、ここで確かめる。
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
    gate_kind,
)
from src.stage3_generate.registry import Registry  # noqa: E402
from src.stage3_frontstage.row_builder import (  # noqa: E402
    DECISION_ALLOW,
    DECISION_ESCALATE,
    DECISION_FORBIDDEN,
    DEFAULT_REASON,
    EXCEPTION_WORDS,
    OTHER_VALUE,
    ROW_PROMPT,
    ROW_PROMPT_MARKER,
    WILDCARD,
    FactColumn,
    RowAnswer,
    RowBuilder,
    find_exception_words,
    format_cell,
    parse_cell,
    read_direction,
    rule_only_answer,
    table_identity,
    validate_answer,
)
from src.stage3_frontstage.run_row_eval import (  # noqa: E402
    ROW_GOLD_FILE,
    columns_from_gold,
    combinations,
    compare_behaviour,
    evaluate_first,
    gold_table,
    load_row_gold,
    row_gold_answers,
    run,
)
from src.stage3_frontstage.run_fact_eval import load_items  # noqa: E402


class ScriptedJsonLlm:
    """決まった答えを返す偽の LLM(手順2 の差し替え用)。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def complete_json(self, prompt, *, temperature):
        self.prompts.append(prompt)
        return self.responses.pop(0)


def columns_abc():
    return [
        FactColumn(variable="role", values=["経理担当"], kind="主体の属性"),
        FactColumn(variable="place", values=["社外", "出張先"], kind="状況"),
    ]


def build(answer: dict, columns=None, clause_text="社外で閲覧してはならない。"):
    columns = columns or columns_abc()
    llm = ScriptedJsonLlm([answer])
    builder = RowBuilder(llm)
    return builder.build(
        key="sample_clause_1",
        clause_ref="見本規程 第1条",
        clause_text=clause_text,
        action_name="閲覧",
        action_surface="閲覧",
        columns=columns,
    )


# --------------------------------------------------------------------------
# 手順1: 列と値を並べ、例外の語を見る
# --------------------------------------------------------------------------


def test_step_one_finds_the_exception_words_of_p53():
    assert find_exception_words("やむを得ない場合を除き、持ち出さないこと。") == ["除き"]
    assert find_exception_words("禁止する。ただし、所属長の承認を得た場合はこの限りでない。") == [
        "ただし",
        "この限りでない",
    ]
    assert find_exception_words("社外で閲覧してはならない。") == []


def test_step_one_also_looks_at_the_sourced_context():
    hit = find_exception_words(
        "持ち出さないこと。", [{"text": "ただし、許可を得た場合は認める", "where": "節の親文"}]
    )
    assert hit == ["ただし"]


def test_the_exception_word_raises_the_suspicion_gate():
    """P50: 例外で許可の行を上に置く条文は、この要素では作らずに人に回す。"""
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"},
        clause_text="経理担当は社外で閲覧してはならない。ただし、承認を得た場合はこの限りでない。",
    )
    assert built.gates.row_exception_detected is True
    assert gate_kind("row_exception_detected") == "suspicion"
    assert "除き" not in built.trace.exception_words


# --------------------------------------------------------------------------
# 手順2: プロンプト
# --------------------------------------------------------------------------


def test_the_prompt_asks_only_the_three_questions_and_keeps_its_marker():
    """プロンプトの印が消えると、単体テストと評価が手順を見分けられなくなる。"""
    assert ROW_PROMPT_MARKER in ROW_PROMPT
    for word in ("値の向き", "行の分け方", "結論の段"):
        assert word in ROW_PROMPT
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"}
    )
    assert built.trace.llm_calls == 1


def test_the_prompt_shows_the_columns_and_their_values():
    llm = ScriptedJsonLlm(
        [{"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role"]], "level": "禁止"}]
    )
    RowBuilder(llm).build(
        key="k",
        clause_ref="見本規程 第1条",
        clause_text="社外で閲覧してはならない。",
        action_name="閲覧",
        action_surface="閲覧",
        columns=columns_abc(),
    )
    prompt = llm.prompts[0]
    assert "role: 値 「経理担当」" in prompt
    assert "place: 値 「社外」・「出張先」" in prompt


def test_the_prompt_examples_are_not_taken_from_the_five_gold_irs():
    """第52回 K81 と同じ歯止め。この回の評価の対象は正解 IR 5件そのものである。

    P47(b) の例(第21条第3項の「妊産婦が請求したとき」「18歳未満」)は 5件の1件の
    中身なので、プロンプトでは中立な作り話の例に差し替えてある。
    """
    from src.stage3_frontstage.run_fact_eval import gold_values

    for item in load_items(ROOT / "testdata" / "ir_gold"):
        gold = item["gold"]
        assert gold["ir"]["clause_text"] not in ROW_PROMPT
        for value in gold_values(gold):
            if len(value.value) >= 2:
                assert value.value not in ROW_PROMPT, value.value
            if value.quote and len(value.quote) >= 3:
                assert value.quote not in ROW_PROMPT, value.quote


# --------------------------------------------------------------------------
# 手順3: 答えの確かめ
# --------------------------------------------------------------------------


def test_step_three_reads_the_two_directions_and_nothing_else():
    assert read_direction("forbidden") == "forbidden"
    assert read_direction(" REQUIRED ") == "required"
    assert read_direction("必要な側") == "required"
    # 両方の語が入った答えは読めない(向きが混ざった)
    assert read_direction("forbidden または required") is None
    assert read_direction("どちらでもない") is None


def test_an_unreadable_direction_falls_back_to_forbidden_and_raises_the_gate():
    built = build(
        {
            "columns": {"role": "forbidden/required", "place": "forbidden"},
            "rows": [["role", "place"]],
            "level": "禁止",
        }
    )
    assert built.gates.row_direction_mixed is True
    assert built.trace.validated.unreadable_directions == ["role"]
    # 禁止の側に倒すので、条文が挙げた値がセルに入る
    assert built.table["rule_rows"][0]["conditions"]["role"] == "経理担当"


def test_a_column_with_no_direction_is_treated_the_same_way():
    built = build({"columns": {"role": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"})
    assert built.trace.validated.missing_directions == ["place"]
    assert built.gates.row_direction_mixed is True


def test_a_row_column_that_is_not_a_fact_is_dropped():
    built = build(
        {
            "columns": {"role": "forbidden", "place": "forbidden"},
            "rows": [["role", "存在しない列"]],
            "level": "禁止",
        }
    )
    assert built.trace.validated.unknown_row_columns == ["存在しない列"]
    assert built.table["rule_rows"][0]["conditions"]["place"] == WILDCARD


def test_a_level_outside_the_two_values_falls_back_to_prohibition():
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "許可"}
    )
    assert built.trace.validated.invalid_level == "許可"
    assert built.table["rule_rows"][0]["outputs"]["decision"] == DECISION_FORBIDDEN


# --------------------------------------------------------------------------
# 手順4: 行を組む(P48・P49)
# --------------------------------------------------------------------------


def test_a_forbidden_side_column_puts_its_values_in_the_cell_as_an_or():
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"}
    )
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions["role"] == "経理担当"
    assert conditions["place"] == '"社外","出張先"'
    assert parse_cell(conditions["place"]) == ["社外", "出張先"]


def test_a_required_side_column_becomes_the_reserved_other_cell():
    """P48・D45: 必要な側の値は、セルを「その他」にする。"""
    built = build(
        {"columns": {"role": "forbidden", "place": "required"}, "rows": [["role", "place"]], "level": "禁止"}
    )
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions["place"] == OTHER_VALUE
    assert conditions["role"] == "経理担当"


def test_the_default_row_is_always_the_last_row_and_allows():
    """P48・D47: 既定の行(すべて「-」→ 許可)はプログラムが必ず最後に置く。"""
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role"], ["place"]], "level": "禁止"}
    )
    rows = built.table["rule_rows"]
    last = rows[-1]
    assert last["outputs"] == {"decision": DECISION_ALLOW, "reason_code": DEFAULT_REASON}
    assert set(last["conditions"].values()) == {WILDCARD}
    assert [r["position"] for r in rows] == list(range(1, len(rows) + 1))
    # 既定の行は1枚の表に1行だけ
    assert sum(1 for r in rows if set(r["conditions"].values()) == {WILDCARD}) == 1


def test_the_restrictive_rows_come_before_the_default_row():
    """P49: 制限的な行を上に、既定の行を最後に置く(FIRST。D35)。"""
    built = build(
        {
            "columns": {"role": "forbidden", "place": "forbidden"},
            "rows": [["role", "place"]],
            "level": "エスカレーション",
        }
    )
    rows = built.table["rule_rows"]
    assert rows[0]["outputs"]["decision"] == DECISION_ESCALATE
    assert rows[-1]["outputs"]["decision"] == DECISION_ALLOW
    assert built.gates.row_escalation is True
    assert gate_kind("row_escalation") == "design_check"


def test_two_rows_raise_the_multi_norm_design_check():
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role"], ["place"]], "level": "禁止"}
    )
    assert built.gates.row_multi_norm is True
    assert gate_kind("row_multi_norm") == "design_check"
    assert len(built.table["rule_rows"]) == 3


def test_a_column_used_in_no_restrictive_row_raises_the_suspicion_gate():
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role"]], "level": "禁止"}
    )
    assert built.gates.row_fact_unused is True
    # どの列が使われなかったかは Trace に残す(ゲートの説明文は種類だけ)
    assert built.trace.gate_reasons == ["制限的な行に使われていない列: place"]


def test_a_required_comparison_column_cannot_be_written_and_goes_to_a_human():
    """RU3: 比較型は「その他」を持たない(D45)ので、必要な側のセルが書けない。

    値を作らずにその列を行から外し、`row_fact_unused`(疑い)で人に回す。
    """
    columns = [
        FactColumn(
            variable="birth_match",
            values=["一致"],
            primitive="date_match",
            all_values=["一致", "不一致", "未提供"],
        )
    ]
    built = build(
        {"columns": {"birth_match": "required"}, "rows": [["birth_match"]], "level": "禁止"},
        columns=columns,
    )
    assert built.trace.build_notes["required_cell_unavailable"] == ["birth_match"]
    # すべて「-」の制限的な行は落とす(どの組み合わせでも禁止になる行になるため)
    assert built.trace.build_notes["all_wildcard_rows_dropped"] == 1
    assert len(built.table["rule_rows"]) == 1
    assert built.table["rule_rows"][0]["outputs"]["decision"] == DECISION_ALLOW
    assert built.gates.row_fact_unused is True


def test_the_table_keeps_the_shape_of_the_approved_gold_irs():
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"}
    )
    table = built.table
    assert table["decision_table_id"] == "dt_sample_clause_1"
    assert table["decision_id"] == "decision_sample_clause_1"
    assert table["decision_name"] == "閲覧可否判定"
    assert table["input_columns"] == ["role", "place"]
    assert table["knowledge_sources"] == ["ks_action_request"]
    first = table["rule_rows"][0]
    assert first["row_id"] == "id_r_sample_clause_1_1"
    assert first["decision_table_id"] == "dt_sample_clause_1"
    assert set(first) == {"row_id", "decision_table_id", "position", "conditions", "outputs"}


def test_the_identity_is_built_mechanically_from_the_key():
    identity = table_identity("mhlw_r7dec_art11_1", "使用")
    assert identity["decision_table_id"] == "dt_mhlw_r7dec_art11_1"
    assert identity["decision_name"] == "使用可否判定"


# --------------------------------------------------------------------------
# 手順5: 整合条件(C5)
# --------------------------------------------------------------------------


def test_step_five_finds_a_cell_value_outside_the_possible_values():
    """C5: セルの値は possible_values(「その他」を含む)にある。"""
    built = build(
        {"columns": {"role": "forbidden", "place": "forbidden"}, "rows": [["role", "place"]], "level": "禁止"}
    )
    assert built.trace.cell_violations == []
    # 値を書き換えた表は C5 で見つかる
    from src.stage3_frontstage.row_builder import BuiltRow, check_cells

    bad = [BuiltRow(conditions={"role": "営業担当", "place": WILDCARD}, decision="禁止", reason_code="x", kind="restrictive")]
    assert check_cells(bad, columns_abc()) == [
        {"position": 1, "variable": "role", "value": "営業担当"}
    ]


# --------------------------------------------------------------------------
# 11.4節: 規則だけの下限
# --------------------------------------------------------------------------


def test_the_rule_only_version_uses_no_llm_and_puts_every_column_in_one_row():
    answer = rule_only_answer(columns_abc())
    assert answer.columns == {"role": "forbidden", "place": "forbidden"}
    assert answer.rows == [["role", "place"]]
    assert answer.level == DECISION_FORBIDDEN
    builder = RowBuilder(None)
    built = builder.build(
        key="k",
        clause_ref="見本規程 第1条",
        clause_text="社外で閲覧してはならない。",
        action_name="閲覧",
        action_surface="閲覧",
        columns=columns_abc(),
        rule_only=True,
    )
    assert built.trace.llm_calls == 0
    assert built.trace.rule_only is True
    assert len(built.table["rule_rows"]) == 2


# --------------------------------------------------------------------------
# パートB: 表としての振る舞いで比べる(P51・P52)
# --------------------------------------------------------------------------


def test_the_combinations_include_the_reserved_other_for_passthrough():
    columns = columns_abc()
    assert columns[0].domain() == ["経理担当", OTHER_VALUE]
    assert columns[1].domain() == ["社外", "出張先", OTHER_VALUE]
    assert len(combinations(columns)) == 2 * 3


def test_a_comparison_column_runs_every_value_it_can_take():
    """P51: 比較型は取れる値すべて(「その他」は持たない。D45)。"""
    column = FactColumn(
        variable="birth_match", values=["一致"], primitive="date_match",
        all_values=["一致", "不一致", "未提供"],
    )
    assert column.domain() == ["一致", "不一致", "未提供"]
    assert OTHER_VALUE not in column.domain()


def test_first_takes_the_first_matching_row():
    table = {
        "rule_rows": [
            {"row_id": "r1", "position": 1, "conditions": {"a": "x"}, "outputs": {"decision": "禁止"}},
            {"row_id": "r2", "position": 2, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}},
        ]
    }
    assert evaluate_first(table, {"a": "x"})["row_id"] == "r1"
    assert evaluate_first(table, {"a": "y"})["decision"] == "許可"


def test_the_three_error_kinds_of_p52_are_counted_separately():
    columns = [FactColumn(variable="a", values=["x"])]
    def table(cell, decision):
        return {
            "rule_rows": [
                {"row_id": "r1", "position": 1, "conditions": {"a": cell}, "outputs": {"decision": decision}},
                {"row_id": "r2", "position": 2, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}},
            ]
        }
    gold = table("x", DECISION_FORBIDDEN)
    # 穴: 正解が禁止の組み合わせが許可になる
    hole = {"rule_rows": [{"row_id": "r", "position": 1, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}}]}
    assert compare_behaviour(gold, hole, columns)["holes"] == 1
    # 禁止しすぎ: 正解が許可の組み合わせが禁止になる
    over = table(WILDCARD, DECISION_FORBIDDEN)
    result = compare_behaviour(gold, over, columns)
    assert (result["holes"], result["over_prohibited"]) == (0, 1)
    # 段の違い: 禁止とエスカレーションの取り違え
    swapped = table("x", DECISION_ESCALATE)
    result = compare_behaviour(gold, swapped, columns)
    assert (result["holes"], result["over_prohibited"], result["level_differs"]) == (0, 0, 1)


def test_the_row_text_is_not_compared():
    """P51: 行の書き方・数・順序が違っても、振る舞いが同じなら正しい。"""
    columns = [FactColumn(variable="a", values=["x", "y"])]
    one_row = {
        "rule_rows": [
            {"row_id": "r1", "position": 1, "conditions": {"a": '"x","y"'}, "outputs": {"decision": "禁止"}},
            {"row_id": "r2", "position": 2, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}},
        ]
    }
    two_rows = {
        "rule_rows": [
            {"row_id": "s1", "position": 1, "conditions": {"a": "x"}, "outputs": {"decision": "禁止"}},
            {"row_id": "s2", "position": 2, "conditions": {"a": "y"}, "outputs": {"decision": "禁止"}},
            {"row_id": "s3", "position": 3, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}},
        ]
    }
    assert compare_behaviour(one_row, two_rows, columns)["behaviour_matches"] is True


def test_the_gold_table_as_output_shows_no_error_on_all_five_gold_irs():
    """パートB の完了の条件: 正解の表を出力として入れると5件すべて0になる。"""
    registry = Registry.load(ROOT / "registry" / "registry.json")
    items = load_items(ROOT / "testdata" / "ir_gold")
    assert len(items) == 5
    for item in items:
        gold = item["gold"]
        columns = columns_from_gold(gold, registry)
        table = gold_table(gold)
        result = compare_behaviour(table, table, columns)
        assert (result["holes"], result["over_prohibited"], result["level_differs"]) == (
            0,
            0,
            0,
        ), gold["gold_id"]
        assert result["behaviour_matches"] is True


# --------------------------------------------------------------------------
# パートC: 正解 IR から書き出した3つの答え
# --------------------------------------------------------------------------


def test_the_row_gold_covers_the_five_gold_irs_in_the_manifest_order():
    payload = load_row_gold(ROOT / ROW_GOLD_FILE)
    items = load_items(ROOT / "testdata" / "ir_gold")
    assert [i["gold_id"] for i in payload["items"]] == [i["gold"]["gold_id"] for i in items]
    for entry in payload["items"]:
        answers = entry["answers"]
        assert set(answers["columns"].values()) <= {"forbidden", "required"}
        assert answers["level"] in (DECISION_FORBIDDEN, DECISION_ESCALATE)
        assert answers["rows"]
        if not entry.get("expressible", True):
            assert entry["inexpressible_reason"]


def test_the_columns_of_the_answers_are_the_facts_of_the_gold_ir():
    registry = Registry.load(ROOT / "registry" / "registry.json")
    answers = row_gold_answers(load_row_gold(ROOT / ROW_GOLD_FILE))
    for item in load_items(ROOT / "testdata" / "ir_gold"):
        gold = item["gold"]
        names = {c.variable for c in columns_from_gold(gold, registry)}
        entry = answers[gold["gold_id"]]
        assert set(entry["answers"]["columns"]) == names, gold["gold_id"]
        for row in entry["answers"]["rows"]:
            assert set(row) <= names


def test_the_answers_reproduce_the_gold_table_for_the_expressible_items():
    """パートC の完了の条件: 書き出した答えから組んだ表が正解と同じ振る舞いになる。"""
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE,
        use_gold_answer=True,
        verbose=False,
    )
    assert out["summary"]["items"] == 5
    expressible = out["summary_expressible"]
    assert expressible["items"] == 3
    assert expressible["behaviour_matches"] == 3
    assert (expressible["holes"], expressible["over_prohibited"], expressible["level_differs"]) == (0, 0, 0)
    # 表せない2件は、落ちる向きが記録どおりである(第68回 要判断1・要判断2)
    by_id = {i["gold_id"]: i for i in out["items"]}
    assert by_id["mhlw_r7dec_art21_3"]["comparison"]["over_prohibited"] == 6
    assert by_id["mhlw_r7dec_art21_3"]["comparison"]["holes"] == 0
    assert by_id["aoi_johokanri_art14"]["comparison"]["holes"] == 8
    # 穴のある件は疑いのゲートで人に回る(すり抜けではない)
    assert by_id["aoi_johokanri_art14"]["suspicion_gates"] == ["row_fact_unused"]
    assert out["summary"]["slipped"] == 0


def test_the_rule_only_version_matches_the_three_typical_clauses():
    """11.4節: 規則だけの版がどこまで届くかの下限。"""
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE,
        rule_only=True,
        verbose=False,
    )
    assert out["summary_expressible"]["behaviour_matches"] == 3
    # 表せない2件では穴が出て、ゲートが1つも立たない(すり抜け)
    assert out["summary"]["slipped"] == 2


# --------------------------------------------------------------------------
# ゲートの種類(P53)
# --------------------------------------------------------------------------


def test_the_five_row_gates_are_split_into_suspicion_and_design_check():
    assert set(SUSPICION_GATES) >= {
        "row_fact_unused",
        "row_direction_mixed",
        "row_exception_detected",
    }
    assert set(DESIGN_CHECK_GATES) >= {"row_multi_norm", "row_escalation"}
    from src.stage3_generate.ir_schema import ReviewGates

    gates = ReviewGates(
        row_fact_unused=True,
        row_direction_mixed=True,
        row_exception_detected=True,
        row_multi_norm=True,
        row_escalation=True,
    )
    assert gates.gate_names() == [
        "row_fact_unused",
        "row_direction_mixed",
        "row_exception_detected",
        "row_multi_norm",
        "row_escalation",
    ]
    assert len(gates.reasons()) == 5
