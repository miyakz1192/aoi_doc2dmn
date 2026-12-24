"""実行時の仕組み(U4)の単体テスト(実行時の設計書 v0.3。R1〜R7・R11)。

受け入れ経路のテスト(`test_acceptance_paths.py`)と同じ、あおいの送信可否判定の配線を
使う。LLM は呼ばない。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_acceptance_paths as A

from src.stage3_generate.ir_schema import ValueAlias
from src.stage3_generate.wiring_generator import generate_wiring_bundle
from src.runtime.decide import (
    NO_ROUTE_REASON,
    UNKNOWN_DECLARED,
    choices_for,
    decide,
    decide_file,
)
from src.runtime.wiring_set import load_wiring_set

REPO_ROOT = Path(__file__).resolve().parents[1]

#: R11: passthrough の fact は値ごとに「はい／いいえ」で答える
CONSENT = {"不同意": "いいえ", "同意": "はい", "保留": "いいえ", "その他": "いいえ"}

#: 正しい値をすべて渡した要求（自己申告だけ）
GOOD_FACTS = {
    "name_match": "一致",
    "birth_match": "一致",
    "phone_match": "一致",
    "has_medical": "含まない",
    "has_pii": "含む",
    "identifiable": "可能",
    "contact_consent": dict(CONSENT),
}


def _bundle(aliases=None):
    ir = A.level2_ir.__wrapped__()
    registry = A.aoi_registry.__wrapped__()
    if aliases:
        # 層3（登録簿）の fact に、承認済みの同義語を足した状態にする（R3）
        for variable, items in aliases.items():
            entry = next(
                f for f in registry.fact_registry if f["variable"] == variable
            )
            entry["value_aliases"] = [a.to_json() for a in items]
    return ir, generate_wiring_bundle(ir, registry=registry, dmn_dir=A.DMN_DIR)


def _wiring(tmp_path, aliases=None, **kwargs):
    ir, bundle = _bundle(aliases)
    bundle.write_all(tmp_path, ir.target.dmn_model)
    # あおいの既存の表は承認の記録を持たず、この IR の表も pending なので、
    # R10 の例外を指定して読む（R10 そのものは test_runtime_values.py で確かめる）
    kwargs.setdefault("allow_unapproved", True)
    return load_wiring_set(tmp_path, **kwargs)


def _request(**over):
    out = {"actor": "あおい", "action": "送信", "facts": dict(GOOD_FACTS)}
    for key, value in over.items():
        if key == "facts":
            out["facts"].update(value)
        else:
            out[key] = value
    return out


# --------------------------------------------------------------------------
# R2: 閉じた選択
# --------------------------------------------------------------------------


def test_a_value_outside_the_closed_choice_goes_to_a_person(tmp_path):
    """R2・R11: 用紙に無い語への答えは、入口が人に回す（D46）。"""
    wiring = _wiring(tmp_path)
    record = decide(
        _request(facts={"contact_consent": dict(CONSENT, **{"未回答": "はい"})}), wiring
    )
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "unknown_fact_value"
    entry = record["decisions"][0]["result"]
    assert entry["_unknown_facts"] == ["contact_consent"]


def test_the_form_lists_the_values_a_decision_can_take(tmp_path):
    """R2: 判定が読む fact ごとに、取れる値の一覧を返す（あおいに示す「用紙」）。"""
    wiring = _wiring(tmp_path)
    form = choices_for(wiring, ["contact_consent", "birth_match"])
    # passthrough には予約語「その他」が入る（D45）。比較型には入らない
    assert form["contact_consent"]["values"] == ["不同意", "同意", "保留", "その他"]
    assert form["birth_match"]["values"] == ["一致", "不一致", "未提供"]
    assert form["contact_consent"]["unknown"] == UNKNOWN_DECLARED
    # R11: passthrough は値ごとに「はい／いいえ／分からない」で答える
    assert form["contact_consent"]["answers"] == ["はい", "いいえ", UNKNOWN_DECLARED]
    assert form["contact_consent"]["other_value"]["question"]
    assert form["birth_match"]["answers"] is None


def test_the_declared_unknown_goes_to_a_person(tmp_path):
    """R2: 「分からない」は欠け（P70）と同じに扱い、内訳で分ける。"""
    wiring = _wiring(tmp_path)
    record = decide(_request(facts={"birth_match": UNKNOWN_DECLARED}), wiring)
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "missing_fact_value"
    result = record["decisions"][0]["result"]
    assert result["_missing_facts"] == ["birth_match"]
    assert result["_unknown_declared"] == ["birth_match"]
    assert record["collected"]["declared_unknown"] == ["birth_match"]


def test_a_missing_value_goes_to_a_person(tmp_path):
    """P70: 値が渡されない列も人に回る。"""
    wiring = _wiring(tmp_path)
    request = _request()
    del request["facts"]["birth_match"]
    record = decide(request, wiring)
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "missing_fact_value"


# --------------------------------------------------------------------------
# R3: 承認済みの同義語だけ
# --------------------------------------------------------------------------


def test_an_approved_alias_is_translated(tmp_path):
    """R3: 承認済みの同義語は表の値に直す。"""
    wiring = _wiring(
        tmp_path,
        aliases={
            "contact_consent": [
                ValueAlias(alias="OK", value="同意", approved_by="Kazuhiro")
            ]
        },
    )
    assert wiring.facts["contact_consent"]["value_aliases"][0]["alias"] == "OK"
    answer = {k: v for k, v in CONSENT.items() if k != "同意"}
    record = decide(
        _request(facts={"contact_consent": dict(answer, **{"OK": "はい"})}), wiring
    )
    assert record["decision"] != "escalate"
    assert record["collected"]["aliases_used"] == [
        {"from": "OK", "to": "同意", "variable": "contact_consent"}
    ]
    assert record["collected"]["values"]["contact_consent"]["同意"] == "はい"


def test_an_unapproved_alias_is_not_translated(tmp_path):
    """R3: 承認されていない同義語は直さず、知らない値として人に回す。"""
    wiring = _wiring(
        tmp_path,
        aliases={"contact_consent": [ValueAlias(alias="OK", value="同意")]},
    )
    # 「同意」にも答えたうえで、直せない語「OK」に答える（欠けではなく知らない語）
    record = decide(
        _request(
            facts={"contact_consent": dict(CONSENT, **{"同意": "いいえ", "OK": "はい"})}
        ),
        wiring,
    )
    assert record["decision"] == "escalate"
    assert record["reason_code"] == "unknown_fact_value"
    assert record["collected"]["aliases_used"] == []
    # 用紙にも承認済みのものしか載せない
    assert choices_for(wiring, ["contact_consent"])["contact_consent"]["aliases"] == {}


# --------------------------------------------------------------------------
# R4: 取得元と、自己申告だけで決まる判定の印
# --------------------------------------------------------------------------


def test_self_declared_only_is_flagged(tmp_path):
    """R4: 制限的な行が自己申告の fact だけで決まる判定に印を付ける。"""
    wiring = _wiring(tmp_path)
    record = decide(_request(), wiring)
    assert record["self_declared_only"] == ["decision_transmission"]
    assert record["decisions"][0]["self_declared_only"] is True
    assert set(record["collected"]["provenance"].values()) == {"action_request"}


def test_values_from_the_master_remove_the_flag(tmp_path):
    """R4: 制限的な行の列がマスタから来ていれば、印は付かない。

    送信判定の制限的な行は、`contact_consent`（自己申告）か、情報分類判定・本人確認判定を
    ドット参照した列で決まる。ドット参照の列は**参照先の判定が読む fact**をたどって
    判断するので（例: 分類は has_medical・has_pii・identifiable）、そこがマスタから
    来ていれば自己申告だけでは決まらない。
    """
    wiring = _wiring(tmp_path)
    from_master = ("has_medical", "has_pii", "identifiable", "contact_consent")
    request = {
        "actor": "あおい",
        "action": "送信",
        "facts": {k: v for k, v in GOOD_FACTS.items() if k not in from_master},
        "master": {k: v for k, v in GOOD_FACTS.items() if k in from_master},
    }
    record = decide(request, wiring)
    assert record["self_declared_only"] == []
    assert record["collected"]["provenance"]["has_pii"] == "master"
    assert record["collected"]["provenance"]["name_match"] == "action_request"


# --------------------------------------------------------------------------
# R5: 入口を通らない呼び方が無い
# --------------------------------------------------------------------------


def test_the_runtime_never_calls_the_dmn_without_the_entry():
    """R5・P69: 実行時のコードは、入口（evaluate_scenario）だけを通って DMN を呼ぶ。"""
    source = (REPO_ROOT / "src" / "runtime" / "decide.py").read_text(encoding="utf-8")
    assert ".evaluate(" not in source, "DMN を直に呼ぶ行がある"
    assert "evaluate_scenario(" in source


def test_a_request_with_no_route_goes_to_a_person(tmp_path):
    """ルーティング表に行が無い要求は、黙って許可にせず人に回す。"""
    wiring = _wiring(tmp_path)
    record = decide(_request(action="持ち出し"), wiring)
    assert record["decision"] == "escalate"
    assert record["reason_code"] == NO_ROUTE_REASON


# --------------------------------------------------------------------------
# R7: 記録と CLI
# --------------------------------------------------------------------------


def test_the_record_keeps_everything_the_decision_rested_on(tmp_path):
    """R7: 引いた判定・集めた値と取得元・入口の結果・結論を残す。"""
    wiring = _wiring(tmp_path)
    record = decide(_request(request_id="req-1"), wiring)
    assert record["request_id"] == "req-1"
    assert record["routes"][0]["decision_id"] == "decision_transmission"
    assert record["collected"]["values"] == GOOD_FACTS
    assert record["decisions"][0]["facts_read"]
    assert record["evaluated"]


def test_the_cli_reads_a_request_file(tmp_path):
    """CLI: 行動要求の JSON を1件さばく。"""
    wiring_dir = tmp_path / "wiring"
    wiring_dir.mkdir()
    _wiring(wiring_dir)
    request_path = tmp_path / "request.json"
    request_path.write_text(
        json.dumps(_request(), ensure_ascii=False), encoding="utf-8"
    )
    record = decide_file(request_path, wiring_dir, allow_unapproved=True)
    assert record["decision"] == "許可"
