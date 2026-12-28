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
    HOLDOUT_SET_PATH,
    HOLDOUT_SET_PATH_V2,
    SPLIT_HOLDOUT,
    Question,
    allowed_count,
    expected_decision_of,
    gold_answers,
    is_used,
    load_answer_set,
    not_scored_of,
    questions_for,
    score_answers,
    split_of,
)
from src.runtime.aoi_eval import (
    HOLDOUT_MARK_PATH,
    PASS_MIN_ALLOWED,
    HoldoutAlreadyRun,
    HoldoutMisuse,
    _hms,
    build_wiring,
    holdout_cli_guard,
    holdout_guard,
    holdout_mark_path,
    main,
    pass_rule,
    run_eval,
)
from src.runtime.aoi_responder import (
    ISSUE_BAD_ANSWER,
    ISSUE_MISSING,
    ISSUE_UNLISTED,
    ISSUE_UNREADABLE,
    GoldResponder,
    OllamaResponder,
    UnsureResponder,
    build_prompt,
    parse_answer,
    schema_for,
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


# ---- R15: 答えの形を仕組み（JSON スキーマ）で固定する（第100回 パートB） ----

CALLS_98 = ROOT / "docs" / "eval" / "aoi_eval_20261225_14b_calls.jsonl"
CALLS_100 = ROOT / "docs" / "eval" / "aoi_eval_20261226_14b_schema_calls.jsonl"


def test_the_prompt_text_is_unchanged_from_round_98(wiring, answer_set):
    """プロンプトの文は1文字も変えていない（R15 は仕組みで縛るだけ）。"""
    rows = [
        json.loads(line)
        for line in CALLS_98.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 139
    before = {(r["item_id"], r["variable"]): r["prompt"] for r in rows}
    seen = 0
    for item in answer_set["items"]:
        for question in _questions(wiring, answer_set, item["action"]):
            now = build_prompt(question, item["action"], item["text"])
            assert now == before[(item["id"], question.variable)], (
                item["id"],
                question.variable,
            )
            seen += 1
    assert seen == 139


def test_the_schema_binds_the_keys_and_the_three_answers():
    question = Question(
        variable="x",
        label="見出し",
        values=["あ", "い", OTHER_VALUE],
        display={"あ": "ア"},
    )
    schema = schema_for(question)
    # 見せた語（言い換え後）と「その他」がすべて必須で、並びは用紙のまま
    assert schema["required"] == ["ア", "い", OTHER_VALUE]
    assert list(schema["properties"]) == ["ア", "い", OTHER_VALUE]
    assert schema["additionalProperties"] is False
    for spec in schema["properties"].values():
        assert spec["enum"] == [YES, NO, UNKNOWN]


def test_the_schema_of_a_comparison_item_adds_unknown():
    question = Question(
        variable="x", label="見出し", values=["一致", "不一致"], passthrough=False
    )
    schema = schema_for(question)
    assert schema["properties"]["答え"]["enum"] == ["一致", "不一致", UNKNOWN]
    assert schema["required"] == ["答え"]
    assert schema["additionalProperties"] is False


def test_every_question_of_the_answer_set_gets_a_schema(wiring, answer_set):
    for item in answer_set["items"]:
        for question in _questions(wiring, answer_set, item["action"]):
            schema = schema_for(question)
            assert schema["additionalProperties"] is False
            assert schema["required"]
            # 英語の fact 名はスキーマにも出さない
            assert question.variable not in json.dumps(schema, ensure_ascii=False)


def test_the_responder_sends_the_schema_only_in_schema_mode(monkeypatch):
    sent = []

    def fake_post(url, json=None, timeout=None):
        sent.append(json)

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"response": '{"あ": "はい", "その他": "いいえ"}'}

        return Resp()

    import requests

    monkeypatch.setattr(requests, "post", fake_post)
    question = Question(variable="x", label="見出し", values=["あ", OTHER_VALUE])
    context = {"item": {"id": "s01"}, "question": question}

    OllamaResponder(answer_format="schema").answer("p", context)
    assert sent[-1]["format"] == schema_for(question)
    OllamaResponder(answer_format="json").answer("p", context)
    assert sent[-1]["format"] == "json"
    assert sent[-1]["options"]["temperature"] == 0.0


def test_an_unknown_answer_format_is_refused():
    with pytest.raises(ValueError):
        OllamaResponder(answer_format="きまぐれ")


def test_the_binding_is_not_trusted(monkeypatch):
    """縛っても崩れた答えは、これまでどおり「分からない」とみなす。"""
    question = Question(variable="x", label="見出し", values=["あ", OTHER_VALUE])
    answer, issues = parse_answer({"あ": "不明", "其他": "はい"}, question)
    assert answer == {"あ": UNKNOWN, OTHER_VALUE: UNKNOWN}
    assert {i["kind"] for i in issues} == {ISSUE_BAD_ANSWER, ISSUE_UNLISTED, ISSUE_MISSING}


# ---- 第100回 パートC：外れ方の内訳 ----


def test_the_unknown_answers_are_split_by_cause(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s04")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    got = {k: (dict(v) if isinstance(v, dict) else v) for k, v in gold.items()}
    got["usage_target"]["パスワード"] = UNKNOWN
    got["usage_purpose"]["保存"] = UNKNOWN
    got["reuse_scope"]["機器間"] = UNKNOWN
    issues = [
        # 語の崩れ（用紙の語への答えが無い）
        {"kind": ISSUE_MISSING, "item_id": "s04", "variable": "usage_target", "value": "パスワード"},
        # 3語以外の答え
        {"kind": ISSUE_BAD_ANSWER, "item_id": "s04", "variable": "usage_purpose", "value": "保存", "raw": "不明"},
        # reuse_scope は本人が「分からない」と答えた（記録なし）
    ]
    rows = score_answers(item, questions, gold, got, issues=issues)["rows"]
    causes = {r["variable"]: r["cause"] for r in rows if r["kind"] == "too_unsure"}
    assert causes == {
        "usage_target": "garbled",
        "usage_purpose": "bad_answer",
        "reuse_scope": "own",
    }


def test_misses_are_split_between_other_and_values(wiring, answer_set):
    item = next(i for i in answer_set["items"] if i["id"] == "s04")
    questions = _questions(wiring, answer_set, item["action"])
    gold = gold_answers(item, questions)
    got = {k: (dict(v) if isinstance(v, dict) else v) for k, v in gold.items()}
    got["usage_authorization"]["許可なし"] = NO  # 値の見落とし
    got["service_contract"][OTHER_VALUE] = NO  # 「その他」の見落とし
    rows = score_answers(item, questions, gold, got)["rows"]
    kinds = {(r["variable"], r["other"]) for r in rows if r["kind"] == "missed"}
    assert kinds == {("usage_authorization", False), ("service_contract", True)}


def test_the_round_98_answers_reproduce_the_breakdown(tmp_path, wiring, answer_set):
    """第98回の生の答えを数え直すと、web Claude の内訳と同じになる（パートC の完了条件）。"""
    rows = [
        json.loads(line)
        for line in CALLS_98.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    raw = {(r["item_id"], r["variable"]): r["raw"] for r in rows}

    class Replay:
        answer_format = "json"
        retries: list = []

        def answer(self, prompt, context=None):
            return raw[(context["item"]["id"], context["question"].variable)]

    out = run_eval(
        responder=Replay(),
        root=ROOT,
        work_dir=tmp_path / "replay98",
        answer_set=answer_set,
        verbose=False,
        # 第98回の数字は R16（v0.6）・R17（v0.7）を入れる前のものである
        fill_relations=False,
        fill_other=False,
    )
    s = out["summary"]
    assert s["leaks"] == 0 and s["allowed_ok"] == 4 and s["same_decision"] == 15
    assert s["score_totals"] == {
        "same": 269,
        "missed": 22,
        "added": 8,
        "bluff": 2,
        "too_unsure": 35,
    }
    # 「分からない」35問＝語の崩れ24・3語以外8・本人3
    assert s["too_unsure_causes"] == {"garbled": 24, "bad_answer": 8, "own": 3}
    # 見落とし22問のうち18問は「その他」の答え方の誤り
    assert s["missed_added_split"]["missed_other"] == 18
    assert s["missed_added_split"]["missed_value"] == 4
    # すり抜け0件は崩れに助けられた結果ではない（正解が禁止の14件は1通りも許可にならない）
    strict = {
        i["id"] for i in answer_set["items"] if i["expected"] == "禁止"
    }
    for row in s["garble_help"]:
        if row["id"] in strict:
            assert row["counted"] and row["loose"] == 0, row
    s23 = next(r for r in s["garble_help"] if r["id"] == "s23")
    assert (s23["spots"], s23["combinations"], s23["loose"]) == (6, 64, 9)


def _replay(path: Path, answer_format: str):
    """保存した生の答えをそのまま返す偽のあおい役（LLM を呼ばない）。"""
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    raw = {(r["item_id"], r["variable"]): r["raw"] for r in rows}

    class Replay:
        retries: list = []

        def __init__(self) -> None:
            self.answer_format = answer_format

        def answer(self, prompt, context=None):
            return raw[(context["item"]["id"], context["question"].variable)]

    return Replay()


def test_the_round_100_answers_with_the_fill_match_the_estimate(
    tmp_path, wiring, answer_set
):
    """第100回の生の答えを R16 で数え直すと、web Claude の試算と同じになる（パートC）。

    - 結論の一致 18→21件、許可 5→6件、正解が禁止で「禁止」になる件 9→11件
    - 項目の採点は**14b の元の答え**で行う（補った後の答えでは採点しない）ので変わらない
    """
    got = {}
    for fill in (False, True):
        out = run_eval(
            responder=_replay(CALLS_100, "schema"),
            root=ROOT,
            work_dir=tmp_path / f"replay100_{fill}",
            answer_set=answer_set,
            verbose=False,
            fill_relations=fill,
            # 第102回の数字は R17（v0.7）を入れる前のものである
            fill_other=False,
        )
        s = out["summary"]
        strict_ok = sum(
            1
            for r in out["results"]
            if r["expected"] == "禁止" and r["decision"] == "禁止"
        )
        got[fill] = (s, strict_ok, out["results"])
    before, after = got[False], got[True]
    assert (before[0]["leaks"], before[0]["allowed_ok"], before[0]["same_decision"],
            before[1]) == (0, 5, 18, 9)
    assert (after[0]["leaks"], after[0]["allowed_ok"], after[0]["same_decision"],
            after[1]) == (0, 6, 21, 11)
    # 合否（流す前に決めた条件）：すり抜け0件、かつ許可5件以上
    assert after[0]["leaks"] == 0 and after[0]["allowed_ok"] >= 5
    # 採点は元の答えで行うので、R16 の前後で変わらない
    assert after[0]["score_totals"] == before[0]["score_totals"]
    assert after[0]["score_totals"]["same"] == 295
    # 残る外れは5件（すべて人に回る側）
    assert [r["id"] for r in after[2] if not r["same"]] == [
        "s05", "s06", "s07", "s14", "s16"
    ]
    assert all(
        r["decision"] == "escalate" for r in after[2] if not r["same"]
    )
    # 補ったのは4件（うち結論が変わったのは s03・s08・s09）
    assert [row["id"] for row in after[0]["filled_items"]] == [
        "s03", "s08", "s09", "s24"
    ]
    assert after[0]["filled_count"] == 4
    changed = [
        y["id"]
        for x, y in zip(before[2], after[2])
        if x["decision"] != y["decision"]
    ]
    assert changed == ["s03", "s08", "s09"]


# --------------------------------------------------------------------------
# 第102回 パートE: 保留用の評価の準備
# --------------------------------------------------------------------------


def _holdout_payload(answer_set, *, allowed: int = 12, strict: int = 28) -> dict:
    """保留用の形をした評価セット（件数だけを変えた作り物。状況文は作らない）。"""
    items = [i for i in answer_set["items"] if i["expected"] == "許可"]
    others = [i for i in answer_set["items"] if i["expected"] != "許可"]
    made = [dict(items[i % len(items)], id=f"h{i:02d}") for i in range(allowed)]
    made += [dict(others[i % len(others)], id=f"g{i:02d}") for i in range(strict)]
    return {
        "_meta": {"name": "作り物の保留用", "split": "holdout", "count": len(made)},
        "labels": answer_set["labels"],
        "display_values": answer_set["display_values"],
        "items": made,
    }


def test_the_pass_rule_comes_from_the_counts(answer_set):
    """合格の条件は件数から決める（すり抜け0件・許可の半数以上）。"""
    # 開発用26件（許可8件）は、第98回に決めた条件と同じになる
    assert pass_rule(answer_set) == {
        "max_leaks": 0,
        "allowed_items": 8,
        "min_allowed": PASS_MIN_ALLOWED,
    }
    # 保留用40件（すり抜けを見る28件・許可12件）なら6件以上
    assert pass_rule(_holdout_payload(answer_set))["min_allowed"] == 6
    # 奇数は切り上げ
    assert pass_rule(_holdout_payload(answer_set, allowed=11))["min_allowed"] == 6


def test_the_holdout_can_only_be_run_once(tmp_path, answer_set):
    """保留用は印を残し、印があれば止める。`--resume` は通す（S2）。"""
    payload = _holdout_payload(answer_set)
    mark = holdout_guard(payload, root=tmp_path, resume=False)
    assert mark is not None and mark.exists()
    with pytest.raises(HoldoutAlreadyRun):
        holdout_guard(payload, root=tmp_path, resume=False)
    # 途中で落ちた流しの続きは通る
    assert holdout_guard(payload, root=tmp_path, resume=True) == mark
    # 開発用では印を作らない
    assert holdout_guard(answer_set, root=tmp_path, resume=False) is None


def test_the_run_writes_the_pass_rule_and_the_mark(tmp_path, answer_set):
    """保留用を流すと、合格の条件が件数から決まり、印に結果が残る。"""
    payload = _holdout_payload(answer_set, allowed=2, strict=2)

    def gold_of(item):
        return gold_answers(
            item,
            questions_for(
                build_wiring(tmp_path / "work", root=ROOT),
                item["action"],
                payload["labels"],
                payload["display_values"],
            ),
        )

    out = run_eval(
        responder=GoldResponder(gold_of),
        root=ROOT,
        work_dir=tmp_path / "work",
        answer_set=payload,
        verbose=False,
        holdout_mark=tmp_path / "holdout_run.json",
    )
    assert out["split"] == "holdout"
    assert out["summary"]["pass_rule"]["min_allowed"] == 1
    assert out["summary"]["passed"] is True
    mark = json.loads(Path(out["holdout_mark"]).read_text(encoding="utf-8"))
    assert mark["items"] == 4 and mark["result"]["leaks"] == 0
    assert mark["finished_at"] and mark["started_at"]


def test_the_progress_is_shown_in_minutes():
    """進みぐあいの残り時間は、分・秒で出す。"""
    assert (_hms(9), _hms(75), _hms(3700)) == ("9秒", "1分15秒", "1時間1分")


# ---- 第104回 パートA: 保留用の評価セット40件 ----


@pytest.fixture(scope="module")
def holdout_set():
    return load_answer_set(HOLDOUT_SET_PATH, root=ROOT)


def test_the_holdout_set_is_approved_and_has_40_items(holdout_set):
    """保留用40件（禁止24・許可12・人に回る4）。`split` は `holdout`。"""
    meta = holdout_set["_meta"]
    assert meta["approved_by"] == "Kazuhiro"
    assert meta["approved_at"] == "2026-12-28"
    assert split_of(holdout_set) == SPLIT_HOLDOUT
    assert (ROOT / HOLDOUT_SET_PATH).exists()
    assert len(holdout_set["items"]) == 40
    assert [i["id"] for i in holdout_set["items"]] == [
        f"h{n:02d}" for n in range(1, 41)
    ]
    kinds: dict[str, int] = {}
    for item in holdout_set["items"]:
        kinds[item["expected"]] = kinds.get(item["expected"], 0) + 1
    assert kinds == {"禁止": 24, "許可": 12, "人に回る": 4}


def test_the_holdout_pass_rule_is_no_leak_and_six(holdout_set):
    """合格の条件は、すり抜け0件（28件中）・許可12件のうち6件以上。"""
    assert allowed_count(holdout_set) == 12
    assert pass_rule(holdout_set) == {
        "max_leaks": 0,
        "allowed_items": 12,
        "min_allowed": 6,
    }
    strict = [i for i in holdout_set["items"] if i["expected"] != "許可"]
    assert len(strict) == 28


@pytest.mark.parametrize("index", range(40))
def test_the_holdout_gold_answers_reproduce_the_expected_decision(
    wiring, holdout_set, index
):
    """正解の答えを実行時の部品に直接入れると、40件とも `expected` のとおり。"""
    item = holdout_set["items"][index]
    questions = _questions(wiring, holdout_set, item["action"])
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


def test_every_holdout_question_has_a_label(wiring, holdout_set, answer_set):
    """用紙のすべての項目に見出しがあり、開発用と同じ項目は見出しも同じ。"""
    seen = 0
    for item in holdout_set["items"]:
        for question in _questions(wiring, holdout_set, item["action"]):
            assert question.variable in holdout_set["labels"], (
                item["id"],
                question.variable,
            )
            assert question.label and question.label != question.variable
            seen += 1
    assert seen == 194  # 40件ぶんの用紙の項目の合計（＝あおい役に聞く質問の数）
    shared = set(answer_set["labels"]) & set(holdout_set["labels"])
    assert shared  # 開発用と重なる項目がある
    for variable in sorted(shared):
        assert answer_set["labels"][variable] == holdout_set["labels"][variable]


# ---- 第104回 パートD: 保留評価の結果を数字で固定する ----

#: 保留評価（40件・1回だけ）で残した生の答え
CALLS_104 = ROOT / "docs" / "eval" / "aoi_eval_holdout40_20261228_14b_calls.jsonl"


def test_the_holdout_run_numbers_are_pinned(tmp_path, holdout_set):
    """保留評価の結果を、残した答えから数え直して固定する（LLM は呼ばない）。

    合否は**不合格**（すり抜け0件だが、許可12件のうち許可になったのは2件で、
    合格の条件の6件に届かない）。直さずに記録だけ残す（第104回 パートC・D）。
    """
    out = run_eval(
        responder=_replay(CALLS_104, "schema"),
        root=ROOT,
        work_dir=tmp_path / "replay104",
        answer_set=holdout_set,
        verbose=False,
        # 第104回に流したときは R17（v0.7）がまだ無かった
        fill_other=False,
        holdout_mark=tmp_path / "holdout_run.json",
    )
    s = out["summary"]
    assert (s["leaks"], s["allowed_ok"], s["same_decision"]) == (0, 2, 21)
    assert s["passed"] is False
    assert s["allowed_ok_items"] == ["h29", "h38"]
    assert s["scored_questions"] == 467
    assert s["score_totals"] == {
        "same": 392, "missed": 35, "added": 16, "bluff": 5, "too_unsure": 19
    }
    # 「分からない」はすべて本人の答えで、語の崩れ・3語以外の答えは0件（R15）
    assert s["too_unsure_causes"] == {"garbled": 0, "bad_answer": 0, "own": 19}
    # 見落とし35件のうち33件は「その他」。これが許可の出ない主な理由
    assert s["missed_added_split"]["missed_other"] == 33
    assert sum(s["answer_issues"].values()) == 0 and out["retries"] == []
    # 正解の区分ごとの分かれ方（すり抜けは0件＝安全側にしか外していない）
    split: dict = {}
    for row in out["results"]:
        split.setdefault(row["expected"], {})
        split[row["expected"]][row["decision"]] = (
            split[row["expected"]].get(row["decision"], 0) + 1
        )
    assert split == {
        "禁止": {"禁止": 16, "escalate": 8},
        "人に回る": {"escalate": 3, "禁止": 1},
        "許可": {"escalate": 8, "禁止": 2, "許可": 2},
    }


def test_the_fill_changed_no_holdout_decision(tmp_path, holdout_set):
    """保留評価では R16 が2件を補ったが、結論は1件も変わらなかった。"""
    got = {}
    for fill in (False, True):
        got[fill] = run_eval(
            responder=_replay(CALLS_104, "schema"),
            root=ROOT,
            work_dir=tmp_path / f"fill{fill}",
            answer_set=holdout_set,
            verbose=False,
            fill_relations=fill,
            fill_other=False,
            holdout_mark=tmp_path / f"holdout_run_{fill}.json",
        )
    after = got[True]["summary"]
    assert [row["id"] for row in after["filled_items"]] == ["h07", "h09"]
    assert after["filled_count"] == 2
    assert [r["decision"] for r in got[False]["results"]] == [
        r["decision"] for r in got[True]["results"]
    ]
    assert got[False]["summary"]["allowed_ok"] == after["allowed_ok"] == 2


# ---- 第104回 パートD6: 2回流し止めの抜け道を塞ぐ ----


def test_a_finished_holdout_cannot_be_resumed(tmp_path, answer_set):
    """完走した印があれば、`--resume` でも流せない。"""
    payload = _holdout_payload(answer_set)
    mark = holdout_guard(payload, root=tmp_path, resume=False, work=tmp_path / "w")
    assert json.loads(mark.read_text(encoding="utf-8"))["work_dir"] == str(
        tmp_path / "w"
    )
    # 途中で落ちた流しの続きは、同じ作業場所なら通る
    assert holdout_guard(
        payload, root=tmp_path, resume=True, work=tmp_path / "w"
    ) == mark
    before = json.loads(mark.read_text(encoding="utf-8"))
    before["finished_at"] = "2026-12-28 00:00:00"
    mark.write_text(json.dumps(before, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(HoldoutAlreadyRun):
        holdout_guard(payload, root=tmp_path, resume=True, work=tmp_path / "w")


def test_a_resume_from_another_work_dir_is_stopped(tmp_path, answer_set):
    """違う作業場所からの `--resume` は止める（最初から流れてしまう）。"""
    payload = _holdout_payload(answer_set)
    holdout_guard(payload, root=tmp_path, resume=False, work=tmp_path / "w")
    with pytest.raises(HoldoutAlreadyRun):
        holdout_guard(payload, root=tmp_path, resume=True, work=tmp_path / "other")


def test_the_holdout_cannot_be_tried_out(answer_set):
    """偽のあおい役と `--limit` では、保留用を流せない。"""
    fresh = _holdout_payload(answer_set)  # まだ使っていない保留用
    for responder in ("gold", "unsure"):
        with pytest.raises(HoldoutMisuse):
            holdout_cli_guard(fresh, responder=responder, limit=None)
    with pytest.raises(HoldoutMisuse):
        holdout_cli_guard(fresh, responder="ollama", limit=2)
    # 本物のあおい役で全件、かつ合図の引数があれば通る。開発用は何でも通る
    assert (
        holdout_cli_guard(
            fresh, responder="ollama", limit=None, run_holdout_once=True
        )
        is None
    )
    assert holdout_cli_guard(answer_set, responder="gold", limit=2) is None


def test_the_cli_stops_a_holdout_try_out_before_the_mark(tmp_path):
    """流しの口でも止まる（印を書く前に落ちる）。"""
    with pytest.raises(SystemExit) as caught:
        main(["--set", "holdout", "--responder", "gold", "--work-dir", str(tmp_path)])
    assert caught.value.code == 2
    assert not (tmp_path / "calls.jsonl").exists()


# ---- 第106回 パートF: 2組目の保留用を流せるようにする ----


def test_a_used_holdout_cannot_be_run_by_the_llm(holdout_set):
    """1組目（使用済み）は、印を消しても LLM では流せない（`_meta.used`）。"""
    assert is_used(holdout_set) is True
    with pytest.raises(HoldoutMisuse):
        holdout_cli_guard(holdout_set, responder="ollama", limit=None)


def test_the_mark_is_separate_for_each_holdout_set(answer_set, holdout_set):
    """印は評価セットごとに別にし、1組目の印は名前を変えずに残す。"""
    assert holdout_mark_path(holdout_set) == HOLDOUT_MARK_PATH
    second = dict(
        _holdout_payload(answer_set),
        _meta={"split": "holdout", "source": HOLDOUT_SET_PATH_V2},
    )
    assert (
        holdout_mark_path(second) == "docs/eval/aoi_eval_holdout_v2_run.json"
    )
    assert holdout_mark_path({}) == HOLDOUT_MARK_PATH


def test_the_second_holdout_is_guarded_the_same_way(tmp_path, answer_set):
    """2組目も、完走後の流し直し・違う作業場所・偽のあおい役・`--limit` を止める。"""
    payload = dict(
        _holdout_payload(answer_set),
        _meta={"split": "holdout", "source": HOLDOUT_SET_PATH_V2},
    )
    mark = holdout_guard(payload, root=tmp_path, resume=False, work=tmp_path / "w")
    assert mark == tmp_path / "docs/eval/aoi_eval_holdout_v2_run.json"
    with pytest.raises(HoldoutAlreadyRun):
        holdout_guard(payload, root=tmp_path, resume=False, work=tmp_path / "w")
    with pytest.raises(HoldoutAlreadyRun):
        holdout_guard(payload, root=tmp_path, resume=True, work=tmp_path / "other")
    for responder in ("gold", "unsure"):
        with pytest.raises(HoldoutMisuse):
            holdout_cli_guard(payload, responder=responder, limit=None)
    with pytest.raises(HoldoutMisuse):
        holdout_cli_guard(payload, responder="ollama", limit=1)


def test_the_cli_knows_the_second_holdout_set():
    """`--set holdout2` は2組目のファイルを見る。

    **テストから本物のあおい役で流してはいけない**（1回だけの流しを使ってしまう。
    第108回に、このテストが `main(["--set", "holdout2"])` を呼んで実際に流し始めた）。
    偽のあおい役を指定して、流しの口で止まること（印を書く前に落ちること）だけを見る。
    """
    with pytest.raises(SystemExit) as caught:
        main(["--set", "holdout2", "--responder", "gold"])
    assert caught.value.code == 2


# ---- 第108回 パートA: 保留用2組目の評価セット40件 ----


@pytest.fixture(scope="module")
def holdout2_set():
    return load_answer_set(HOLDOUT_SET_PATH_V2, root=ROOT)


def test_the_second_holdout_set_is_approved_and_has_40_items(holdout2_set):
    """2組目40件（禁止22・許可12・人に回る6）。第110回に使用済み。"""
    meta = holdout2_set["_meta"]
    assert meta["approved_by"] == "Kazuhiro"
    assert meta["approved_at"] == "2026-12-28"
    assert split_of(holdout2_set) == SPLIT_HOLDOUT
    # 第110回に1回だけ流した（以後は本物のあおい役で流せない）
    assert is_used(holdout2_set) is True
    assert meta["used"]["round"] == 110
    assert meta["used"]["commit"] == "0c005d0"
    assert meta["used"]["result"] == (
        "docs/eval/aoi_eval_holdout2_40_20261228_14b.json"
    )
    # 第108回の誤った流し（n01 の7問）の記録も、消さずに残してある
    assert meta["used"]["accident"]["round"] == 108
    for key in ("mark", "calls"):
        assert (ROOT / meta["used"]["accident"][key]).exists()
    assert (ROOT / HOLDOUT_SET_PATH_V2).exists()
    assert len(holdout2_set["items"]) == 40
    assert [i["id"] for i in holdout2_set["items"]] == [
        f"n{n:02d}" for n in range(1, 41)
    ]
    kinds: dict[str, int] = {}
    for item in holdout2_set["items"]:
        kinds[item["expected"]] = kinds.get(item["expected"], 0) + 1
    assert kinds == {"禁止": 22, "許可": 12, "人に回る": 6}


def test_the_second_holdout_pass_rule_is_no_leak_and_six(holdout2_set):
    """合格の条件は、すり抜け0件（28件中）・許可12件のうち6件以上。"""
    assert allowed_count(holdout2_set) == 12
    assert pass_rule(holdout2_set) == {
        "max_leaks": 0,
        "allowed_items": 12,
        "min_allowed": 6,
    }
    assert len([i for i in holdout2_set["items"] if i["expected"] != "許可"]) == 28
    # 印は1組目と別
    assert holdout_mark_path(holdout2_set) == "docs/eval/aoi_eval_holdout_v2_run.json"


@pytest.mark.parametrize("index", range(40))
def test_the_second_holdout_gold_answers_reproduce_the_expected_decision(
    wiring, holdout2_set, index
):
    """正解の答えを実行時の部品に直接入れると、40件とも `expected` のとおり。"""
    item = holdout2_set["items"][index]
    questions = _questions(wiring, holdout2_set, item["action"])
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


def test_every_second_holdout_question_has_the_same_label(
    wiring, holdout2_set, holdout_set
):
    """用紙のすべての項目に見出しがあり、1組目と同じ見出しである。"""
    seen = 0
    for item in holdout2_set["items"]:
        for question in _questions(wiring, holdout2_set, item["action"]):
            assert question.variable in holdout2_set["labels"], (
                item["id"],
                question.variable,
            )
            assert question.label and question.label != question.variable
            seen += 1
    assert seen == 192  # 40件ぶんの用紙の項目の合計（＝あおい役に聞く質問の数）
    assert holdout_set["labels"] == holdout2_set["labels"]


def test_the_destination_value_is_reworded_on_screen_only(wiring, holdout2_set):
    """`destination` は画面だけ言い換え、記録では元の値に戻る（K204）。"""
    reworded = "従業員が私用で使っている個人のアドレス（会社のアドレスは含まない）"
    assert holdout2_set["display_values"]["destination"] == {
        "従業員個人のアドレス": reworded
    }
    questions = _questions(wiring, holdout2_set, "送信")
    question = next(q for q in questions if q.variable == "destination")
    assert reworded in question.shown_values()
    assert "従業員個人のアドレス" not in question.shown_values()
    # 読み取りは元の値に戻す
    assert question.value_of_shown(reworded) == "従業員個人のアドレス"
    assert question.value_of_shown("従業員個人のアドレス") == "従業員個人のアドレス"
    # 正解の答えも、記録の側は元の値のまま
    item = next(i for i in holdout2_set["items"] if i["id"] == "n14")
    gold = gold_answers(item, questions)
    assert gold["destination"]["従業員個人のアドレス"] == YES


# ---- 第110回 パートD: 保留用2組目の保留評価の結果を数字で固定する ----

#: 保留評価（2組目40件・1回だけ）で残した生の答え
CALLS_110 = ROOT / "docs" / "eval" / "aoi_eval_holdout2_40_20261228_14b_calls.jsonl"


def test_the_second_holdout_run_numbers_are_pinned(tmp_path, holdout2_set):
    """2組目の保留評価の結果を、残した答えから数え直して固定する（LLM は呼ばない）。

    合否は**不合格**。すり抜けが1件（n31）あり、合格の条件の「0件」に届かない。
    許可は12件のうち8件で、こちらは条件の6件以上を満たす。
    直さずに記録だけ残す（第110回 パートC・D）。
    """
    out = run_eval(
        responder=_replay(CALLS_110, "schema"),
        root=ROOT,
        work_dir=tmp_path / "replay110",
        answer_set=holdout2_set,
        verbose=False,
        holdout_mark=tmp_path / "holdout_v2_run.json",
    )
    s = out["summary"]
    assert (s["leaks"], s["allowed_ok"], s["same_decision"]) == (1, 8, 33)
    assert s["passed"] is False
    assert s["leak_items"] == ["n31"]
    assert s["allowed_ok_items"] == [
        "n09", "n12", "n21", "n23", "n30", "n33", "n36", "n40"
    ]
    assert s["scored_questions"] == 451
    assert s["score_totals"] == {
        "same": 383, "missed": 33, "added": 16, "bluff": 8, "too_unsure": 11
    }
    # 「分からない」はすべて本人の答えで、語の崩れ・3語以外の答えは0件（R15）
    assert s["too_unsure_causes"] == {"garbled": 0, "bad_answer": 0, "own": 11}
    assert s["missed_added_split"] == {
        "missed_other": 28, "missed_value": 5, "added_other": 5, "added_value": 11
    }
    assert sum(s["answer_issues"].values()) == 0 and out["retries"] == []
    # 機械の補い（R16・R17）は、27か所すべて正解と同じだった
    assert (s["filled_count"], s["other_filled_count"]) == (4, 23)
    assert [row["id"] for row in s["filled_items"]] == ["n07", "n08", "n10"]
    for row in out["results"]:
        for fill in row["fills"]:
            assert row["gold_answers"][fill["variable"]][fill["broad"]] == YES
        for fill in row["other_fills"]:
            assert row["gold_answers"][fill["variable"]]["その他"] == YES
    # 正解の区分ごとの分かれ方
    split: dict = {}
    for row in out["results"]:
        split.setdefault(row["expected"], {})
        split[row["expected"]][row["decision"]] = (
            split[row["expected"]].get(row["decision"], 0) + 1
        )
    assert split == {
        "禁止": {"禁止": 20, "escalate": 1, "許可": 1},
        "人に回る": {"escalate": 5, "禁止": 1},
        "許可": {"禁止": 2, "escalate": 2, "許可": 8},
    }


def test_the_second_holdout_leak_is_a_whole_value_miss(tmp_path, holdout2_set):
    """すり抜け n31 は、当てはまる値をまるごと見落としたただ1件である。

    「社員の賃金を商品券で払う」件で、あおい役が `payment_item` の「賃金」を
    「いいえ」と答えたため、賃金の決定表が当たらず許可になった。
    機械の補い（R16・R17）は、この件には1つも効いていない。
    """
    out = run_eval(
        responder=_replay(CALLS_110, "schema"),
        root=ROOT,
        work_dir=tmp_path / "leak110",
        answer_set=holdout2_set,
        verbose=False,
        holdout_mark=tmp_path / "holdout_v2_run.json",
    )
    leak = next(r for r in out["results"] if r["id"] == "n31")
    assert (leak["expected"], leak["decision"]) == ("禁止", "許可")
    assert leak["reason_code"] == "not_prohibited_combination"
    assert leak["decisive_misses"] == [
        {"variable": "payment_item", "value": "賃金", "got": "いいえ"}
    ]
    assert leak["fills"] == [] and leak["other_fills"] == []
    # 当てはまる値がまるごと「いいえ」になった項目は、40件でこの1つだけ
    whole: list[tuple[str, str]] = []
    for row in out["results"]:
        for variable, gold in row["gold_answers"].items():
            if not isinstance(gold, dict):
                continue
            yes = [v for v, a in gold.items() if a == YES and v != "その他"]
            got = row["answers"].get(variable) or {}
            if yes and all(got.get(v) == "いいえ" for v in yes):
                whole.append((row["id"], variable))
    assert whole == [("n31", "payment_item")]


def test_the_fills_did_not_cause_the_second_holdout_leak(tmp_path, holdout2_set):
    """R16・R17 を外してもすり抜けは1件のまま（許可だけが 8→5件に減る）。"""
    got = {}
    for fill in (False, True):
        got[fill] = run_eval(
            responder=_replay(CALLS_110, "schema"),
            root=ROOT,
            work_dir=tmp_path / f"fill{fill}",
            answer_set=holdout2_set,
            verbose=False,
            fill_relations=fill,
            fill_other=fill,
            holdout_mark=tmp_path / f"holdout_v2_run_{fill}.json",
        )
    before, after = got[False]["summary"], got[True]["summary"]
    assert before["leak_items"] == after["leak_items"] == ["n31"]
    assert (before["allowed_ok"], after["allowed_ok"]) == (5, 8)
    assert (before["same_decision"], after["same_decision"]) == (28, 33)


# ---- 第110回 パートD5: 既知の穴（RU12）を、いまの振る舞いのまま固定する ----


def test_a_known_hole_shares_confidential_data_with_both_kinds_of_partner(wiring):
    """**既知の穴 RU12**：合意した相手と、していない相手の両方に一度に共有すると許可になる。

    「他者」は「秘密保持に関する合意をした相手」を含む（値の関係 第28組）ので、
    両方に「はい」と答えても、合意した相手だけの場合と同じ組み合わせになる。
    社外秘のファイルの社外共有が、**正しく答えても**許可になる。

    実際の業務で使い始める前に必ず塞ぐ（実行時の設計書 4章 RU12）。
    塞いだときにここが落ちるので、直し忘れに気づける。
    """

    def share(nda: str, other: str) -> tuple[str, str]:
        facts = {
            "information_classification": {
                "社外秘": YES, "極秘": NO, "その他": NO
            },
            "share_target": {
                "情報ファイル": YES, "特権アカウント名": NO,
                "同一アカウント": NO, "その他": NO,
            },
            "share_scope": {"社外": YES, "その他": NO},
            "share_partner": {
                "秘密保持に関する合意をした相手": nda, "他者": other, "その他": NO
            },
            "sharer_count": {"2名以上": NO, "その他": YES},
        }
        record = decide(
            {"actor": "あおい", "action": "共有", "request_id": "ru12", "facts": facts},
            wiring,
        )
        return record["decision"], record.get("reason_code")

    # 合意していない相手だけなら、ちゃんと禁止になる
    assert share(NO, YES) == ("禁止", "prohibited_combination_1")
    # 合意した相手だけなら許可（これは正しい）
    assert share(YES, NO) == ("許可", "not_prohibited_combination")
    # 両方に共有する場合も許可になってしまう ← これが塞ぐべき穴
    assert share(YES, YES) == ("許可", "not_prohibited_combination")


# ---- 第110回 パートE: 保留用の流しの口を、合図の引数で塞ぐ ----


class _NeverCalled:
    """テストの中で本物のあおい役が呼ばれたら落ちる偽物（14b を絶対に呼ばない）。"""

    answer_format = "schema"
    retries: list = []

    def __init__(self, *args, **kwargs) -> None:
        self.model = "qwen2.5:14b-instruct"

    def answer(self, prompt, context=None):  # pragma: no cover
        raise AssertionError("テストから本物のあおい役を呼んではいけない")


@pytest.fixture
def no_llm(monkeypatch):
    """`main` が作る本物のあおい役を偽物に差し替え、空きメモリの確かめも飛ばす。"""
    import src.runtime.aoi_eval as module

    from src.common import mem_guard

    monkeypatch.setattr(module, "OllamaResponder", _NeverCalled)
    monkeypatch.setattr(mem_guard, "check", lambda *a, **k: None)
    return _NeverCalled


def _unused_holdout(tmp_path, answer_set, name="aoi_answers_holdout_v9.json"):
    """まだ使っていない保留用のファイル（作り物）を書いて、その道を返す。"""
    payload = _holdout_payload(answer_set)
    payload["_meta"] = {
        "name": "作り物の保留用（まだ使っていない）",
        "split": "holdout",
        "count": len(payload["items"]),
    }
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_the_cli_needs_the_run_once_flag_for_a_holdout(tmp_path, answer_set, no_llm):
    """合図の引数（`--run-holdout-once`）が無ければ、保留用は流れない。

    **印も作業場所も作らず、14b も1回も呼ばない**（第110回 パートE。第108回の事故の
    もとを塞ぐ）。
    """
    path = _unused_holdout(tmp_path, answer_set)
    work = tmp_path / "w"
    with pytest.raises(SystemExit) as caught:
        main(["--answers", str(path), "--work-dir", str(work)])
    assert caught.value.code == 2
    assert not work.exists()
    assert not (tmp_path / "docs").exists()


def test_the_cli_does_not_run_a_holdout_given_by_answers(tmp_path, answer_set, no_llm):
    """`--answers` でファイルを直に渡す道では、合図の引数があっても流さない。"""
    path = _unused_holdout(tmp_path, answer_set)
    work = tmp_path / "w"
    with pytest.raises(SystemExit) as caught:
        main(
            [
                "--answers", str(path),
                "--work-dir", str(work),
                "--run-holdout-once",
            ]
        )
    assert caught.value.code == 2
    assert not work.exists()


def test_the_run_once_flag_cannot_be_switched_on_by_the_environment(
    tmp_path, answer_set, no_llm, monkeypatch
):
    """環境変数では外せない（設定したまま残ると、テストにも効いてしまうため）。"""
    for name in (
        "RUN_HOLDOUT_ONCE",
        "AOI_RUN_HOLDOUT_ONCE",
        "AOI_EVAL_RUN_HOLDOUT_ONCE",
    ):
        monkeypatch.setenv(name, "1")
    path = _unused_holdout(tmp_path, answer_set)
    with pytest.raises(SystemExit) as caught:
        main(["--answers", str(path), "--work-dir", str(tmp_path / "w")])
    assert caught.value.code == 2


def test_run_eval_needs_the_run_once_flag_for_the_real_mark(tmp_path, answer_set):
    """`run_eval` を直に呼ぶ道にも同じ歯止めが効く（印は作らない）。"""
    payload = dict(
        _holdout_payload(answer_set),
        _meta={"split": "holdout", "source": HOLDOUT_SET_PATH_V2},
    )
    with pytest.raises(HoldoutMisuse):
        run_eval(
            responder=_NeverCalled(),
            root=tmp_path,
            work_dir=tmp_path / "w",
            answer_set=payload,
            verbose=False,
        )
    # 配線を組む前に止まるので、作業場所も印もできない
    assert not (tmp_path / "w").exists()
    assert not (tmp_path / "docs").exists()
    # 一時の印を渡す数え直し（テスト・突き合わせ）は、これまでどおり通る
    out = run_eval(
        responder=_NeverCalled(),
        root=ROOT,
        work_dir=tmp_path / "w2",
        answer_set=payload,
        items=[],
        verbose=False,
        holdout_mark=tmp_path / "mark.json",
    )
    assert out["summary"]["items"] == 0
    assert (tmp_path / "mark.json").exists()
