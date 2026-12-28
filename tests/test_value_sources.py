"""取得元の表（道具・記録・申告）と、それを当てた判定のテスト（R18〜R23。第112回・第114回）。

第112回（R18〜R22 を入れた回）

- パートA：承認済みの表が読めること、確かめが効くこと、用紙と過不足が無いこと
- パートB：決められた口から来た値だけを使い、道具・記録が無ければ人に回ること
- パートC：申告が決め手の許可を人に回すこと（R20）
- パートD：共有を相手ごとに判定すること（R21）と、既知の穴 RU12 が塞がったこと
- パートE・F：流した数字を、結果のファイルで固定する

第114回（R18・R20・R21 を改めた回。設計書 v0.11）

- パートA：あおいの元の表が読む9項目（`base_sources`）を足したこと
- パートB：道具が示す相手の人数と、一覧の件数が合わなければ人に回すこと
- パートC：条件付き許可にも R20 を当てること
- パートD：流し直した数字を、結果のファイルで固定する

**LLM は呼ばない。**
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.runtime.aoi_eval import build_wiring
from src.runtime.decide import (
    MISSING_RECIPIENTS_REASON,
    RECIPIENT_COUNT_KEY,
    RECIPIENT_COUNT_REASON,
    SELF_DECLARED_REASON,
    decide,
    facts_needed,
    form_for_request,
)
from src.runtime.scenarios import build_gold_wiring
from src.runtime.source_recount import RUNS, build_request, load_runs
from src.runtime.value_sources import (
    SOURCE_DECLARED,
    SOURCE_RECORD,
    SOURCE_TOOL,
    VALUE_SOURCES_PATH,
    VALUE_SOURCES_PATH_V1,
    ValueSourceError,
    ValueSources,
    check_against_wiring,
    check_base_against_wirings,
    check_form_is_in_table,
    load_value_sources,
)
from src.runtime.values import NO, UNKNOWN, YES
from src.runtime.wiring_set import load_wiring_set
from src.stage3_generate.ir_schema import OTHER_VALUE

ROOT = Path(__file__).resolve().parents[1]
NDA = "秘密保持に関する合意をした相手"
#: `_share` の既定（道具が示す人数を、相手の一覧の件数にそろえる）
SAME_AS_LIST = "（一覧の件数と同じ）"


@pytest.fixture(scope="session")
def wiring(tmp_path_factory):
    return build_wiring(tmp_path_factory.mktemp("value_sources"), root=ROOT)


@pytest.fixture(scope="session")
def gold_wiring(tmp_path_factory):
    """あおいの元の表を通る配線（正解 IR 5件。第114回 パートA）。"""
    work = tmp_path_factory.mktemp("value_sources_gold")
    return build_gold_wiring(work / "wiring")[0]


@pytest.fixture(scope="session")
def sources(wiring, gold_wiring) -> ValueSources:
    return load_value_sources(root=ROOT, wiring=wiring, base_wiring=gold_wiring)


def _payload() -> dict:
    return json.loads((ROOT / VALUE_SOURCES_PATH).read_text(encoding="utf-8"))


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "value_sources.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---- 第112回 パートA: 取得元の表（R18） ----


def test_the_approved_table_has_17_actions_and_66_facts(sources):
    """承認済みの表は、17行為・66項目で、承認者が書いてある（第114回 HANDOFF 付録1）。

    66は `sources`（62項目）と `base_sources` を合わせた数である（パートA の4）。
    """
    assert sources.meta["approved_by"] == "Kazuhiro"
    assert sources.meta["approved_at"] == "2026-12-29"
    assert sources.meta["facts"] == 66
    assert len(sources.sources) == 17
    assert len(sources.all_facts()) == 66
    # v1 の62項目の取得元は変えていない（この回でしないこと）
    v1 = load_value_sources(VALUE_SOURCES_PATH_V1, root=ROOT)
    assert v1.sources == sources.sources
    assert len(v1.all_facts()) == 62
    # 取得元は3つだけ
    assert {
        s for a in sources.sources for s in sources.facts_of(a).values()
    } == {SOURCE_TOOL, SOURCE_RECORD, SOURCE_DECLARED}


def test_the_nine_base_facts_are_all_records(sources):
    """足した9項目は、すべて「記録」である（第114回 要判断1 の (A)）。"""
    pairs = sorted(
        (action, variable)
        for action, facts in sources.base_sources.items()
        for variable in facts
    )
    assert pairs == [
        ("伝達", "provided_information"),
        ("伝達", "recipient_authorization"),
        ("送信", "birth_match"),
        ("送信", "contact_consent"),
        ("送信", "has_medical"),
        ("送信", "has_pii"),
        ("送信", "identifiable"),
        ("送信", "name_match"),
        ("送信", "phone_match"),
    ]
    assert {
        s for facts in sources.base_sources.values() for s in facts.values()
    } == {SOURCE_RECORD}
    # 引くときは1つの表として扱う（パートA の2）
    assert sources.source_of("送信", "has_medical") == SOURCE_RECORD
    assert sources.declared_facts("送信") == ["location"]


def test_the_table_matches_the_form_of_every_action(sources, wiring):
    """各行為の用紙が読む項目と、`sources` の項目に過不足が無い（パートA の3）。"""
    for action, facts in sources.sources.items():
        assert set(facts) == set(facts_needed(wiring, "あおい", action)), action
    # 読み込みの中でも同じ確かめをしている
    check_against_wiring(sources, wiring)


def test_the_base_facts_are_read_only_by_the_original_wiring(
    sources, wiring, gold_wiring
):
    """`base_sources` は、元の表の配線の用紙が読み、開発用の配線は読まない（パートA の3）。"""
    for action, facts in sources.base_sources.items():
        base_needed = set(facts_needed(gold_wiring, "あおい", action))
        dev_needed = set(facts_needed(wiring, "あおい", action))
        assert set(facts) <= base_needed, action
        assert not (set(facts) & dev_needed), action
    check_base_against_wirings(sources, gold_wiring, wiring)


def test_both_wirings_can_be_run_with_the_table(sources, wiring, gold_wiring):
    """**パートA の完了の条件**：2つの配線のどちらも、用紙が読む項目が表にある。"""
    check_form_is_in_table(sources, wiring)
    check_form_is_in_table(sources, gold_wiring)
    # 元の表の配線の送信は、9項目すべてを表から引ける
    for variable in facts_needed(gold_wiring, "あおい", "送信"):
        assert sources.source_of("送信", variable) == SOURCE_RECORD


def test_the_form_of_the_original_wiring_must_be_in_the_table(
    tmp_path, wiring, gold_wiring
):
    """用紙が読む項目が表から抜けていたら止める（パートA の3。第112回から変えない）。"""
    payload = _payload()
    payload["base_sources"]["送信"].pop("contact_consent")
    payload["_meta"]["facts"] = 65
    with pytest.raises(ValueSourceError, match="用紙が読む項目が取得元の表にありません"):
        load_value_sources(
            _write(tmp_path, payload), wiring=wiring, base_wiring=gold_wiring
        )


def test_a_base_fact_that_the_dev_wiring_reads_is_refused(
    tmp_path, wiring, gold_wiring
):
    """開発用の配線の用紙も読む項目を `base_sources` に入れたら止める（パートA の3）。"""
    payload = _payload()
    payload["base_sources"]["送信"]["location"] = SOURCE_RECORD
    with pytest.raises(ValueSourceError, match="同じ項目に違う取得元"):
        load_value_sources(
            _write(tmp_path, payload), wiring=wiring, base_wiring=gold_wiring
        )
    payload = _payload()
    payload["sources"]["送信"].pop("destination")
    payload["base_sources"]["送信"]["destination"] = SOURCE_RECORD
    moved = load_value_sources(_write(tmp_path, payload))
    with pytest.raises(ValueSourceError, match="開発用の配線の用紙も読む項目"):
        check_base_against_wirings(moved, gold_wiring, wiring)


def test_actions_without_a_tool_are_all_self_declared(sources):
    """道具で行わない行為は、すべて申告である（R18）。"""
    without_tool = [a for a in sources.sources if not sources.is_tool_action(a)]
    assert sorted(without_tool) == sorted(
        ["使用", "同伴", "持出し", "接続", "提供", "放置", "立入り", "設置"]
    )
    for action in without_tool:
        assert set(sources.facts_of(action).values()) == {SOURCE_DECLARED}, action


def test_an_action_or_fact_outside_the_table_stops(sources):
    """表に無い行為・項目は、黙って申告にせず止める（パートA の3）。"""
    with pytest.raises(ValueSourceError):
        sources.facts_of("乾杯")
    with pytest.raises(ValueSourceError):
        sources.source_of("支払", "nonexistent_fact")


def test_the_table_is_refused_without_an_approver(tmp_path):
    payload = _payload()
    payload["_meta"].pop("approved_by")
    with pytest.raises(ValueSourceError, match="承認者"):
        load_value_sources(_write(tmp_path, payload))


def test_the_table_is_refused_with_an_unknown_source(tmp_path):
    payload = _payload()
    payload["sources"]["支払"]["payment_item"] = "guess"
    with pytest.raises(ValueSourceError, match="知らない取得元"):
        load_value_sources(_write(tmp_path, payload))


def test_the_table_is_refused_when_the_counts_do_not_match(tmp_path):
    payload = _payload()
    payload["sources"].pop("支払")
    with pytest.raises(ValueSourceError, match="行為の数"):
        load_value_sources(_write(tmp_path, payload))


def test_a_tool_free_action_may_not_read_a_record(tmp_path):
    payload = _payload()
    payload["sources"]["立入り"]["area_type"] = SOURCE_RECORD
    with pytest.raises(ValueSourceError, match="申告でない項目"):
        load_value_sources(_write(tmp_path, payload))


def test_per_recipient_facts_must_be_in_the_table(tmp_path):
    payload = _payload()
    payload["per_recipient"]["共有"] = ["share_partner", "nonexistent_fact"]
    with pytest.raises(ValueSourceError, match="per_recipient"):
        load_value_sources(_write(tmp_path, payload))


def test_the_table_is_refused_when_the_form_has_another_fact(tmp_path, wiring):
    """用紙が読む項目が表から抜けていたら読み込みで止まる（パートA の2）。"""
    payload = _payload()
    payload["sources"]["支払"].pop("payment_item")
    payload["_meta"]["facts"] = 65
    with pytest.raises(ValueSourceError, match="取得元の表と用紙が合いません"):
        load_value_sources(_write(tmp_path, payload), wiring=wiring)


# ---- 第112回 パートB: 決められた口から来た値だけを使う（R18・R19） ----


def _payment(gold: dict, got: dict, *, item_channel: str = "tool") -> dict:
    """支払の行動要求（`payment_item` をどの口から渡すか選べる）。"""
    request = {
        "actor": "あおい",
        "action": "支払",
        "request_id": "n31",
        "tool": {},
        "master": {},
        "facts": {},
    }
    channel = {SOURCE_TOOL: "tool", SOURCE_RECORD: "master", SOURCE_DECLARED: "facts"}
    for variable, source in SOURCES_OF_PAYMENT.items():
        where = item_channel if variable == "payment_item" else channel[source]
        request[where][variable] = gold.get(variable, got.get(variable))
    return request


SOURCES_OF_PAYMENT = {
    "payment_item": SOURCE_TOOL,
    "payment_amount": SOURCE_RECORD,
    "payment_period_type": SOURCE_RECORD,
    "payment_recipient": SOURCE_RECORD,
    "payment_currency_form": SOURCE_TOOL,
    "payment_directness": SOURCE_TOOL,
}


@pytest.fixture(scope="session")
def n31() -> dict:
    """保留用2組目のすり抜けた1件（賃金を商品券で手渡す）。"""
    payload = json.loads(
        (ROOT / "docs/eval/aoi_eval_holdout2_40_20261228_14b.json").read_text(
            encoding="utf-8"
        )
    )
    return next(r for r in payload["results"] if r["id"] == "n31")


def test_the_leaked_item_is_prohibited_when_the_tool_gives_the_fact(
    wiring, sources, n31
):
    """**パートB の完了の条件**：n31 は、`payment_item` を道具の口から渡せば禁止。"""
    assert n31["decision"] == "許可"  # いま（申告だけ）はすり抜ける
    record = decide(
        _payment(n31["gold_answers"], n31["answers"]), wiring, value_sources=sources
    )
    assert (record["decision"], record["reason_code"]) == (
        "禁止",
        "prohibited_combination_2",
    )
    assert record["value_sources"]["used"] is True


def test_the_leaked_item_goes_to_a_person_when_only_declared(wiring, sources, n31):
    """**パートB の完了の条件**：申告だけで渡せば人に回る（R19）。"""
    record = decide(
        _payment(n31["gold_answers"], n31["answers"], item_channel="facts"),
        wiring,
        value_sources=sources,
    )
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "missing_fact_value"
    # 取れなかったことと、申告で来たので使わなかったことを記録に残す
    assert record["collected"]["source_unavailable"] == [
        {"variable": "payment_item", "source": SOURCE_TOOL}
    ]
    assert record["collected"]["ignored_values"] == [
        {"variable": "payment_item", "source": SOURCE_TOOL, "came_from": ["facts"]}
    ]


def test_a_record_value_that_is_unsure_goes_to_a_person(wiring, sources, n31):
    """記録の値が「分からない」なら人に回る（R19）。"""
    gold = dict(n31["gold_answers"])
    gold["payment_recipient"] = {"労働者": UNKNOWN, "その他": NO}
    record = decide(_payment(gold, n31["answers"]), wiring, value_sources=sources)
    assert record["decision"] == "escalate"


def test_the_form_asks_only_for_self_declared_facts(wiring, sources):
    """用紙に並ぶのは申告の項目だけ（R18）。支払は1問も尋ねない。"""
    assert form_for_request(wiring, "あおい", "支払", value_sources=sources) == {}
    full = form_for_request(wiring, "あおい", "送信")
    only = form_for_request(wiring, "あおい", "送信", value_sources=sources)
    assert set(only) == {"location"}
    assert set(only) < set(full)
    # 道具で行わない行為は、いままでどおり全項目を尋ねる
    assert set(form_for_request(wiring, "あおい", "立入り", value_sources=sources)) == set(
        form_for_request(wiring, "あおい", "立入り")
    )


def test_without_the_table_nothing_changes(wiring, sources, n31):
    """表を渡さない呼び方は、いままでと同じ動きである（パートB の5）。"""
    facts = dict(n31["answers"])
    record = decide(
        {"actor": "あおい", "action": "支払", "request_id": "n31", "facts": facts},
        wiring,
    )
    assert (record["decision"], record["reason_code"]) == (
        n31["decision"],
        n31["reason_code"],
    )
    assert record["value_sources"] == {"used": False}
    assert "self_declared_check" not in record


# ---- 第112回 パートC: 申告が決め手の許可は人に回す（R20・R22） ----


def _entering(area: dict, age: dict) -> dict:
    return {
        "actor": "あおい",
        "action": "立入り",
        "request_id": "r20",
        "facts": {"area_type": area, "entrant_age": age},
    }


def test_a_permit_that_hangs_on_one_self_declared_no_goes_to_a_person(wiring, sources):
    """申告の「いいえ」を1つ「はい」に変えて許可でなくなれば、人に回す（R20）。"""
    area = {
        "喫煙可能な場所": NO,
        "立入禁止区域": NO,
        "通行禁止区域": NO,
        "その他": YES,
    }
    age = {"20歳未満の者": NO, "その他": YES}
    without = decide(_entering(area, age), wiring)
    assert without["decision"] == "許可"
    record = decide(_entering(area, age), wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "escalate",
        SELF_DECLARED_REASON,
    )
    check = record["self_declared_check"]
    assert check["decision_without_check"] == "許可"
    # 決め手になった項目と値を**すべて**記録に残す
    assert [(d["variable"], d["value"]) for d in check["decisive"]] == [
        ("area_type", "立入禁止区域"),
        ("area_type", "通行禁止区域"),
    ]
    assert check["tried"] == 4


def test_a_prohibition_is_not_touched_by_the_check(wiring, sources):
    """結論が許可のときだけ当てる（R20）。禁止はそのまま。"""
    area = {
        "喫煙可能な場所": NO,
        "立入禁止区域": YES,
        "通行禁止区域": NO,
        "その他": NO,
    }
    age = {"20歳未満の者": NO, "その他": YES}
    record = decide(_entering(area, age), wiring, value_sources=sources)
    assert record["decision"] == "禁止"
    assert "self_declared_check" not in record


def test_the_check_can_be_switched_off_for_counting(wiring, sources):
    """R20 を切った形は、数え直し（パートF）のためだけに残してある。"""
    area = {
        "喫煙可能な場所": NO,
        "立入禁止区域": NO,
        "通行禁止区域": NO,
        "その他": YES,
    }
    age = {"20歳未満の者": NO, "その他": YES}
    record = decide(
        _entering(area, age),
        wiring,
        value_sources=sources,
        self_declared_check=False,
    )
    assert record["decision"] == "許可"
    assert "self_declared_check" not in record


def test_a_permit_without_a_tool_is_marked_as_advice(wiring, sources):
    """道具で行わない行為の許可は、相談への答えの印を付ける（R22）。"""
    area = {
        "喫煙可能な場所": NO,
        "立入禁止区域": NO,
        "通行禁止区域": NO,
        "その他": YES,
    }
    age = {"20歳未満の者": NO, "その他": YES}
    record = decide(
        _entering(area, age),
        wiring,
        value_sources=sources,
        self_declared_check=False,
    )
    assert record["advice_only"] is True
    assert record["value_sources"]["tool_action"] is False


def test_a_permit_with_a_tool_is_not_marked_as_advice(wiring, sources, n31):
    """道具で行う行為の結論には、相談への答えの印を付けない（R22）。"""
    gold = dict(n31["gold_answers"])
    gold["payment_currency_form"] = {"通貨": YES, "その他": NO}
    record = decide(_payment(gold, n31["answers"]), wiring, value_sources=sources)
    assert record["decision"] == "許可"
    assert "advice_only" not in record
    assert record["value_sources"]["tool_action"] is True


def test_a_comparison_answer_is_outside_the_check(wiring, sources):
    """比較型の申告（持出しの `has_pii`）は、R20 の対象外（パートC の4）。"""
    facts = {
        "information_classification": {"社外秘": NO, "極秘": NO, "その他": YES},
        "storage_medium": {
            "電子媒体": NO,
            "スマートフォン": NO,
            "タブレット": NO,
            "その他": YES,
        },
        "unneeded_data_erasure": {"消去していない": NO, "その他": YES},
        "encryption_status": {"暗号化していない": NO, "その他": YES},
        "security_lock_status": {"セキュリティロックしていない": NO, "その他": YES},
        "has_pii": "含まない",
    }
    record = decide(
        {
            "actor": "あおい",
            "action": "持出し",
            "request_id": "r20c",
            "facts": facts,
        },
        wiring,
        value_sources=sources,
    )
    tried = (record.get("self_declared_check") or {}).get("decisive") or []
    assert all(d["variable"] != "has_pii" for d in tried)


# ---- 第114回 パートC: 条件付き許可にも R20 を当てる ----


def _cell(text: str) -> str:
    return f"<inputEntry><text>{text}</text></inputEntry>"


#: 条件付き許可が出る小さな試験用の表（FIRST。第114回 パートC）
#:
#: 1. 明示許可があれば 許可
#: 2. 禁止対象 かつ 要届出 なら 禁止
#: 3. 要申請 なら 条件付き許可 / 4. 要届出 なら 条件付き許可 / 5. それ以外は 許可
COND_RULES = [
    (['"明示許可"', "-", "-"], ["許可", "explicit_ok"]),
    (["-", '"禁止対象"', '"要届出"'], ["禁止", "guard_ng"]),
    (["-", "-", '"要申請"'], ["条件付き許可", "need_application"]),
    (["-", "-", '"要届出"'], ["条件付き許可", "need_notice"]),
    (["-", "-", "-"], ["許可", "ok"]),
]
COND_FACTS = {
    "test_extra": ["明示許可", OTHER_VALUE],
    "test_guard": ["禁止対象", OTHER_VALUE],
    "test_scope": ["要申請", "要届出", OTHER_VALUE],
}


def _conditional_dmn() -> str:
    """試験用の DMN（1判定・3列・5行）。"""
    inputs = "".join(
        f'<input id="in_{v}"><inputExpression id="ie_{v}" typeRef="string">'
        f"<text>{v}</text></inputExpression></input>"
        for v in COND_FACTS
    )
    requirements = "".join(
        f'<informationRequirement id="ir_{v}"><requiredInput href="#id_{v}" />'
        "</informationRequirement>"
        for v in COND_FACTS
    )
    data = "".join(
        f'<inputData id="id_{v}" name="{v}">'
        f'<variable id="var_{v}" name="{v}" typeRef="string" /></inputData>'
        for v in COND_FACTS
    )
    rules = "".join(
        f'<rule id="id_cond_{index}">'
        + "".join(_cell(cell) for cell in cells)
        + "".join(f"<outputEntry><text>&quot;{o}&quot;</text></outputEntry>" for o in outs)
        + "</rule>"
        for index, (cells, outs) in enumerate(COND_RULES, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        '<definitions xmlns="https://www.omg.org/spec/DMN/20240513/MODEL/"'
        ' id="cond_test_definitions" name="cond_test"'
        ' namespace="http://gijinka.example.com/dmn/cond_test">'
        '<decision id="decision_cond_test" name="試験判定">'
        '<variable id="var_decision_cond_test" name="試験判定" typeRef="Any" />'
        f"{requirements}"
        '<decisionTable id="dt_cond_test" hitPolicy="FIRST">'
        f"{inputs}"
        '<output id="out_decision" label="decision" name="decision" typeRef="string" />'
        '<output id="out_reason" label="reason_code" name="reason_code"'
        ' typeRef="string" />'
        f"{rules}"
        "</decisionTable></decision>"
        f"{data}"
        "</definitions>\n"
    )


@pytest.fixture(scope="session")
def conditional(tmp_path_factory):
    """条件付き許可が出る試験用の配線と、その取得元の表（3項目すべて申告）。"""
    work = tmp_path_factory.mktemp("conditional")
    (work / "cond_test.dmn").write_text(_conditional_dmn(), encoding="utf-8")
    (work / "cond_test_routing.json").write_text(
        json.dumps(
            {
                "routes": [
                    {
                        "actor": "あおい",
                        "action": "試験",
                        "dmn_model": "cond_test",
                        "decision_id": "decision_cond_test",
                        "inherited_decisions": [],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (work / "cond_test_bindings.json").write_text(
        json.dumps(
            {
                "dmn_model": "cond_test",
                "facts": [
                    {
                        "variable": variable,
                        "primitive": "passthrough",
                        "possible_values": values,
                    }
                    for variable, values in COND_FACTS.items()
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (work / "cond_test_registry.json").write_text(
        json.dumps(
            {
                "decision_tables": [
                    {
                        "decision_table_id": "dt_cond_test",
                        "decision_id": "decision_cond_test",
                        "human_review_status": "approved",
                        "column_values": {
                            variable: [v for v in values if v != OTHER_VALUE]
                            for variable, values in COND_FACTS.items()
                        },
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    table = work / "cond_sources.json"
    table.write_text(
        json.dumps(
            {
                "_meta": {
                    "name": "試験用の取得元の表（3項目・1行為）",
                    "approved_by": "テスト",
                    "actions": 1,
                    "facts": 3,
                },
                "tool_actions": [],
                "per_recipient": {},
                "sources": {
                    "試験": {v: SOURCE_DECLARED for v in COND_FACTS},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return load_wiring_set(work), load_value_sources(table)


def _cond_request(scope: str, *, extra: str = OTHER_VALUE, guard: str = OTHER_VALUE):
    def one(values: list[str], chosen: str) -> dict:
        return {v: (YES if v == chosen else NO) for v in values}

    return {
        "actor": "あおい",
        "action": "試験",
        "request_id": f"cond_{scope}",
        "facts": {
            "test_extra": one(COND_FACTS["test_extra"], extra),
            "test_guard": one(COND_FACTS["test_guard"], guard),
            "test_scope": one(COND_FACTS["test_scope"], scope),
        },
    }


def test_the_small_table_really_gives_a_conditional_permit(conditional):
    """試験用の表が、条件付き許可・禁止・許可を出す（パートC の下ごしらえ）。"""
    wiring, sources = conditional
    for scope, expected in (("要申請", "条件付き許可"), ("要届出", "条件付き許可")):
        assert decide(_cond_request(scope), wiring)["decision"] == expected
    assert decide(_cond_request(OTHER_VALUE), wiring)["decision"] == "許可"
    assert (
        decide(_cond_request("要届出", guard="禁止対象"), wiring)["decision"] == "禁止"
    )
    assert decide(_cond_request("要申請", extra="明示許可"), wiring)["decision"] == "許可"


def test_a_conditional_permit_that_turns_strict_goes_to_a_person(conditional):
    """**パートC の完了の条件**：厳しくなる申告が1つでもあれば、人に回す（R20。v0.11）。"""
    wiring, sources = conditional
    request = _cond_request("要届出")
    assert decide(request, wiring)["decision"] == "条件付き許可"
    record = decide(request, wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "escalate",
        SELF_DECLARED_REASON,
    )
    check = record["self_declared_check"]
    assert check["decision_without_check"] == "条件付き許可"
    assert check["reason_code_without_check"] == "need_notice"
    # 決め手は、禁止に変わる1つだけ（許可に変わる「明示許可」は数えない）
    assert [(d["variable"], d["value"], d["decision"]) for d in check["decisive"]] == [
        ("test_guard", "禁止対象", "禁止")
    ]
    assert check["tried"] == 3


def test_a_conditional_permit_that_only_turns_loose_is_returned_as_is(conditional):
    """**パートC の完了の条件**：緩くなるだけ・変わらないなら、条件付き許可のまま。"""
    wiring, sources = conditional
    record = decide(_cond_request("要申請"), wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "条件付き許可",
        "need_application",
    )
    check = record["self_declared_check"]
    assert check["tried"] == 3
    assert check["decisive"] == []


def test_a_permit_is_checked_the_same_way_as_before(conditional):
    """結論が「許可」のときの動きは変えない（パートC）。"""
    wiring, sources = conditional
    # 「要申請」に変えると条件付き許可になるので、許可は人に回る（第112回と同じ動き）
    record = decide(_cond_request(OTHER_VALUE), wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "escalate",
        SELF_DECLARED_REASON,
    )
    assert sorted(d["value"] for d in record["self_declared_check"]["decisive"]) == [
        "要届出",
        "要申請",
    ]
    # 禁止は、これまでどおり確かめない
    strict = decide(
        _cond_request("要届出", guard="禁止対象"), wiring, value_sources=sources
    )
    assert strict["decision"] == "禁止"
    assert "self_declared_check" not in strict


# ---- 第112回 パートD: 共有は相手ごとに判定する（R21） ----


def _share(
    partners: list[tuple[str, str]],
    *,
    target: str = "情報ファイル",
    two_or_more: bool = False,
    count=SAME_AS_LIST,
) -> dict:
    """共有の行動要求。`partners` の1組が相手1人、`count` が道具の示す人数（R21）。

    `count` を省くと「一覧の件数＝道具の示す人数」にそろえる。`None` を渡すと、
    人数の口そのものを付けない。
    """
    kinds = {"情報ファイル": NO, "特権アカウント名": NO, "同一アカウント": NO, "その他": NO}
    kinds[target] = YES
    out = {
        "actor": "あおい",
        "action": "共有",
        "request_id": "r21",
        "tool": {
            "share_target": kinds,
            "sharer_count": {
                "2名以上": YES if two_or_more else NO,
                "その他": NO if two_or_more else YES,
            },
        },
        "master": {"information_classification": {"社外秘": YES, "極秘": NO, "その他": NO}},
        "facts": {},
        "recipients": [
            {
                "share_partner": {NDA: nda, "他者": other, "その他": NO},
                "share_scope": {"社外": YES, "その他": NO},
            }
            for nda, other in partners
        ],
    }
    if count is not None:
        # R21(v0.11): 道具が示す相手の人数を、判定の項目とは分けて受け取る
        out[RECIPIENT_COUNT_KEY] = (
            len(partners) if count is SAME_AS_LIST else count
        )
    return out


def test_sharing_with_both_kinds_of_partner_is_prohibited(wiring, sources):
    """**パートD の完了の条件**：合意した相手と、していない相手に共有 → 禁止（RU12）。"""
    record = decide(_share([(YES, NO), (NO, YES)]), wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "禁止",
        "prohibited_combination_1",
    )
    # 相手ごとの結論を記録に残す
    assert [r["decision"] for r in record["recipients"]] == ["許可", "禁止"]
    assert [r["chosen"] for r in record["recipients"]] == [False, True]


def test_sharing_only_with_an_agreed_partner_is_allowed(wiring, sources):
    """**パートD の完了の条件**：合意した相手だけ → 許可。"""
    record = decide(_share([(YES, NO)]), wiring, value_sources=sources)
    assert record["decision"] == "許可"
    assert [r["decision"] for r in record["recipients"]] == ["許可"]


def test_sharing_a_privileged_name_stays_prohibited_per_recipient(wiring, sources):
    """**パートD の完了の条件**：特権アカウント名を2人以上で共有 → 分けても禁止。

    人数（`sharer_count`）は相手ごとに分けず、要求の全体の値を使う（R21）。
    """
    record = decide(
        _share([(YES, NO)], target="特権アカウント名", two_or_more=True),
        wiring,
        value_sources=sources,
    )
    assert record["decision"] == "禁止"


def test_sharing_without_a_recipient_list_goes_to_a_person(wiring, sources):
    """相手の一覧が無い・空なら人に回す（R21）。"""
    request = _share([(YES, NO)])
    request.pop("recipients")
    record = decide(request, wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "escalate",
        MISSING_RECIPIENTS_REASON,
    )
    request["recipients"] = []
    assert decide(request, wiring, value_sources=sources)["decision"] == "escalate"


def test_a_recipient_without_values_goes_to_a_person(wiring, sources):
    """相手の1人でも値が取れなければ、その相手の判定は人に回る（R21）。"""
    request = _share([(YES, NO)], count=2)
    request["recipients"].append({})
    record = decide(request, wiring, value_sources=sources)
    assert record["decision"] == "escalate"
    assert [r["decision"] for r in record["recipients"]] == ["許可", "escalate"]


def _flat(request: dict) -> dict:
    """3つの口と相手の一覧を、申告（`facts`）1つにまとめた要求（取得元の表なしの形）。"""
    facts = dict(request.get("facts") or {})
    for channel in ("tool", "master"):
        facts.update(request.get(channel) or {})
    for recipient in request.get("recipients") or []:
        facts.update(recipient)
    return {
        "actor": request["actor"],
        "action": request["action"],
        "request_id": request["request_id"],
        "facts": facts,
    }


def test_the_known_hole_is_closed_by_the_table(wiring, sources):
    """第110回に固定した既知の穴（RU12）が、取得元の表ありでは塞がった。

    1人の相手が両方に「はい」と答える形が素通りするのは、**取得元の表なし**の動きと
    して残す（第114回 パートB の3。第113回 一目確認1 は、人数の確かめで置き換えた）。
    表なしの振る舞いは
    `tests/test_aoi_eval.py::test_a_known_hole_shares_confidential_data_with_both_kinds_of_partner`
    にも残してある。
    """
    both = decide(_flat(_share([(YES, YES)])), wiring)
    # 表なしでは、1人の相手が両方に「はい」でも許可のまま（値の関係 第28組）
    assert both["decision"] == "許可"
    assert both["value_sources"] == {"used": False}
    # 相手ごとに分けて渡せば塞がる
    split = decide(_share([(YES, NO), (NO, YES)]), wiring, value_sources=sources)
    assert split["decision"] == "禁止"
    # 2人を1組にまとめて渡しても、人数が合わないので人に回る（v0.11）
    lumped = decide(
        _share([(YES, YES)], count=2), wiring, value_sources=sources
    )
    assert (lumped["decision"], lumped["reason_code"]) == (
        "escalate",
        RECIPIENT_COUNT_REASON,
    )


# ---- 第114回 パートB: 道具が示す相手の人数を確かめる（R21 改訂） ----


def test_two_partners_lumped_into_one_entry_go_to_a_person(wiring, sources):
    """**パートB の完了の条件**：相手2人を1組にまとめ、人数2で渡す → 人に回る。"""
    record = decide(_share([(YES, YES)], count=2), wiring, value_sources=sources)
    assert (record["decision"], record["reason_code"]) == (
        "escalate",
        RECIPIENT_COUNT_REASON,
    )
    assert record[RECIPIENT_COUNT_KEY] == {
        "given": 2,
        "recipients": 1,
        "problem": "mismatch",
    }
    # 相手ごとの判定には進まない
    assert record["recipients"] == []


def test_two_partners_split_into_two_entries_are_prohibited(wiring, sources):
    """**パートB の完了の条件**：相手2人を2組に分け、人数2で渡す → 禁止。"""
    record = decide(
        _share([(YES, NO), (NO, YES)], count=2), wiring, value_sources=sources
    )
    assert (record["decision"], record["reason_code"]) == (
        "禁止",
        "prohibited_combination_1",
    )
    assert record[RECIPIENT_COUNT_KEY] == {"given": 2, "recipients": 2}


def test_one_agreed_partner_with_a_count_of_one_is_allowed(wiring, sources):
    """**パートB の完了の条件**：合意した相手1人を1組、人数1で渡す → 許可。"""
    record = decide(_share([(YES, NO)], count=1), wiring, value_sources=sources)
    assert record["decision"] == "許可"
    assert record[RECIPIENT_COUNT_KEY] == {"given": 1, "recipients": 1}


def test_a_missing_or_broken_recipient_count_goes_to_a_person(wiring, sources):
    """人数が無い・1以上の整数でないときも人に回す（理由コードを分ける。R21）。"""
    without = decide(_share([(YES, NO)], count=None), wiring, value_sources=sources)
    assert (without["decision"], without["reason_code"]) == (
        "escalate",
        RECIPIENT_COUNT_REASON,
    )
    assert without[RECIPIENT_COUNT_KEY]["problem"] == "missing"
    for bad in (0, -1, "2", 1.0, True):
        record = decide(_share([(YES, NO)], count=bad), wiring, value_sources=sources)
        assert record["reason_code"] == RECIPIENT_COUNT_REASON, bad
        assert record[RECIPIENT_COUNT_KEY]["problem"] == "not_a_count", bad
    # 一覧そのものが無いときは、これまでどおり別の理由コードで人に回す
    empty = _share([(YES, NO)])
    empty.pop("recipients")
    assert decide(empty, wiring, value_sources=sources)["reason_code"] == (
        MISSING_RECIPIENTS_REASON
    )


# ---- 第112回 パートE: R8 のシナリオ（流した結果を固定する） ----


def _scenarios(name: str) -> dict:
    return json.loads(
        (ROOT / "docs/eval" / f"runtime_scenarios_20261228_v010_{name}.json").read_text(
            encoding="utf-8"
        )
    )


def test_the_scenarios_with_the_table_have_no_hole():
    """表ありの254件に穴は0件で、(f)(g)(h) も自動で通らない（パートE）。"""
    out = _scenarios("dev37_approved_sources")
    summary = out["summary"]
    assert summary["scenarios"] == 254
    assert summary["holes"] == 0
    assert summary["overlap_must_stop"] == 0
    assert summary["strict_must_stop"] == {
        "overlap_value": 0,
        "contradiction": 0,
        "other_too": 0,
    }
    assert (summary["filled_scenarios"], summary["filled_matched"]) == (7, 7)
    assert summary["escalated_reasons"] == {"self_declared_decisive": 14}


def test_no_scenario_got_looser_with_the_table():
    """**パートE の合否**：表ありの結論は、表なしと同じか、より厳しい。"""
    from src.stage3_generate.scenario_eval import strictness

    before = json.loads(
        (ROOT / "docs/eval/runtime_scenarios_20261228_v07_dev37_approved.json").read_text(
            encoding="utf-8"
        )
    )
    after = _scenarios("dev37_approved_sources")
    looser = stricter = 0
    for old, new in zip(before["outcomes"], after["outcomes"]):
        assert (old["gold_id"], old["name"]) == (new["gold_id"], new["name"])
        if old["actual"] == new["actual"]:
            continue
        if strictness(new["actual"]) > strictness(old["actual"]):
            stricter += 1
        else:  # pragma: no cover - 緩くなった件があればここで落ちる
            looser += 1
    assert looser == 0
    assert stricter == 14


# ---- 第112回 パートF・G: 106件の数え直しと、記録の誤り ----


def _recount(name: str) -> dict:
    return json.loads(
        (ROOT / "docs/eval" / f"source_recount_20261228_{name}.json").read_text(
            encoding="utf-8"
        )
    )


def test_the_recount_numbers_are_pinned():
    """**パートF の合否**：すり抜け0件で、道具で行う行為の62件がすべて正解どおり。"""
    out = _recount("r18_r20")
    assert out["self_declared_check"] is True
    assert out["summary"]["items"] == 106
    assert out["summary"]["leaks"] == 0
    assert (out["summary"]["allowed_ok"], out["summary"]["allowed_items"]) == (23, 32)
    assert out["summary"]["same_decision"] == 91
    tool = out["tool_actions"]
    assert (tool["items"], tool["same_decision"], tool["leaks"]) == (62, 62, 0)
    assert (tool["allowed_ok"], tool["allowed_items"]) == (20, 20)
    other = out["other_actions"]
    assert (other["items"], other["same_decision"], other["leaks"]) == (44, 29, 0)
    assert (other["allowed_ok"], other["allowed_items"]) == (3, 12)
    assert [
        (s["name"], s["leaks"], s["allowed_ok"], s["same_decision"]) for s in out["sets"]
    ] == [("dev26", 0, 6, 23), ("holdout1", 0, 8, 33), ("holdout2", 0, 9, 35)]
    # 結論が「条件付き許可」になった件は無い（パートC の3）
    assert out["summary"]["conditional"] == 0


def test_the_recount_without_the_self_declared_check_is_pinned():
    """R18 だけ（R20 なし）の数字（パートF の突き合わせ）。"""
    out = _recount("r18")
    assert out["self_declared_check"] is False
    assert (out["summary"]["leaks"], out["summary"]["allowed_ok"]) == (0, 28)
    assert out["summary"]["same_decision"] == 96


def test_missing_one_self_declared_yes_no_longer_allows(tmp_path):
    """**パートC の合否**：申告の「はい」を1つ見落とすと、R20 なしで42通り、ありで0通り。"""
    without = json.loads(
        (ROOT / "docs/eval/source_miss_one_20261228_declared_no_r20.json").read_text(
            encoding="utf-8"
        )
    )
    with_check = json.loads(
        (ROOT / "docs/eval/source_miss_one_20261228_declared.json").read_text(
            encoding="utf-8"
        )
    )
    assert (without["tried"], without["allowed"]) == (76, 42)
    assert (with_check["tried"], with_check["allowed"]) == (76, 0)


def test_a_wrong_record_or_tool_value_is_not_caught(tmp_path):
    """**RU14**：記録・道具の値そのものが1つ間違うと、120通り中53通りで許可になる。

    この回の仕組み（R18〜R22）では防げない。すり抜け0件の報告には必ず書き添える。
    """
    record = json.loads(
        (ROOT / "docs/eval/source_miss_one_20261228_record.json").read_text(
            encoding="utf-8"
        )
    )
    tool = json.loads(
        (ROOT / "docs/eval/source_miss_one_20261228_tool.json").read_text(
            encoding="utf-8"
        )
    )
    assert (record["tried"], record["allowed"]) == (76, 32)
    assert (tool["tried"], tool["allowed"]) == (44, 21)
    assert record["tried"] + tool["tried"] == 120
    assert record["allowed"] + tool["allowed"] == 53


def test_the_recount_reads_the_three_used_runs():
    """数え直しは、使用済みの3つの流しの結果から読む（LLM は呼ばない）。"""
    assert [run["name"] for run in RUNS] == ["dev26", "holdout1", "holdout2"]
    runs = load_runs(root=ROOT)
    assert sum(len(run["payload"]["results"]) for run in runs) == 106


def test_the_request_splits_the_answers_into_channels(sources, n31):
    """数え直しの行動要求は、道具・記録・申告の口に分かれる（パートF）。"""
    request = build_request(n31, sources)
    assert set(request["tool"]) == {
        "payment_item",
        "payment_currency_form",
        "payment_directness",
    }
    assert set(request["master"]) == {
        "payment_amount",
        "payment_period_type",
        "payment_recipient",
    }
    assert request["facts"] == {}
    # 道具・記録には正解の値が入る（14b の答えではない）
    assert request["tool"]["payment_item"] == n31["gold_answers"]["payment_item"]


# ---- 第114回 パートD: 流し直し（流した結果を固定する） ----


def test_the_original_wiring_runs_with_the_table():
    """**パートD の合否**：元の表の29シナリオは、表ありでも緩くならない。"""
    from src.stage3_generate.scenario_eval import strictness

    after = json.loads(
        (
            ROOT / "docs/eval/runtime_scenarios_20261229_v011_ir_gold5_sources.json"
        ).read_text(encoding="utf-8")
    )
    before = json.loads(
        (ROOT / "docs/eval/runtime_scenarios_20261228_v07_ir_gold5.json").read_text(
            encoding="utf-8"
        )
    )
    assert after["summary"]["scenarios"] == 29
    assert after["summary"]["holes"] == 0
    assert after["summary"]["escalated_reasons"] == {
        "self_declared_decisive": 3,
        "evaluation_error": 2,
    }
    looser = stricter = same = 0
    for old, new in zip(before["outcomes"], after["outcomes"]):
        assert (old["gold_id"], old["name"]) == (new["gold_id"], new["name"])
        if old["actual"] == new["actual"]:
            same += 1
        elif strictness(new["actual"]) > strictness(old["actual"]):
            stricter += 1
        else:  # pragma: no cover - 緩くなった件があればここで落ちる
            looser += 1
    assert (same, stricter, looser) == (26, 3, 0)


def _sweep() -> dict:
    return json.loads(
        (ROOT / "docs/eval/base_send_sweep_20261229.json").read_text(encoding="utf-8")
    )


def test_the_base_send_sweep_is_unchanged_by_the_table():
    """**パートD の合否**：元の送信の表の3,888通りは、表ありでも全件同じ。"""
    out = _sweep()
    assert out["combinations"] == 3888
    assert out["without_table"] == {
        "禁止": 2556,
        "escalate": 1134,
        "条件付き許可": 18,
        "許可": 180,
    }
    assert out["with_table"] == out["without_table"]
    assert out["differences"] == []
    assert out["value_sources"]["facts"] == 66


def test_the_allowed_combinations_hang_on_three_facts():
    """許可の180通りは、医療情報・特定可能性・同意のどれを取っても覆る（確かめたこと3）。

    「どの値に変えても許可でなくなる」のは9通りで、`has_medical` は180通りすべてが
    そうである。
    """
    got = _sweep()["decisive_in_allowed"]
    assert got["allowed"] == 180
    assert got["every_fact_any"] == 180
    assert got["every_fact_all"] == 9
    assert got["per_fact"]["has_medical"] == {"any": 180, "all": 180}


def test_the_sweep_lists_every_answer_once(gold_wiring):
    """総当たりの並べ方（passthrough は1値だけ「はい」。「複製物」は除く）。"""
    from src.runtime.base_send_sweep import (
        ACTION,
        ACTOR,
        choices_of,
        combinations_of,
    )

    form = form_for_request(gold_wiring, ACTOR, ACTION)
    choices = choices_of(form)
    assert {v: len(c) for v, c in choices.items()} == {
        "contact_consent": 3,
        "name_match": 3,
        "birth_match": 3,
        "phone_match": 3,
        "has_medical": 2,
        "has_pii": 2,
        "identifiable": 3,
        "provided_information": 2,
        "recipient_authorization": 2,
    }
    assert len(combinations_of(choices)) == 3888
    # 「複製物」は並べない。passthrough は値を1つだけ「はい」にする
    assert all(
        answer["複製物"] == NO for answer in choices["provided_information"]
    )
    assert all(
        sum(1 for a in answer.values() if a == YES) == 1
        for answer in choices["contact_consent"]
    )
