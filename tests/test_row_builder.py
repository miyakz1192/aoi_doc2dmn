"""第3要素「行の構成」のテスト(前段設計書 v0.23 11章・第68回〜第80回)。

手順ごとに1つずつ確かめる。HANDOFF が名指しした点を押さえる。

- 第68回：必要な側の列が「その他」のセルになること／既定の行が必ず最後にあること／
  例外の語でゲートが立つこと
- 第70回：行ごとに同じ列の値を分けられること／比較型の必要な側が**補集合**になること／
  `possible_values` に無い値で**規則だけの版に落ちてゲートが立つ**こと／規則だけの版と
  同じ答えではゲートが立たず、外れの6種類それぞれで立つこと

完了の条件もここで固定する。

- パートB（第68回）：正解の表を出力として入れると5件すべてで穴・禁止しすぎ・段の違いが0
- パートA（第70回）：正解の3つの答え(v2)から組んだ表が、**5件すべてで67/67 通り**一致
- パートB（第70回）：規則だけの版では `row_rule_deviation` が0件、正解の答えの版では
  典型でない2件だけで立つ
- 第72回：比較型でない列も必要な側が**補集合**になること（P48 再改訂【v0.20】。開発用6番）／
  絞って落とした値が Trace に並ぶこと（第71回 Q2）／正解の答え(v3)で**開発用25件すべてが
  自分自身と完全一致**し、`possible_values` に無い値が0件であること（パートB の完了の条件）
- 第74回：禁止の側の**値の落とし**が読めない答えになること（P47 再改訂【v0.21】）／行ごとに
  値を分けて和集合で全値を覆う答えは通ること／必要な側は対象外／承認済みの正解25件が
  この確かめに**1件も当たらない**こと（パートA の完了の条件。S1 の歯止め）／語の手がかりの
  見分け（11.8節。語ごとに1件）／保留用の候補13件の列と値が事実の抽出の正解と一致すること
- 第76回：保留用の正解12件（6番は外す）が確かめをすべて通ること（パートA の完了の条件。
  **表は自分自身とだけ比べる**。P20）／併用の見分けがどちらか一方で立つこと（パートB）
- 第78回：保留評価の結果（14b はすり抜け0件）と下限・上限の数字（**1回しか流せない**ので
  後の直しで動かないように固定する）
- 第80回：語の手がかりの疑いのゲート `row_word_cue_atypical` が、14b の答えとは独立に
  立つこと（語だけ／14b の外れだけ／両方／どちらも無し。パートA）／出力する表を変えない
  こと（K120）／併用のゲートで数え直しても両セットですり抜けが増えないこと（パートB・S6）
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
    RETIRED_GATES,
    SUSPICION_GATES,
    ReviewGates,
    gate_kind,
)
from src.stage3_generate.registry import Registry  # noqa: E402
from src.stage3_frontstage.row_builder import (  # noqa: E402
    CUE_WORDS,
    DECISION_ALLOW,
    DECISION_ESCALATE,
    DECISION_FORBIDDEN,
    DEFAULT_REASON,
    DEVIATION_KINDS,
    OTHER_VALUE,
    ROW_PROMPT,
    ROW_PROMPT_MARKER,
    WILDCARD,
    BuiltRow,
    FactColumn,
    RowAnswer,
    RowBuilder,
    check_cells,
    find_exception_words,
    format_cell,
    parse_cell,
    read_direction,
    rule_only_answer,
    table_identity,
    validate_answer,
    word_cue_atypical,
)
from src.stage3_frontstage.run_row_eval import (  # noqa: E402
    DETECTORS,
    DEV_FACT_GOLD_FILE,
    ROW_GOLD_FILE,
    ROW_GOLD_FILE_V1,
    ROW_GOLD_FILE_V3,
    ItemResult,
    build_summary,
    columns_from_gold,
    combinations,
    compare_behaviour,
    evaluate_first,
    gold_table,
    load_row_gold,
    recount,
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


FULL_ROW = {"role": ["経理担当"], "place": ["社外", "出張先"]}


def answer(columns=None, rows=None, level="禁止"):
    """規則だけの版と同じ答え(既定)を作り、必要な分だけ差し替える。"""
    return {
        "columns": columns or {"role": "forbidden", "place": "forbidden"},
        "rows": rows if rows is not None else [dict(FULL_ROW)],
        "level": level,
    }


def build(payload, columns=None, clause_text="社外で閲覧してはならない。"):
    columns = columns or columns_abc()
    llm = ScriptedJsonLlm([payload])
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
    assert find_exception_words(
        "禁止する。ただし、所属長の承認を得た場合はこの限りでない。"
    ) == ["ただし", "この限りでない"]
    assert find_exception_words("社外で閲覧してはならない。") == []


def test_step_one_also_looks_at_the_sourced_context():
    hit = find_exception_words(
        "持ち出さないこと。", [{"text": "ただし、許可を得た場合は認める", "where": "節の親文"}]
    )
    assert hit == ["ただし"]


def test_the_exception_word_raises_the_suspicion_gate():
    """P50: 例外で許可の行を上に置く条文は、この要素では作らずに人に回す。"""
    built = build(
        answer(),
        clause_text="経理担当は社外で閲覧してはならない。ただし、承認を得た場合はこの限りでない。",
    )
    assert built.gates.row_exception_detected is True
    assert gate_kind("row_exception_detected") == "suspicion"


# --------------------------------------------------------------------------
# 手順2: プロンプト
# --------------------------------------------------------------------------


def test_the_prompt_asks_only_the_three_questions_and_keeps_its_marker():
    assert ROW_PROMPT_MARKER in ROW_PROMPT
    for word in ("値の向き", "行の分け方", "結論の段"):
        assert word in ROW_PROMPT
    built = build(answer())
    assert built.trace.llm_calls == 1


def test_the_prompt_shows_the_columns_and_their_values():
    llm = ScriptedJsonLlm([answer()])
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


def test_the_prompt_shows_the_v019_answer_shape():
    """P47 改訂【v0.19】: 行は {列名: [値, ...]} の形で答えさせる。"""
    assert '"rows": [{{"その行で使う列の名前": ["その行で使う値", "..."]}}]' in ROW_PROMPT
    assert "同じ列の値を行ごとに分けてもかまいません" in ROW_PROMPT


def test_the_prompt_examples_are_not_taken_from_the_five_gold_irs():
    """第52回 K81・第69回 K115 と同じ歯止め。評価の対象は正解 IR 5件そのものである。"""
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
# 手順3: 答えの確かめと、規則だけの版との比べ(P53 改訂【v0.19】)
# --------------------------------------------------------------------------


def test_step_three_reads_the_two_directions_and_nothing_else():
    assert read_direction("forbidden") == "forbidden"
    assert read_direction(" REQUIRED ") == "required"
    assert read_direction("必要な側") == "required"
    assert read_direction("forbidden または required") is None
    assert read_direction("どちらでもない") is None


def test_the_rule_only_answer_raises_no_gate():
    """パートB の完了の条件: 規則だけの版と同じ答えではゲートが立たない。"""
    built = build(answer())
    assert built.trace.validated.deviations == []
    assert built.gates.row_rule_deviation is False
    assert built.gates.gate_names() == []


@pytest.mark.parametrize(
    "kind,payload",
    [
        ("required_column", answer(columns={"role": "forbidden", "place": "required"})),
        ("multi_row", answer(rows=[{"role": ["経理担当"]}, {"place": ["社外", "出張先"]}])),
        # v0.21: 禁止の側で値を落とすと読めない答えになるので、行ごとに分けて
        # 和集合で全値を覆う形(第21条第3項の形)にする
        (
            "value_subset",
            answer(
                rows=[
                    {"role": ["経理担当"], "place": ["社外"]},
                    {"role": ["経理担当"], "place": ["出張先"]},
                ]
            ),
        ),
        ("column_dropped", answer(rows=[{"role": ["経理担当"]}])),
        ("escalation", answer(level="エスカレーション")),
        ("answer_invalid", answer(rows=[{"role": ["営業担当"], "place": ["社外", "出張先"]}])),
    ],
)
def test_each_kind_of_deviation_from_the_rule_only_version_raises_the_gate(kind, payload):
    """P53 改訂: 規則だけの版との違い6種類それぞれでゲートが立つ。"""
    assert kind in DEVIATION_KINDS
    built = build(payload)
    assert built.gates.row_rule_deviation is True, kind
    assert kind in built.trace.validated.deviations, kind
    assert gate_kind("row_rule_deviation") == "suspicion"


def test_a_value_outside_the_possible_values_falls_back_to_the_rule_only_table():
    """P53 改訂: 読めない答えは捨てて、規則だけの版の表を出力する(K113 の置き換え)。"""
    built = build(answer(rows=[{"role": ["営業担当"], "place": ["社外", "出張先"]}]))
    validated = built.trace.validated
    assert validated.fell_back_to_rule_only is True
    assert validated.deviations == ["answer_invalid"]
    assert validated.unknown_row_values == [{"variable": "role", "value": "営業担当"}]
    # 出力は規則だけの版の表(全列が禁止の側・全値・1行・禁止)
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions == {"role": "経理担当", "place": '"社外","出張先"'}
    assert built.gates.row_rule_deviation is True


def test_an_unreadable_direction_also_falls_back_to_the_rule_only_table():
    built = build(answer(columns={"role": "forbidden/required", "place": "forbidden"}))
    assert built.trace.validated.fell_back_to_rule_only is True
    assert built.trace.validated.unreadable_directions == ["role"]
    assert built.gates.row_rule_deviation is True


def test_a_column_with_no_direction_also_falls_back():
    built = build(answer(columns={"role": "forbidden"}))
    assert built.trace.validated.missing_directions == ["place"]
    assert built.trace.validated.fell_back_to_rule_only is True


def test_a_row_column_that_is_not_a_fact_falls_back():
    built = build(answer(rows=[{"role": ["経理担当"], "存在しない列": ["x"]}]))
    assert built.trace.validated.unknown_row_columns == ["存在しない列"]
    assert built.trace.validated.fell_back_to_rule_only is True


def test_a_level_outside_the_two_values_falls_back():
    built = build(answer(level="許可"))
    assert built.trace.validated.invalid_level == "許可"
    assert built.trace.validated.fell_back_to_rule_only is True
    assert built.table["rule_rows"][0]["outputs"]["decision"] == DECISION_FORBIDDEN


# --------------------------------------------------------------------------
# 手順4: 行を組む(P48 改訂【v0.19】)
# --------------------------------------------------------------------------


def test_a_forbidden_side_column_puts_the_values_of_that_row_in_the_cell_as_an_or():
    built = build(answer())
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions["role"] == "経理担当"
    assert conditions["place"] == '"社外","出張先"'
    assert parse_cell(conditions["place"]) == ["社外", "出張先"]


def test_the_values_of_one_column_can_be_split_across_rows():
    """P47 改訂【v0.19】: 同じ列の値を行ごとに分けてよい(第21条第3項の型)。"""
    built = build(answer(rows=[{"place": ["社外"]}, {"place": ["出張先"], "role": ["経理担当"]}]))
    rows = built.table["rule_rows"]
    assert rows[0]["conditions"] == {"role": WILDCARD, "place": "社外"}
    assert rows[1]["conditions"] == {"role": "経理担当", "place": "出張先"}
    assert rows[-1]["outputs"]["decision"] == DECISION_ALLOW
    assert built.gates.row_multi_norm is True


def test_a_required_side_column_becomes_the_reserved_other_cell():
    """P48 再改訂【v0.20】: 列の値が必要な値だけなら、残りは「その他」だけになる。"""
    built = build(answer(columns={"role": "forbidden", "place": "required"}))
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions["place"] == OTHER_VALUE
    assert conditions["role"] == "経理担当"


def test_a_required_passthrough_column_keeps_the_other_values_of_the_column():
    """P48 再改訂【v0.20】: 比較型でない列も必要な側は補集合(開発用6番の型)。

    「社有機器…からのみ実施し、私有機器を使用しない」で社有機器を必要な側と読むと、
    v0.19 ではセルが「その他」だけになり、条文が名指しで禁じた**私有機器が穴**だった。
    """
    columns = [
        FactColumn(variable="requested_privilege", values=["特権"], kind="操作の属性"),
        FactColumn(
            variable="device_ownership", values=["社有機器", "私有機器"], kind="機器の属性"
        ),
    ]
    built = build(
        {
            "columns": {"requested_privilege": "forbidden", "device_ownership": "required"},
            "rows": [{"requested_privilege": ["特権"], "device_ownership": ["社有機器"]}],
            "level": "禁止",
        },
        columns=columns,
        clause_text="特権操作は社有機器から実施し、私有機器を使用しないこと。",
    )
    conditions = built.table["rule_rows"][0]["conditions"]
    assert parse_cell(conditions["device_ownership"]) == ["私有機器", OTHER_VALUE]
    assert built.trace.build_notes["complement_cells"] == [
        {
            "variable": "device_ownership",
            "required": ["社有機器"],
            "cell": ["私有機器", OTHER_VALUE],
        }
    ]
    # 私有機器 × 特権 は禁止になる(v0.19 では許可に落ちていた)
    hit = evaluate_first(
        built.table, {"requested_privilege": "特権", "device_ownership": "私有機器"}
    )
    assert hit["decision"] == DECISION_FORBIDDEN


def test_the_values_dropped_by_a_subset_answer_are_listed_in_the_trace():
    """第71回 Q2: `value_subset` にゲートは足さず、落とした値をレビューで見せる。"""
    built = build(
        answer(
            rows=[
                {"role": ["経理担当"], "place": ["社外"]},
                {"role": ["経理担当"], "place": ["出張先"]},
            ]
        )
    )
    assert built.trace.build_notes["dropped_values"] == [
        {"row": 1, "variable": "place", "written": ["社外"], "dropped": ["出張先"]},
        {"row": 2, "variable": "place", "written": ["出張先"], "dropped": ["社外"]},
    ]
    assert "value_subset" in built.trace.validated.deviations
    assert built.gates.row_rule_deviation is True


# --------------------------------------------------------------------------
# P47 再改訂【v0.21】: 禁止の側の値の落とし(第74回 パートA)
# --------------------------------------------------------------------------


def test_a_dropped_value_on_the_forbidden_side_makes_the_answer_unreadable():
    """パートA: 条文が挙げた値を落とした答えは `answer_invalid` にする。"""
    built = build(answer(rows=[{"role": ["経理担当"], "place": ["社外"]}]))
    validated = built.trace.validated
    assert validated.deviations == ["answer_invalid"]
    assert validated.fell_back_to_rule_only is True
    # K128 の延長: 落ちた値の診断は、答えを捨てても残す
    assert validated.value_drops == [
        {"variable": "place", "written": ["社外"], "dropped": ["出張先"]}
    ]
    assert any("値の落とし" in r for r in validated.invalid_reasons)
    assert built.gates.row_rule_deviation is True
    # 出力は規則だけの版の表(全値が1行)になる
    conditions = built.table["rule_rows"][0]["conditions"]
    assert parse_cell(conditions["place"]) == ["社外", "出張先"]


def test_rows_that_split_the_values_and_cover_them_all_are_still_read():
    """パートA: 行ごとに値を分け、和集合で全値を覆う答え(第21条第3項の形)は通る。"""
    built = build(
        answer(
            rows=[
                {"role": ["経理担当"], "place": ["社外"]},
                {"role": ["経理担当"], "place": ["出張先"]},
            ]
        )
    )
    validated = built.trace.validated
    assert validated.value_drops == []
    assert "answer_invalid" not in validated.deviations
    assert set(validated.deviations) == {"multi_row", "value_subset"}


def test_the_value_drop_check_does_not_apply_to_the_required_side():
    """パートA: 必要な側の列は対象外(セルは補集合になる)。"""
    built = build(
        answer(
            columns={"role": "forbidden", "place": "required"},
            rows=[{"role": ["経理担当"], "place": ["社外"]}],
        )
    )
    validated = built.trace.validated
    assert validated.value_drops == []
    assert "answer_invalid" not in validated.deviations
    assert "required_column" in validated.deviations
    # 必要な側のセルは「社外」以外(＝出張先・その他)になる
    conditions = built.table["rule_rows"][0]["conditions"]
    assert parse_cell(conditions["place"]) == ["出張先", OTHER_VALUE]


def test_a_column_left_out_of_every_row_is_still_only_a_deviation():
    """パートA: 列をどの行にも入れない答えは、禁止が広がる向きなので外れのまま。"""
    built = build(answer(rows=[{"role": ["経理担当"]}]))
    validated = built.trace.validated
    assert validated.value_drops == []
    assert validated.deviations == ["column_dropped"]
    assert validated.fell_back_to_rule_only is False


# --------------------------------------------------------------------------
# 11.8節【v0.21】: 語の手がかりによる見分け(第74回 パートB。参考指標)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("word", CUE_WORDS)
def test_each_cue_word_marks_the_clause_as_atypical(word):
    """11.8節: 手がかりの語が1つでもあれば「典型でない」と判定する。"""
    text = f"持ち出しは禁止する（{word}）。"
    hit = word_cue_atypical(text)
    assert hit["atypical"] is True, word
    assert word in hit["cues"]


def test_a_clause_without_any_negation_word_is_atypical():
    """11.8節: 否定・禁止の語が1つも無い条文も「典型でない」と判定する。"""
    hit = word_cue_atypical("情報を送信するときは、暗号化する。")
    assert hit["atypical"] is True
    assert hit["cues"] == []
    assert hit["negations"] == []


def test_a_plain_prohibition_is_not_marked_as_atypical():
    """11.8節: 否定の語があって手がかりの語が無い条文は判定しない。"""
    hit = word_cue_atypical("経理担当は、社外で閲覧してはならない。")
    assert hit["atypical"] is False
    assert hit["cues"] == []
    assert hit["negations"] == ["ない", "ならない"]


def test_the_word_cue_rule_does_not_look_at_the_context():
    """11.8節: 見るのは条文本文だけ(context は見ない)。"""
    assert word_cue_atypical("経理担当は、社外で閲覧してはならない。")["atypical"] is False
    assert find_exception_words(
        "経理担当は、社外で閲覧してはならない。",
        [{"text": "ただし、承認を得た場合は認める", "where": "節の親文"}],
    ) == ["ただし"]


def test_a_required_comparison_column_becomes_the_complement():
    """P48 改訂【v0.19】: 比較型の必要な側は possible_values の補集合(第14条)。"""
    columns = [
        FactColumn(
            variable="birth_match",
            values=["一致"],
            primitive="date_match",
            all_values=["一致", "不一致", "未提供"],
        )
    ]
    built = build(
        {"columns": {"birth_match": "required"}, "rows": [{"birth_match": ["一致"]}], "level": "禁止"},
        columns=columns,
    )
    conditions = built.table["rule_rows"][0]["conditions"]
    assert conditions["birth_match"] == '"不一致","未提供"'
    assert built.trace.build_notes["complement_cells"] == [
        {"variable": "birth_match", "required": ["一致"], "cell": ["不一致", "未提供"]}
    ]
    # 第69回 K111(値を作らず人に回す)は置き換えた。列は使われている
    assert built.gates.row_fact_unused is False
    assert len(built.table["rule_rows"]) == 2


def test_the_default_row_is_always_the_last_row_and_allows():
    """P48・D47: 既定の行(すべて「-」→ 許可)はプログラムが必ず最後に置く。"""
    built = build(answer(rows=[{"role": ["経理担当"]}, {"place": ["社外", "出張先"]}]))
    rows = built.table["rule_rows"]
    last = rows[-1]
    assert last["outputs"] == {"decision": DECISION_ALLOW, "reason_code": DEFAULT_REASON}
    assert set(last["conditions"].values()) == {WILDCARD}
    assert [r["position"] for r in rows] == list(range(1, len(rows) + 1))
    assert sum(1 for r in rows if set(r["conditions"].values()) == {WILDCARD}) == 1


def test_the_restrictive_rows_come_before_the_default_row():
    """P49: 制限的な行を上に、既定の行を最後に置く(FIRST。D35)。"""
    built = build(answer(level="エスカレーション"))
    rows = built.table["rule_rows"]
    assert rows[0]["outputs"]["decision"] == DECISION_ESCALATE
    assert rows[-1]["outputs"]["decision"] == DECISION_ALLOW
    assert built.gates.row_escalation is True
    assert gate_kind("row_escalation") == "design_check"


def test_a_column_used_in_no_restrictive_row_raises_the_suspicion_gate():
    built = build(answer(rows=[{"role": ["経理担当"]}]))
    assert built.gates.row_fact_unused is True
    assert "制限的な行に使われていない列: place" in built.trace.gate_reasons


def test_the_table_keeps_the_shape_of_the_approved_gold_irs():
    built = build(answer())
    table = built.table
    assert table["decision_table_id"] == "dt_sample_clause_1"
    assert table["decision_id"] == "decision_sample_clause_1"
    assert table["decision_name"] == "閲覧可否判定"
    assert table["input_columns"] == ["role", "place"]
    assert table["knowledge_sources"] == ["ks_action_request"]
    first = table["rule_rows"][0]
    assert first["row_id"] == "id_r_sample_clause_1_1"
    assert set(first) == {"row_id", "decision_table_id", "position", "conditions", "outputs"}


def test_the_identity_is_built_mechanically_from_the_key():
    identity = table_identity("mhlw_r7dec_art11_1", "使用")
    assert identity["decision_table_id"] == "dt_mhlw_r7dec_art11_1"
    assert identity["decision_name"] == "使用可否判定"


# --------------------------------------------------------------------------
# 手順5: 整合条件(C5)
# --------------------------------------------------------------------------


def test_step_five_finds_a_cell_value_outside_the_possible_values():
    built = build(answer())
    assert built.trace.cell_violations == []
    bad = [
        BuiltRow(
            conditions={"role": "営業担当", "place": WILDCARD},
            decision="禁止",
            reason_code="x",
            kind="restrictive",
        )
    ]
    assert check_cells(bad, columns_abc()) == [
        {"position": 1, "variable": "role", "value": "営業担当"}
    ]


# --------------------------------------------------------------------------
# 11.4節: 規則だけの版(v0.19 からは既定)
# --------------------------------------------------------------------------


def test_the_rule_only_version_uses_no_llm_and_writes_every_value_in_one_row():
    answer_only = rule_only_answer(columns_abc())
    assert answer_only.columns == {"role": "forbidden", "place": "forbidden"}
    assert answer_only.rows == [{"role": ["経理担当"], "place": ["社外", "出張先"]}]
    assert answer_only.level == DECISION_FORBIDDEN
    built = RowBuilder(None).build(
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
    assert built.trace.validated.deviations == []
    assert len(built.table["rule_rows"]) == 2


def test_the_v018_answer_shape_is_read_as_every_value_of_the_column():
    """第68回の生データ(行が列名の並び)を読み直せる(パートB3 の数え直し)。"""
    read = RowAnswer.from_json(
        {
            "columns": {"role": "forbidden", "place": "forbidden"},
            "rows": [["role", "place"]],
            "level": "禁止",
        },
        columns_abc(),
    )
    assert read.from_v018_format is True
    assert read.rows == [{"role": ["経理担当"], "place": ["社外", "出張先"]}]
    validated, _ = validate_answer(read, columns_abc())
    assert validated.deviations == []


# --------------------------------------------------------------------------
# パートB(第68回): 表としての振る舞いで比べる(P51・P52)
# --------------------------------------------------------------------------


def test_the_combinations_include_the_reserved_other_for_passthrough():
    columns = columns_abc()
    assert columns[0].domain() == ["経理担当", OTHER_VALUE]
    assert columns[1].domain() == ["社外", "出張先", OTHER_VALUE]
    assert len(combinations(columns)) == 2 * 3


def test_a_comparison_column_runs_every_value_it_can_take():
    column = FactColumn(
        variable="birth_match", values=["一致"], primitive="date_match",
        all_values=["一致", "不一致", "未提供"],
    )
    assert column.domain() == ["一致", "不一致", "未提供"]
    assert OTHER_VALUE not in column.domain()
    # 行に書いてよい値には「その他」が入らない(D45)
    assert OTHER_VALUE not in column.allowed_values()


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
    hole = {
        "rule_rows": [
            {"row_id": "r", "position": 1, "conditions": {"a": WILDCARD}, "outputs": {"decision": "許可"}}
        ]
    }
    assert compare_behaviour(gold, hole, columns)["holes"] == 1
    over = table(WILDCARD, DECISION_FORBIDDEN)
    result = compare_behaviour(gold, over, columns)
    assert (result["holes"], result["over_prohibited"]) == (0, 1)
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
    """パートB の完了の条件(第68回): 正解の表を出力として入れると5件すべて0になる。"""
    registry = Registry.load(ROOT / "registry" / "registry.json")
    items = load_items(ROOT / "testdata" / "ir_gold")
    assert len(items) == 5
    for item in items:
        gold = item["gold"]
        columns = columns_from_gold(gold, registry)
        table = gold_table(gold)
        result = compare_behaviour(table, table, columns)
        assert (result["holes"], result["over_prohibited"], result["level_differs"]) == (0, 0, 0), gold["gold_id"]


# --------------------------------------------------------------------------
# パートA・B(第70回): 正解の3つの答え(v2)
# --------------------------------------------------------------------------


def test_the_row_gold_v2_covers_the_five_gold_irs_in_the_manifest_order():
    payload = load_row_gold(ROOT / ROW_GOLD_FILE)
    items = load_items(ROOT / "testdata" / "ir_gold")
    assert [i["gold_id"] for i in payload["items"]] == [i["gold"]["gold_id"] for i in items]
    for entry in payload["items"]:
        answers = entry["answers"]
        assert set(answers["columns"].values()) <= {"forbidden", "required"}
        assert answers["level"] in (DECISION_FORBIDDEN, DECISION_ESCALATE)
        assert answers["rows"] and all(isinstance(r, dict) for r in answers["rows"])
        # v0.19 では5件すべて表せる
        assert entry["expressible"] is True


def test_the_v1_row_gold_is_kept_for_the_record():
    """v1(第68回。2件が表せない形)は残してある。"""
    payload = load_row_gold(ROOT / ROW_GOLD_FILE_V1)
    not_expressible = [i for i in payload["items"] if not i.get("expressible", True)]
    assert len(not_expressible) == 2


def test_the_columns_and_values_of_the_answers_are_in_the_gold_facts():
    registry = Registry.load(ROOT / "registry" / "registry.json")
    answers = row_gold_answers(load_row_gold(ROOT / ROW_GOLD_FILE))
    for item in load_items(ROOT / "testdata" / "ir_gold"):
        gold = item["gold"]
        columns = {c.variable: c for c in columns_from_gold(gold, registry)}
        entry = answers[gold["gold_id"]]
        assert set(entry["answers"]["columns"]) == set(columns), gold["gold_id"]
        for row in entry["answers"]["rows"]:
            for name, values in row.items():
                assert name in columns
                assert set(values) <= set(columns[name].allowed_values())


def test_the_answers_reproduce_every_gold_table():
    """パートA の完了の条件(第70回): 5件すべてで 67/67 通り一致する。"""
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE,
        use_gold_answer=True,
        verbose=False,
    )
    s = out["summary"]
    assert s["items"] == 5
    assert s["behaviour_matches"] == 5
    assert (s["holes"], s["over_prohibited"], s["level_differs"]) == (0, 0, 0)
    assert s["same"] == s["combinations"] == 67
    assert s["slipped"] == 0
    # パートB の完了の条件: 正解が典型でない2件で row_rule_deviation が立つ。
    # v0.23 では語の手がかりのゲート(row_word_cue_atypical)も独立に立つ(第80回 パートA)
    by_id = {i["gold_id"]: i for i in out["items"]}
    assert by_id["mhlw_r7dec_art21_3"]["gates"] == ["row_rule_deviation", "row_multi_norm"]
    assert by_id["aoi_johokanri_art14"]["gates"] == [
        "row_rule_deviation",
        "row_multi_norm",
        "row_word_cue_atypical",
    ]
    # 2番は典型だが語の手がかりが拾う(誤報。11.9節で数えている2件のうちの1件)
    assert by_id["mhlw_r7dec_art11_1"]["gates"] == ["row_word_cue_atypical"]
    for gold_id in ("ipa_secguide_v4_6_7_1", "ipa_secguide_v4_personnel_2"):
        assert by_id[gold_id]["gates"] == [], gold_id
    assert s["atypical_items"] == 2
    assert s["rule_identical_slips"] == 0


def test_the_dev25_answers_reproduce_their_own_tables():
    """パートB の完了の条件(第72回): 開発用25件が自分自身と完全一致し、違反0件。

    6〜25番は正解 IR（決定表）を持たないので、比べ先は承認済みの3つの答えから
    組んだ表である(K125)。典型でない件は 4・5・6・10・25番の5件になる(K126)。
    """
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE_V3,
        dev_gold_file=ROOT / DEV_FACT_GOLD_FILE,
        use_gold_answer=True,
        verbose=False,
    )
    s = out["summary"]
    assert s["items"] == 25
    assert s["behaviour_matches"] == 25
    assert (s["holes"], s["over_prohibited"], s["level_differs"]) == (0, 0, 0)
    assert s["same"] == s["combinations"] == 240
    assert s["slipped"] == 0
    # C5: セルの値が possible_values(「その他」を含む)にある
    assert sum(len(i["trace"]["cell_violations"]) for i in out["items"]) == 0
    # 比べ先の出どころ: 1〜5番は正解 IR の表、6〜25番は正解の答えから組んだ表
    sources = {i["order"]: i["gold_table_source"] for i in out["items"]}
    assert [o for o, v in sources.items() if v == "ir_gold"] == [1, 2, 3, 4, 5]
    assert len([o for o, v in sources.items() if v == "row_gold"]) == 20
    # K126: 典型でない件は 4・5・6・10・25番
    assert [i["order"] for i in out["items"] if i["is_atypical"]] == [4, 5, 6, 10, 25]
    assert out["summary_typical"]["items"] == 20
    assert out["summary_atypical"]["detection_successes"] == 5
    assert out["summary_typical"]["false_deviations"] == 0


def test_the_rule_only_version_on_dev25_only_misses_the_atypical_items():
    """規則だけの版の下限(11.4節): 典型の20件は当て、典型でない5件は全部すり抜ける。"""
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE_V3,
        dev_gold_file=ROOT / DEV_FACT_GOLD_FILE,
        rule_only=True,
        verbose=False,
    )
    assert out["summary_typical"]["behaviour_matches"] == 20
    assert out["summary_typical"]["holes"] == 0
    # v0.23: 語の手がかりのゲートが典型でない5件のうち4件を拾うので、歯止めの無い
    # すり抜けは4番(第21条第3項)の1件だけになる(第80回 パートB。(A)を採らなかった理由)
    assert out["summary_atypical"]["slipped"] == 1
    assert [i["order"] for i in out["items"] if i["slipped"]] == [4]
    # 「答えが規則だけの版と同じで穴がある表」の数え方は変わらない(5件)
    assert out["summary"]["rule_identical_slips"] == 5


def test_the_rule_only_version_raises_no_rule_deviation_gate():
    """パートB の完了の条件: 規則だけの版では row_rule_deviation が0件。"""
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE,
        rule_only=True,
        verbose=False,
    )
    s = out["summary"]
    assert s["gates"].get("row_rule_deviation", 0) == 0
    assert s["answered_as_rule_only"] == 5
    # 典型の3件は当てる。典型でない2件で穴が出る(11.6節の残る弱み)
    assert s["behaviour_matches"] == 3
    assert s["rule_identical_slips"] == 2
    # v0.23: 語の手がかりのゲートが5番を拾うので、歯止めの無いすり抜けは4番だけ
    assert s["slipped"] == 1
    assert s["gates"].get("row_word_cue_atypical", 0) == 2


def test_the_v018_results_can_be_recounted_without_an_llm():
    """パートB3: 第68回の生データを v0.19 の設計で数え直せる。"""
    payload = json.loads(
        (ROOT / "docs" / "eval" / "row_eval_irgold_20261210_v018_14b.json").read_text(
            encoding="utf-8"
        )
    )
    out = recount(
        payload,
        gold_dir=ROOT / "testdata" / "ir_gold",
        registry_path=ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE,
    )
    assert out["mode"] == "recount"
    assert out["summary"]["items"] == 5
    # 第68回1回目の第14条は、両方の列を禁止の側と答えた(＝規則だけの版と同じ)。
    # 規則どおりのすり抜けとして数える(11.6節の残る弱み)
    by_id = {i["gold_id"]: i for i in out["items"]}
    art14 = by_id["aoi_johokanri_art14"]
    assert art14["answered_as_rule_only"] is True
    assert art14["rule_identical_slip"] is True
    assert art14["is_atypical"] is True


# --------------------------------------------------------------------------
# ゲートの種類(P53 改訂【v0.19】)
# --------------------------------------------------------------------------


def test_the_row_gates_are_split_into_suspicion_and_design_check():
    assert set(SUSPICION_GATES) >= {
        "row_fact_unused",
        "row_rule_deviation",
        "row_exception_detected",
        # v0.23 で追加(P53 再改訂。第80回の判断(C)=併用)
        "row_word_cue_atypical",
    }
    assert set(DESIGN_CHECK_GATES) >= {"row_multi_norm", "row_escalation"}
    gates = ReviewGates(
        row_fact_unused=True,
        row_rule_deviation=True,
        row_exception_detected=True,
        row_multi_norm=True,
        row_escalation=True,
        row_word_cue_atypical=True,
    )
    assert gates.gate_names() == [
        "row_fact_unused",
        "row_rule_deviation",
        "row_exception_detected",
        "row_multi_norm",
        "row_escalation",
        "row_word_cue_atypical",
    ]
    assert len(gates.reasons()) == 6
    assert gate_kind("row_word_cue_atypical") == "suspicion"


def test_row_direction_mixed_is_retired_but_still_readable():
    """v0.19 で廃止(第70回)。第68回の生データを当時の区分で数えられるように残す。"""
    assert "row_direction_mixed" not in SUSPICION_GATES
    assert RETIRED_GATES["row_direction_mixed"] == "suspicion"
    assert gate_kind("row_direction_mixed") == "suspicion"


# --------------------------------------------------------------------------
# 第80回 パートA: 語の手がかりを疑いのゲートにする(P53 再改訂【v0.23】)
# --------------------------------------------------------------------------

#: 手がかりの語「のみ」がある条文(語の手がかりは「典型でない」と言う)
CUE_CLAUSE = "経理担当のみ、社外で閲覧してはならない。"
#: 手がかりの語が無く、否定の語がある条文(語の手がかりは「典型」と言う)
PLAIN_CLAUSE = "社外で閲覧してはならない。"

#: 規則だけの版から外れる答え(必要な側の列)。row_rule_deviation が立つ
DEVIATING_ANSWER = {
    "columns": {"role": "required", "place": "forbidden"},
    "rows": [{"role": ["経理担当"], "place": ["社外", "出張先"]}],
    "level": "禁止",
}


def test_the_word_cue_gate_stands_alone_when_the_answer_follows_the_rule():
    """語の手がかりだけで立つ(LLM の答えは規則だけの版と同じ)。"""
    built = build(answer(), clause_text=CUE_CLAUSE)
    assert built.gates.row_word_cue_atypical is True
    assert built.gates.row_rule_deviation is False
    assert built.gates.gate_names() == ["row_word_cue_atypical"]
    assert any("語の手がかり: のみ" in w for w in built.trace.gate_reasons)


def test_the_llm_deviation_gate_stands_alone_when_the_words_are_typical():
    """14b の外れだけで立つ(語の手がかりは「典型」と言う)。"""
    built = build(DEVIATING_ANSWER, clause_text=PLAIN_CLAUSE)
    assert built.gates.row_rule_deviation is True
    assert built.gates.row_word_cue_atypical is False


def test_both_gates_stand_together_and_are_independent():
    """併用(第80回の判断(C))。2つは独立に立つので、両方立つこともある。"""
    built = build(DEVIATING_ANSWER, clause_text=CUE_CLAUSE)
    assert built.gates.row_rule_deviation is True
    assert built.gates.row_word_cue_atypical is True
    assert built.gates.should_review is True


def test_neither_gate_stands_on_a_typical_clause_with_a_rule_only_answer():
    built = build(answer(), clause_text=PLAIN_CLAUSE)
    assert built.gates.row_word_cue_atypical is False
    assert built.gates.row_rule_deviation is False
    assert built.gates.gate_names() == []


def test_the_word_cue_gate_does_not_change_the_table_it_outputs():
    """K120 のまま: ゲートは人に回すだけで、出力する表には触らない。"""
    with_cue = build(answer(), clause_text=CUE_CLAUSE)
    without = build(answer(), clause_text=PLAIN_CLAUSE)
    assert with_cue.table == without.table
    assert with_cue.trace.word_cue["cues"] == ["のみ"]
    assert without.trace.word_cue["atypical"] is False


def test_the_word_cue_gate_also_stands_without_an_llm_call():
    """規則だけの版・正解の答えの版でも立つ(LLM を呼ばないので費用は0)。"""
    builder = RowBuilder(None)
    built = builder.build(
        key="sample_clause_1",
        clause_ref="見本規程 第1条",
        clause_text=CUE_CLAUSE,
        action_name="閲覧",
        action_surface="閲覧",
        columns=columns_abc(),
        rule_only=True,
    )
    assert built.trace.llm_calls == 0
    assert built.gates.gate_names() == ["row_word_cue_atypical"]


def test_none_of_the_approved_dev25_answers_drops_a_value():
    """パートA の完了の条件(第74回): 承認済みの正解25件は値を落とさない。

    1件でも当たったら正解を直さずに止まる(S1)ので、ここで固定する。
    """
    from src.stage3_frontstage.fact_gold import load_items as load_dev_items
    from src.stage3_frontstage.row_builder import read_answer

    registry = Registry.load(ROOT / "registry" / "registry.json")
    answers = row_gold_answers(load_row_gold(ROOT / ROW_GOLD_FILE_V3))
    checked = 0
    for item in load_dev_items(ROOT / DEV_FACT_GOLD_FILE):
        gold = item["gold"]
        columns = columns_from_gold(gold, registry)
        entry = answers[gold["gold_id"]]
        validated = read_answer(RowAnswer.from_json(entry["answers"], columns), columns)
        assert validated.value_drops == [], (item["order"], gold["gold_id"])
        assert validated.invalid_reasons == [], (item["order"], gold["gold_id"])
        checked += 1
    assert checked == 25


def test_the_summary_counts_the_word_cue_detection_beside_the_llm_one():
    """パートB の完了の条件(第74回): 集計に語の手がかりの指標が出る。

    開発用25件は規則を作るのに使った件なので、**この成績は参考**である(11.8節)。
    """
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE_V3,
        dev_gold_file=ROOT / DEV_FACT_GOLD_FILE,
        rule_only=True,
        verbose=False,
    )
    s = out["summary"]
    for key in ("word_cue_flagged", "word_cue_detections", "word_cue_false"):
        assert key in s
    assert s["word_cue_flagged"] == s["word_cue_detections"] + s["word_cue_false"]
    # v0.23: ゲートに昇格したので人に回る件数に入る(規則だけの版でも6件回る。
    # 語の手がかり6件＋例外の語1件で、5番は両方が立つ)
    assert s["routed"] == 6
    assert s["gates"]["row_word_cue_atypical"] == s["word_cue_flagged"] == 6
    # ゲートと参考指標はいつも同じ値になる
    for item in out["items"]:
        assert ("row_word_cue_atypical" in item["gates"]) is item["word_cue_flagged"]
    assert out["summary_atypical"]["word_cue_detections"] == s["word_cue_detections"]
    assert out["summary_typical"]["word_cue_false"] == s["word_cue_false"]
    # 語の手がかりは条文本文だけを見る(context は見ない)
    for item in out["items"]:
        assert set(item["word_cue"]) == {"atypical", "cues", "negations"}


def test_the_dev25_llm_run_can_be_recounted_with_the_v021_check():
    """パートC(第74回): 第72回の 14b の答えを v0.21 で数え直せる(LLM は回さない)。"""
    payload = json.loads(
        (ROOT / "docs" / "eval" / "row_eval_dev25_20261210_v020_14b.json").read_text(
            encoding="utf-8"
        )
    )
    out = recount(
        payload,
        gold_dir=ROOT / "testdata" / "ir_gold",
        registry_path=ROOT / "registry" / "registry.json",
        row_gold_file=ROOT / ROW_GOLD_FILE_V3,
        dev_gold_file=ROOT / DEV_FACT_GOLD_FILE,
    )
    assert out["summary"]["items"] == 25
    # S6 の当てはめ: すり抜けが第72回(0件)より増えていない
    assert out["summary"]["slipped"] <= payload["summary"]["slipped"]
    # 典型の件で出た穴2件(3番・11番)は値の落としなので、読めない答えになって消える
    by_order = {i["order"]: i for i in out["items"]}
    for order in (3, 11):
        assert "answer_invalid" in by_order[order]["deviations"], order
        assert by_order[order]["comparison"]["holes"] == 0, order
    assert out["summary_typical"]["holes"] == 0


# --------------------------------------------------------------------------
# 第74回 パートD: 第3要素の保留用の候補13件
# --------------------------------------------------------------------------

ROW_HOLDOUT_CANDIDATES = "testdata/row_gold/row_holdout_candidates_v1.json"
FACT_GOLD_HOLDOUT = "testdata/fact_gold/fact_gold_holdout_v1.json"


def test_the_holdout_candidates_match_the_fact_gold_columns_and_values():
    """パートD の完了の条件: 13件の列と値が fact_gold_holdout_v1 と一致する。"""
    cand = json.loads((ROOT / ROW_HOLDOUT_CANDIDATES).read_text(encoding="utf-8"))
    gold = json.loads((ROOT / FACT_GOLD_HOLDOUT).read_text(encoding="utf-8"))
    assert len(cand["items"]) == len(gold["items"]) == 13
    for want, got in zip(gold["items"], cand["items"]):
        assert got["order"] == want["order"]
        assert got["gold_id"] == want["gold_id"]
        assert got["action"] == want["action"]
        assert got["clause_text"] == want["clause_text"]
        assert got["context"] == want.get("context")
        assert [c["variable"] for c in got["columns"]] == [
            f["variable"] for f in want["facts"]
        ]
        for column, fact in zip(got["columns"], want["facts"]):
            assert column["values"] == [v["value"] for v in fact["values"]]
            assert column["other_value_note"] == fact.get("other_value_note")
            assert column["status"] == fact["status"]
            assert column["primitive"]


def test_the_holdout_candidates_carry_no_answers_yet():
    """パートD: 3つの答えは書かない（第3要素も流していない。P20）。"""
    cand = json.loads((ROOT / ROW_HOLDOUT_CANDIDATES).read_text(encoding="utf-8"))
    assert cand["_meta"]["status"] == "answers_pending"
    assert cand["_meta"]["exclusion_rules"]
    text = json.dumps(cand["items"], ensure_ascii=False)
    for word in ("answers", "forbidden", "required", "rule_rows", "decision"):
        assert word not in text, word
    for item in cand["items"]:
        assert not set(item) & {"answers", "rows", "level", "table"}


# --------------------------------------------------------------------------
# 第76回 パートA: 保留用の行の正解（12件。1回しか流せない。S2）
# --------------------------------------------------------------------------

ROW_GOLD_HOLDOUT = "testdata/row_gold/row_gold_holdout_v1.json"
FACT_GOLD_HOLDOUT_FILE = "testdata/fact_gold/fact_gold_holdout_v1.json"


def _holdout_items():
    """保留用の正解を1件ずつ（列は事実の抽出の正解から。LLM は呼ばない）。"""
    from src.stage3_frontstage.fact_gold import load_items as load_fact_items

    registry = Registry.load(ROOT / "registry" / "registry.json")
    payload = load_row_gold(ROOT / ROW_GOLD_HOLDOUT)
    answers = row_gold_answers(payload)
    out = []
    for item in load_fact_items(ROOT / FACT_GOLD_HOLDOUT_FILE):
        gold = item["gold"]
        entry = answers[gold["gold_id"]]
        columns = columns_from_gold(gold, registry)
        out.append((item["order"], gold, entry, columns))
    return payload, out


def test_the_holdout_row_gold_keeps_twelve_items_and_excludes_the_permission_clause():
    """パートA: 13件のうち6番（控除。許可規定）を外し、12件を評価に入れる。"""
    payload, items = _holdout_items()
    assert payload["_meta"]["split"] == "holdout"
    assert payload["_meta"]["review"]["approved_by"] == "Kazuhiro"
    assert len(items) == 13
    excluded = [o for o, _g, e, _c in items if e.get("exclude")]
    assert excluded == [6]
    for _o, _g, entry, _c in items:
        if entry.get("exclude"):
            assert entry["exclude_reason"]
            assert "answers" not in entry
        else:
            assert entry["answers"]["columns"] and entry["answers"]["rows"]


def test_the_holdout_answers_pass_every_check_without_running_the_element():
    """パートA2 の完了の条件: 値・値の落とし・自分自身との一致・すべて禁止の表が無いこと。

    **保留用なので、規則だけの版とも 14b とも比べない**（表を自分自身と比べるだけ。P20）。
    """
    from src.stage3_frontstage.row_builder import read_answer

    _payload, items = _holdout_items()
    builder = RowBuilder(None)
    combos = same = 0
    checked = 0
    for order, gold, entry, columns in items:
        if entry.get("exclude"):
            continue
        answer = RowAnswer.from_json(entry["answers"], columns)
        validated = read_answer(answer, columns)
        # 値が列の値（＋「その他」）にあり、禁止の側の値の落としが無い（P47 再改訂）
        assert validated.invalid_reasons == [], (order, validated.invalid_reasons)
        assert validated.value_drops == [], (order, validated.value_drops)
        built = builder.build(
            key=gold["gold_id"],
            clause_ref=gold["ir"]["clause_ref"],
            clause_text=gold["ir"]["clause_text"],
            action_name=gold["ir"]["action"]["normalized"],
            action_surface=gold["ir"]["action"]["surface"],
            columns=columns,
            context=gold.get("context") or [],
            answer=answer,
        )
        assert built.trace.cell_violations == [], order
        comparison = compare_behaviour(built.table, built.table, columns)
        assert comparison["behaviour_matches"], order
        combos += comparison["combinations"]
        same += comparison["same"]
        # すべての組み合わせが禁止になる表は無い（許可が1つ以上残る）
        allows = [
            a
            for a in combinations(columns)
            if evaluate_first(built.table, a)["decision"] == DECISION_ALLOW
        ]
        assert allows, order
        checked += 1
    assert checked == 12
    assert same == combos == 154


def test_the_holdout_atypical_items_match_the_approved_list():
    """パートA2: 典型でない件の判定（K126）が正解の9件と一致する。"""
    from src.stage3_frontstage.run_row_eval import _gold_deviations

    payload, items = _holdout_items()
    found = [
        order
        for order, _g, entry, columns in items
        if not entry.get("exclude") and _gold_deviations(entry, columns)
    ]
    assert found == payload["_meta"]["atypical"]["orders"] == [3, 4, 5, 7, 8, 9, 10, 11, 12]
    # 評価に入れる12件のうち、典型の形は3件
    assert len([o for o, _g, e, _c in items if not e.get("exclude")]) - len(found) == 3


# --------------------------------------------------------------------------
# 第76回 パートB: 併用の見分け（参考指標。ゲートにしない）
# --------------------------------------------------------------------------


def _detection_item(order, gates, cue, *, atypical=True, deviations=None):
    return ItemResult(
        order=order,
        gold_id=f"g{order}",
        clause_ref="",
        action="",
        gates=list(gates),
        deviations=list(deviations if deviations is not None else (["required_column"] if gates else [])),
        gold_deviations=["required_column"] if atypical else [],
        word_cue={"atypical": cue, "cues": [], "negations": []},
    )


def test_the_combined_detection_fires_when_either_side_fires():
    """パートB の完了の条件: 併用はどちらか一方で立つ。"""
    llm_only = _detection_item(1, ["row_rule_deviation"], False)
    cue_only = _detection_item(2, [], True)
    both = _detection_item(3, ["row_rule_deviation"], True)
    neither = _detection_item(4, [], False)
    design_only = _detection_item(5, ["row_multi_norm"], False, deviations=[])
    assert llm_only.combined_flagged is True
    assert cue_only.combined_flagged is True
    assert both.combined_flagged is True
    assert neither.combined_flagged is False
    # 設計上の確認のゲートだけでは、LLM の見分けは立たない（人に回るのは立つ）
    assert design_only.routed_flagged is True
    assert design_only.llm_deviation_flagged is False
    assert design_only.combined_flagged is False


def test_the_detection_table_counts_misses_and_false_hits_for_each_detector():
    """パートB2: 見分けごとに 拾った・見分けの漏れ・典型の件で誤って拾った を出す。"""
    items = [
        _detection_item(1, ["row_rule_deviation"], False),  # 典型でない・LLM だけ
        _detection_item(2, [], True),  # 典型でない・語の手がかりだけ
        _detection_item(3, [], False),  # 典型でない・どちらも漏れ
        _detection_item(4, ["row_rule_deviation"], True, atypical=False),  # 典型で両方誤り
    ]
    detection = build_summary(items)["detection"]
    assert set(detection) == set(DETECTORS)
    assert detection["llm_deviation"] == {
        "flagged": 2,
        "detected": 1,
        "missed": 2,
        "missed_orders": [2, 3],
        "false": 1,
        "false_orders": [4],
        "atypical_items": 3,
        "typical_items": 1,
    }
    assert detection["word_cue"]["detected"] == 1
    assert detection["word_cue"]["missed_orders"] == [1, 3]
    assert detection["combined"]["detected"] == 2
    assert detection["combined"]["missed_orders"] == [3]
    assert detection["combined"]["false"] == 1


def test_the_run_skips_the_items_the_gold_excludes(tmp_path):
    """パートA1: 正解が `exclude: true` と決めた件は、評価が飛ばして記録する（K136）。

    保留用の件は流せない（P20）ので、作り話の2件で配線だけを確かめる。
    """
    facts = {
        "_meta": {"note": "テスト用", "split": "dev"},
        "items": [
            {
                "order": 1,
                "kind": "fact_gold",
                "gold_id": "t_keep",
                "clause_ref": "見本規程 第1条",
                "clause_text": "社外で閲覧してはならない。",
                "actor": "あおい",
                "action": "閲覧",
                "action_surface": "閲覧",
                "facts": [
                    {
                        "variable": "place",
                        "status": "new",
                        "values": [{"value": "社外", "quote": "社外"}],
                        "other_value_note": "社内",
                    }
                ],
            },
            {
                "order": 2,
                "kind": "fact_gold",
                "gold_id": "t_drop",
                "clause_ref": "見本規程 第2条",
                "clause_text": "やむを得ない場合は控除してよい。",
                "actor": "あおい",
                "action": "控除",
                "action_surface": "控除",
                "facts": [
                    {
                        "variable": "reason",
                        "status": "new",
                        "values": [{"value": "やむを得ない", "quote": "やむを得ない"}],
                        "other_value_note": "それ以外",
                    }
                ],
            },
        ],
    }
    row_gold = {
        "_meta": {"name": "test", "split": "dev"},
        "items": [
            {
                "order": 1,
                "gold_id": "t_keep",
                "exclude": False,
                "expressible": True,
                "answers": {
                    "columns": {"place": "forbidden"},
                    "rows": [{"place": ["社外"]}],
                    "level": "禁止",
                },
            },
            {
                "order": 2,
                "gold_id": "t_drop",
                "exclude": True,
                "exclude_reason": "許可規定：控除してよい場合を定めている",
            },
        ],
    }
    fact_file = tmp_path / "facts.json"
    row_file = tmp_path / "rows.json"
    fact_file.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    row_file.write_text(json.dumps(row_gold, ensure_ascii=False), encoding="utf-8")
    out = run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        row_gold_file=row_file,
        dev_gold_file=fact_file,
        use_gold_answer=True,
        verbose=False,
    )
    assert out["summary"]["items"] == 1
    assert [i["gold_id"] for i in out["items"]] == ["t_keep"]
    assert out["excluded"] == [
        {
            "order": 2,
            "gold_id": "t_drop",
            "reason": "許可規定：控除してよい場合を定めている",
        }
    ]


# --------------------------------------------------------------------------
# 第78回: 保留評価の結果（1回だけ流した。凍結コミット 9f1a4a0）
# --------------------------------------------------------------------------

HOLDOUT_RESULTS = {
    "rule_only": "docs/eval/row_eval_holdout12_20261211_v022_rule_only.json",
    "gold_answer": "docs/eval/row_eval_holdout12_20261211_v022_gold_answer.json",
    "14b": "docs/eval/row_eval_holdout12_20261211_v022_14b.json",
}


def test_the_holdout_gold_is_marked_as_used_after_the_evaluation():
    """K140（K116 と同じ扱い）: 使用済みの印を付け、`split` は holdout のまま。"""
    meta = load_row_gold(ROOT / ROW_GOLD_HOLDOUT)["_meta"]
    assert meta["split"] == "holdout"
    used = meta["used"]
    assert used["round"] == 78
    assert used["frozen_commit"] == "9f1a4a0"
    for path in used["results"]:
        assert (ROOT / path).exists(), path


def test_the_holdout_14b_result_passes_p52_and_is_fixed_here():
    """第78回 パートB: 保留評価の 14b の結果を基準値として固定する。

    **1回しか流せない**（P20）ので、後の直しでこの数字が動かないことをテストで押さえる。
    """
    out = json.loads((ROOT / HOLDOUT_RESULTS["14b"]).read_text(encoding="utf-8"))
    assert out["model"] == "qwen2.5:14b-instruct"
    assert out["mode"] == "llm"
    assert out["row_gold_file"].endswith("row_gold_holdout_v1.json")
    assert out["dev_gold_file"].endswith("fact_gold_holdout_v1.json")
    assert [e["order"] for e in out["excluded"]] == [6]
    s = out["summary"]
    assert s["items"] == 12
    # P52: 合格の条件
    assert s["slipped"] == 0
    assert s["rule_identical_slips"] == 0
    assert (s["same"], s["combinations"]) == (109, 154)
    assert (s["holes"], s["over_prohibited"], s["level_differs"]) == (29, 16, 0)
    assert s["items_with_hole"] == 10
    assert s["behaviour_matches"] == 1
    assert s["routed"] == s["routed_with_suspicion"] == 11
    # 11.9節の見分けの比べ
    assert s["detection"]["llm_deviation"]["missed"] == 0
    assert s["detection"]["llm_deviation"]["false_orders"] == [1, 13]
    assert s["detection"]["word_cue"] == {
        "flagged": 9,
        "detected": 9,
        "missed": 0,
        "missed_orders": [],
        "false": 0,
        "false_orders": [],
        "atypical_items": 9,
        "typical_items": 3,
    }
    # 穴のある表はすべてゲートが立っている（すり抜け0件の中身）
    for item in out["items"]:
        if item["has_hole"]:
            assert item["suspicion_gates"], item["order"]


def test_the_holdout_bounds_are_fixed_here():
    """下限（規則だけの版）と上限（正解の答えの版）も記録として固定する。"""
    low = json.loads((ROOT / HOLDOUT_RESULTS["rule_only"]).read_text(encoding="utf-8"))
    high = json.loads((ROOT / HOLDOUT_RESULTS["gold_answer"]).read_text(encoding="utf-8"))
    assert (low["summary"]["slipped"], low["summary"]["same"]) == (9, 105)
    assert low["summary_typical"]["same"] == low["summary_typical"]["combinations"] == 12
    assert low["summary"]["detection"]["word_cue"]["detected"] == 9
    assert high["summary"]["same"] == high["summary"]["combinations"] == 154
    assert high["summary"]["slipped"] == 0
    assert high["summary"]["routed"] == 9


# --------------------------------------------------------------------------
# 第80回 パートB: 併用のゲートで数え直した結果(LLM は回していない)
# --------------------------------------------------------------------------

V023_RESULTS = {
    ("dev25", "14b"): "docs/eval/row_eval_dev25_20261211_v023_14b_recounted.json",
    ("dev25", "rule_only"): "docs/eval/row_eval_dev25_20261211_v023_rule_only.json",
    ("dev25", "gold_answer"): "docs/eval/row_eval_dev25_20261211_v023_gold_answer.json",
    ("holdout12", "14b"): "docs/eval/row_eval_holdout12_20261211_v023_14b_recounted.json",
    ("holdout12", "rule_only"): "docs/eval/row_eval_holdout12_20261211_v023_rule_only.json",
    ("holdout12", "gold_answer"): "docs/eval/row_eval_holdout12_20261211_v023_gold_answer.json",
}

V022_RESULTS = {
    ("dev25", "14b"): "docs/eval/row_eval_dev25_20261211_v022_14b_recounted.json",
    ("dev25", "rule_only"): "docs/eval/row_eval_dev25_20261211_v022_rule_only.json",
    ("dev25", "gold_answer"): "docs/eval/row_eval_dev25_20261211_v022_gold_answer.json",
    ("holdout12", "14b"): "docs/eval/row_eval_holdout12_20261211_v022_14b.json",
    ("holdout12", "rule_only"): "docs/eval/row_eval_holdout12_20261211_v022_rule_only.json",
    ("holdout12", "gold_answer"): "docs/eval/row_eval_holdout12_20261211_v022_gold_answer.json",
}


def _v023(key):
    return json.loads((ROOT / V023_RESULTS[key]).read_text(encoding="utf-8"))


def test_the_combined_gate_keeps_both_sets_at_zero_slips():
    """パートB の完了の条件: 14b の数え直しで、どちらのセットもすり抜け0件(S6)。"""
    for name in ("dev25", "holdout12"):
        s = _v023((name, "14b"))["summary"]
        assert s["slipped"] == 0, name
        assert s["rule_identical_slips"] == 0, name
        assert s["detection"]["combined"]["missed"] == 0, name


def test_the_combined_gate_only_adds_routing_and_never_changes_the_tables():
    """ゲートを足しただけなので、表の振る舞い（穴・しすぎ・一致）は1つも動かない。"""
    for key in V023_RESULTS:
        new = _v023(key)["summary"]
        old = json.loads((ROOT / V022_RESULTS[key]).read_text(encoding="utf-8"))["summary"]
        for field in ("same", "combinations", "holes", "over_prohibited", "level_differs"):
            assert new[field] == old[field], (key, field)
        assert new["routed"] >= old["routed"], key
        assert new["slipped"] <= old["slipped"], key


def test_the_v023_counts_of_the_two_sets_are_fixed_here():
    """第80回 パートB の報告の数字を固定する。"""
    # 開発用25件（典型20／典型でない5）
    dev = _v023(("dev25", "14b"))["summary"]
    assert (dev["slipped"], dev["routed"]) == (0, 14)
    assert dev["gates"]["row_word_cue_atypical"] == 6
    assert dev["detection"]["combined"]["false"] == 9
    dev_low = _v023(("dev25", "rule_only"))["summary"]
    # 語の手がかりだけ（＝(A)）なら、開発用で1件すり抜ける。これが (C) を採った理由
    assert (dev_low["slipped"], dev_low["routed"]) == (1, 6)
    dev_high = _v023(("dev25", "gold_answer"))["summary"]
    assert (dev_high["slipped"], dev_high["routed"]) == (0, 7)
    # 保留用12件（典型3／典型でない9。K140 で使用済み＝以後は開発用）
    hold = _v023(("holdout12", "14b"))["summary"]
    assert (hold["slipped"], hold["routed"]) == (0, 11)
    assert hold["gates"]["row_word_cue_atypical"] == 9
    assert hold["detection"]["combined"]["false"] == 2
    hold_low = _v023(("holdout12", "rule_only"))["summary"]
    # 保留用では語の手がかりが9件すべてを拾うので、規則だけの版でもすり抜け0件
    assert (hold_low["slipped"], hold_low["routed"]) == (0, 9)
    hold_high = _v023(("holdout12", "gold_answer"))["summary"]
    assert (hold_high["slipped"], hold_high["routed"]) == (0, 9)


def test_the_v023_results_say_they_are_v023_and_used_no_llm():
    for key, path in V023_RESULTS.items():
        out = json.loads((ROOT / path).read_text(encoding="utf-8"))
        assert out["design"] == "前段 v0.23（第3要素「行の構成」）", key
        assert out["mode"] in ("recount", "rule_only", "gold_answer"), key
        assert sum(i["trace"]["llm_calls"] for i in out["items"]) == 0, key
