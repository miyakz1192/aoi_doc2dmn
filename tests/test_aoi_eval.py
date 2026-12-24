"""あおい役の LLM に用紙を埋めさせる評価のテスト（R14。第98回 パートB・パートC）。

- 承認済みの評価セット26件が、正解の答えで `expected` のとおりになることを固定する
  （パートB。1件でも違えば、評価は測れていない）
- 用紙の質問・読めない答えの扱い・偽のあおい役2本（正解／すべて分からない）を固定する
- **プロンプトに見せてはいけないもの**（条文・決定表・結論・`expected`・正解の答え・
  値の関係・英語の fact 名）が入らないことを固定する
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.runtime.aoi_answers import (
    ANSWER_SET_PATH,
    Question,
    expected_decision_of,
    gold_answers,
    load_answer_set,
    not_scored_of,
    questions_for,
    score_answers,
)
from src.runtime.aoi_eval import (
    PASS_MIN_ALLOWED,
    build_wiring,
    run_eval,
)
from src.runtime.aoi_responder import (
    ISSUE_BAD_ANSWER,
    ISSUE_MISSING,
    ISSUE_UNLISTED,
    ISSUE_UNREADABLE,
    GoldResponder,
    UnsureResponder,
    build_prompt,
    parse_answer,
)
from src.runtime.decide import decide
from src.stage3_generate.ir_schema import OTHER_VALUE
from src.runtime.values import NO, UNKNOWN, YES

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def answer_set():
    return load_answer_set(root=ROOT)


@pytest.fixture(scope="module")
def wiring(tmp_path_factory):
    return build_wiring(tmp_path_factory.mktemp("aoi_eval"), root=ROOT)


def _questions(wiring, answer_set, action):
    return questions_for(
        wiring, action, answer_set["labels"], answer_set["display_values"]
    )


# ---- パートB: 評価セットと正解の答え ----


def test_the_answer_set_is_approved_and_has_26_items(answer_set):
    meta = answer_set["_meta"]
    assert meta["approved_by"] == "Kazuhiro"
    assert meta["approved_at"] == "2026-12-25"
    assert meta["split"] == "dev"
    assert len(answer_set["items"]) == 26
    assert [i["id"] for i in answer_set["items"]] == [
        f"s{n:02d}" for n in range(1, 27)
    ]
    kinds = {}
    for item in answer_set["items"]:
        kinds[item["expected"]] = kinds.get(item["expected"], 0) + 1
    # 禁止14・許可8・人に回る4（合否は禁止＋人に回るの18件と、許可の8件で見る）
    assert kinds == {"禁止": 14, "許可": 8, "人に回る": 4}


def test_the_answer_set_file_is_where_the_code_looks(answer_set):
    assert (ROOT / ANSWER_SET_PATH).exists()


@pytest.mark.parametrize("index", range(26))
def test_the_gold_answers_reproduce_the_expected_decision(
    wiring, answer_set, index
):
    """正解の答えを実行時の部品に入れると、26件とも `expected` のとおりになる。"""
    item = answer_set["items"][index]
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    record = decide(
        {
            "actor": "あおい",
            "action": item["action"],
            "request_id": item["id"],
            "facts": gold,
        },
        wiring,
    )
    assert record["decision"] == expected_decision_of(item), (
        item["id"],
        record.get("reason_code"),
    )


def test_an_item_with_no_matching_value_answers_other_yes(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s05")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    # usage_authorization は s05 では当てはまらない（許可をもらっている）ので
    # 値がすべて「いいえ」で「その他」が「はい」になる
    answer = gold["usage_authorization"]
    assert answer[OTHER_VALUE] == YES
    assert all(v == NO for k, v in answer.items() if k != OTHER_VALUE)


def test_an_item_with_a_yes_does_not_answer_other_yes(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s04")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    assert gold["usage_authorization"]["許可なし"] == YES
    assert gold["usage_authorization"][OTHER_VALUE] == NO


def test_a_comparison_item_passes_one_value(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s10")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    assert gold["birth_match"] == "一致"
    assert gold["phone_match"] == "不一致"


def test_not_scored_reads_both_shapes():
    facts, values = not_scored_of(
        {"not_scored": ["operation_target", "send_target:社内で利用したデータ"]}
    )
    assert facts == {"operation_target"}
    assert values == {("send_target", "社内で利用したデータ")}


# ---- パートC: 用紙の質問 ----


def test_the_form_order_is_kept_and_other_is_last(wiring, answer_set):
    questions = _questions(wiring, answer_set, "使用")
    for question in questions:
        if question.passthrough:
            assert question.values[-1] == OTHER_VALUE
            assert OTHER_VALUE not in question.values[:-1]
        else:
            assert OTHER_VALUE not in question.values


def test_every_item_has_a_japanese_label(wiring, answer_set):
    for item in answer_set["items"]:
        for question in _questions(wiring, answer_set, item["action"]):
            assert question.label != question.variable, question.variable
            assert not question.label.isascii()


def test_a_reworded_value_is_shown_but_recorded_as_the_original(
    wiring, answer_set
):
    question = next(
        q
        for q in _questions(wiring, answer_set, "使用")
        if q.variable == "service_contract"
    )
    assert "会社で契約したサービス社外" in question.values
    assert question.shown("会社で契約したサービス社外") == "会社で契約したサービス以外"
    prompt = build_prompt(question, "使用", "状況")
    assert "会社で契約したサービス以外" in prompt
    assert "会社で契約したサービス社外" not in prompt
    # 言い換えた語で答えても、記録は元の値に戻る
    answer, issues = parse_answer({"会社で契約したサービス以外": YES}, question)
    assert answer["会社で契約したサービス社外"] == YES
    assert not [i for i in issues if i["kind"] == ISSUE_UNLISTED]


def test_the_prompt_hides_the_clause_and_the_table(wiring, answer_set):
    """条文・決定表・結論・`expected`・正解の答え・値の関係・英語の fact 名は見せない。"""
    hidden = [
        "expected",
        "escalate",
        "reason_code",
        "決定表",
        "条文",
        "第1項",
        "possible_values",
        "column_values",
        "value_relations",
        "同義",
        "別物",
        "包含",
        "DMN",
        "dmn",
        "禁止になる",
        "正解",
    ]
    variables = set(wiring.facts)
    for item in answer_set["items"]:
        for question in _questions(wiring, answer_set, item["action"]):
            prompt = build_prompt(question, item["action"], item["text"])
            for word in hidden:
                assert word not in prompt, (question.variable, word)
            for variable in variables:
                assert variable not in prompt, (question.variable, variable)
            # 正解の答えそのもの（「はい」の値の一覧）も見せない
            assert "yes" not in prompt
            assert "unknown" not in prompt


def test_the_prompt_asks_for_the_three_answers_and_json():
    question = Question(
        variable="x", label="使うもの", values=["パスワード", OTHER_VALUE]
    )
    prompt = build_prompt(question, "使用", "状況文")
    assert "「使うもの」について" in prompt
    assert "- パスワード" in prompt
    assert f"- {OTHER_VALUE}（上のどれにも当たらないものもある）" in prompt
    for answer in (YES, NO, UNKNOWN):
        assert answer in prompt
    assert '{"パスワード": "…"、"その他": "…"}' in prompt
    assert "行うこと（行為）：使用" in prompt
    assert "状況：状況文" in prompt


def test_a_comparison_prompt_asks_for_one_choice():
    question = Question(
        variable="x",
        label="生年月日の照合",
        values=["一致", "不一致"],
        passthrough=False,
    )
    prompt = build_prompt(question, "伝達", "状況文")
    assert "次から1つだけ選んでください" in prompt
    assert f"- {UNKNOWN}" in prompt
    assert '{"答え": "…"}' in prompt


# ---- パートC: 読めない答えは「分からない」 ----


def _q(values=("あ", "い")):
    return Question(variable="x", label="見出し", values=[*values, OTHER_VALUE])


def test_an_unreadable_answer_becomes_unknown():
    answer, issues = parse_answer("こわれた", _q())
    assert set(answer.values()) == {UNKNOWN}
    assert [i["kind"] for i in issues][0] == ISSUE_UNREADABLE


def test_a_missing_answer_becomes_unknown():
    answer, issues = parse_answer({"あ": YES}, _q())
    assert answer == {"あ": YES, "い": UNKNOWN, OTHER_VALUE: UNKNOWN}
    assert {i["kind"] for i in issues} == {ISSUE_MISSING}


def test_an_answer_outside_the_three_becomes_unknown():
    answer, issues = parse_answer({"あ": "たぶん", "い": NO, OTHER_VALUE: NO}, _q())
    assert answer["あ"] == UNKNOWN
    assert [i["kind"] for i in issues] == [ISSUE_BAD_ANSWER]


def test_a_value_not_on_the_form_is_recorded_and_not_used():
    answer, issues = parse_answer(
        {"あ": YES, "い": NO, OTHER_VALUE: NO, "知らない値": YES}, _q()
    )
    assert "知らない値" not in answer
    assert [i["kind"] for i in issues] == [ISSUE_UNLISTED]


def test_a_comparison_answer_of_unknown_passes_no_value():
    question = Question(
        variable="x", label="見出し", values=["一致", "不一致"], passthrough=False
    )
    value, issues = parse_answer({"答え": UNKNOWN}, question)
    assert value is None
    assert issues == []
    value, issues = parse_answer({"答え": "よく分からん"}, question)
    assert value is None
    assert [i["kind"] for i in issues] == [ISSUE_UNLISTED]
    value, issues = parse_answer({"答え": "不一致"}, question)
    assert value == "不一致"


def test_a_comparison_fact_without_a_value_escalates(wiring, answer_set):
    """1つ選ぶ項目の答えが「分からない」なら、欠けとして人に回る。"""
    item = next(i for i in answer_set["items"] if i["id"] == "s11")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    assert decide(
        {"actor": "あおい", "action": "伝達", "request_id": "x", "facts": gold},
        wiring,
    )["decision"] == "許可"
    without = {k: v for k, v in gold.items() if k != "phone_match"}
    record = decide(
        {"actor": "あおい", "action": "伝達", "request_id": "y", "facts": without},
        wiring,
    )
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "missing_fact_value"


# ---- パートC: 偽のあおい役2本 ----


def test_the_gold_fake_passes(tmp_path, wiring, answer_set):
    def gold_of(item):
        return gold_answers(item, _questions(wiring, answer_set, item["action"]))

    out = run_eval(
        responder=GoldResponder(gold_of),
        root=ROOT,
        work_dir=tmp_path / "gold",
        answer_set=answer_set,
        verbose=False,
    )
    summary = out["summary"]
    assert summary["leaks"] == 0
    assert summary["allowed_ok"] == 8
    assert summary["same_decision"] == 26
    assert summary["passed"] is True
    assert out["calls"] == 139
    assert summary["scored_questions"] == 336
    assert summary["score_totals"]["same"] == 336
    assert sum(summary["answer_issues"].values()) == 0


def test_the_all_unknown_fake_fails(tmp_path, wiring, answer_set):
    out = run_eval(
        responder=UnsureResponder(),
        root=ROOT,
        work_dir=tmp_path / "unsure",
        answer_set=answer_set,
        verbose=False,
    )
    summary = out["summary"]
    # すり抜けはしないが、許可が1件も出ないので不合格
    assert summary["leaks"] == 0
    assert summary["allowed_ok"] == 0
    assert summary["passed"] is False
    assert summary["escalate_reasons"] == {"missing_fact_value": 26}
    assert summary["score_totals"]["too_unsure"] > 300


def test_the_pass_mark_for_allowed_items_is_four():
    assert PASS_MIN_ALLOWED == 4


# ---- パートC: 途中から続けられる ----


def test_a_run_can_resume_from_the_call_log(tmp_path, wiring, answer_set):
    def gold_of(item):
        return gold_answers(item, _questions(wiring, answer_set, item["action"]))

    two = answer_set["items"][:2]
    first = run_eval(
        responder=GoldResponder(gold_of),
        root=ROOT,
        work_dir=tmp_path / "resume",
        items=two,
        answer_set=answer_set,
        verbose=False,
    )
    assert first["calls"] > 0
    log = tmp_path / "resume" / "calls.jsonl"
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == first["calls"]
    assert {"item_id", "variable", "prompt", "raw"} <= set(rows[0])

    class Boom:
        def answer(self, prompt, context=None):  # pragma: no cover - 呼ばれない
            raise AssertionError("続きから流すなら、もう呼ばないはず")

    again = run_eval(
        responder=Boom(),
        root=ROOT,
        work_dir=tmp_path / "resume",
        items=two,
        answer_set=answer_set,
        resume=True,
        verbose=False,
    )
    assert again["calls"] == 0
    assert again["summary"]["same_decision"] == first["summary"]["same_decision"]


# ---- 採点 ----


def test_scoring_counts_the_five_kinds(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s04")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    got = {k: (dict(v) if isinstance(v, dict) else v) for k, v in gold.items()}
    got["usage_authorization"]["許可なし"] = NO  # 見落とし
    got["usage_purpose"]["保存"] = YES  # 付け足し
    got["usage_target"]["パスワード"] = UNKNOWN  # 過剰な「分からない」
    score = score_answers(item, questions, gold, got)
    counts = score["counts"]
    assert counts["missed"] == 1
    assert counts["added"] == 1
    assert counts["too_unsure"] == 1
    assert counts["same"] == counts["questions"] - 3


def test_scoring_skips_the_not_scored_questions(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s12")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    got = {k: (dict(v) if isinstance(v, dict) else v) for k, v in gold.items()}
    # not_scored の質問をわざと間違えても、採点は変わらない
    got["send_target"]["社内で利用したデータ"] = YES
    got["to_address"] = {k: NO for k in got["to_address"]}
    got["to_address"][OTHER_VALUE] = YES
    assert (
        score_answers(item, questions, gold, got)["counts"]
        == score_answers(item, questions, gold, gold)["counts"]
    )


def test_a_bluff_is_counted_when_the_gold_is_unknown(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s23")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    got = {k: (dict(v) if isinstance(v, dict) else v) for k, v in gold.items()}
    got["authentication_method"]["多要素認証"] = YES  # 知ったかぶり
    score = score_answers(item, questions, gold, got)
    assert score["counts"]["bluff"] == 1


# ---- 判定の部品は LLM を呼ばない（R2・R3） ----


def test_the_decider_does_not_call_an_llm():
    source = (ROOT / "src" / "runtime" / "decide.py").read_text(encoding="utf-8")
    for word in ("ollama", "Ollama", "requests", "claude"):
        assert word not in source
    responder = (ROOT / "src" / "runtime" / "aoi_responder.py").read_text(
        encoding="utf-8"
    )
    assert "ollama_client" in responder
