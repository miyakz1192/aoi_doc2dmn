"""取得元の表（道具・記録・申告）と、それを当てた判定のテスト（R18〜R22。第112回）。

- パートA：承認済みの表が読めること、確かめが効くこと、用紙と過不足が無いこと
- パートB：決められた口から来た値だけを使い、道具・記録が無ければ人に回ること
- パートC：申告が決め手の許可を人に回すこと（R20）
- パートD：共有を相手ごとに判定すること（R21）と、既知の穴 RU12 が塞がったこと
- パートE・F：流した数字を、結果のファイルで固定する

**LLM は呼ばない。**
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.runtime.aoi_eval import build_wiring
from src.runtime.decide import (
    MISSING_RECIPIENTS_REASON,
    SELF_DECLARED_REASON,
    decide,
    facts_needed,
    form_for_request,
)
from src.runtime.source_recount import RUNS, build_request, load_runs
from src.runtime.value_sources import (
    SOURCE_DECLARED,
    SOURCE_RECORD,
    SOURCE_TOOL,
    VALUE_SOURCES_PATH,
    ValueSourceError,
    ValueSources,
    check_against_wiring,
    load_value_sources,
)
from src.runtime.values import NO, UNKNOWN, YES

ROOT = Path(__file__).resolve().parents[1]
NDA = "秘密保持に関する合意をした相手"


@pytest.fixture(scope="session")
def wiring(tmp_path_factory):
    return build_wiring(tmp_path_factory.mktemp("value_sources"), root=ROOT)


@pytest.fixture(scope="session")
def sources(wiring) -> ValueSources:
    return load_value_sources(root=ROOT, wiring=wiring)


def _payload() -> dict:
    return json.loads((ROOT / VALUE_SOURCES_PATH).read_text(encoding="utf-8"))


def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "value_sources.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---- 第112回 パートA: 取得元の表（R18） ----


def test_the_approved_table_has_17_actions_and_62_facts(sources):
    """承認済みの表は、17行為・62項目で、承認者が書いてある（HANDOFF 付録1）。"""
    assert sources.meta["approved_by"] == "Kazuhiro"
    assert sources.meta["approved_at"] == "2026-12-28"
    assert len(sources.sources) == 17
    assert len({f for fs in sources.sources.values() for f in fs}) == 62
    # 取得元は3つだけ
    assert {s for fs in sources.sources.values() for s in fs.values()} == {
        SOURCE_TOOL,
        SOURCE_RECORD,
        SOURCE_DECLARED,
    }


def test_the_table_matches_the_form_of_every_action(sources, wiring):
    """各行為の用紙が読む項目と、表の項目に過不足が無い（パートA の2）。"""
    for action, facts in sources.sources.items():
        assert set(facts) == set(facts_needed(wiring, "あおい", action)), action
    # 読み込みの中でも同じ確かめをしている
    check_against_wiring(sources, wiring)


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
    payload["_meta"]["facts"] = 61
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


# ---- 第112回 パートD: 共有は相手ごとに判定する（R21） ----


def _share(
    partners: list[tuple[str, str]],
    *,
    target: str = "情報ファイル",
    two_or_more: bool = False,
) -> dict:
    kinds = {"情報ファイル": NO, "特権アカウント名": NO, "同一アカウント": NO, "その他": NO}
    kinds[target] = YES
    return {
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
    request = _share([(YES, NO)])
    request["recipients"].append({})
    record = decide(request, wiring, value_sources=sources)
    assert record["decision"] == "escalate"
    assert [r["decision"] for r in record["recipients"]] == ["許可", "escalate"]


def test_the_known_hole_is_closed_by_the_table(wiring, sources):
    """第110回に固定した既知の穴（RU12）が、取得元の表ありでは塞がった。

    表なしの振る舞い（許可）は
    `tests/test_aoi_eval.py::test_a_known_hole_shares_confidential_data_with_both_kinds_of_partner`
    に残してある。
    """
    both = decide(_share([(YES, YES)]), wiring, value_sources=sources)
    # 1人の相手が両方に「はい」のままなら、いままでと同じ（値の関係 第28組）
    assert both["decision"] == "許可"
    # 相手ごとに分けて渡せば塞がる
    split = decide(_share([(YES, NO), (NO, YES)]), wiring, value_sources=sources)
    assert split["decision"] == "禁止"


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
