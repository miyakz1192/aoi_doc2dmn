"""事実の抽出の保留用の正解(testdata/fact_gold/fact_gold_holdout_v1.json)のテスト。

第62回パートA。保留用の正解は、設計を固めてから**1回だけ**流すもので、結果を見て
プロンプト・規則・正解のどれも直さない(P20・5.4節)。

| 確かめること | 根拠 |
| --- | --- |
| split が holdout で、出発点は別ファイルを指す | 第61回 Q2・第60回パートC1 |
| 評価に入れる6件の順が 18→20→19 の並びである | 第61回 Q1 |
| 外した14件が記録されていて、20件を漏れなく分けている | 第62回パートA3 |
| 条文・出典が候補ファイル(round5)と一字一句同じ | 10.5節 |
| 根拠の語句が条文本文に逐語で、値が条文の語のまま(例外は表にする) | パートB4・D44・FU1 |
| 全件が承認済みで、承認の日付が入っている | 第62回パートA2 |
| 既存の fact が、その時点の層3にある(値の追加も矛盾しない) | P42 |
| 新しい Action(接続・支払・控除)が、各件の後で行為の台帳に足される | パートA4 |
| 「接続」の定義が、第1要素の保留用の正解で承認済みの文と同じ | パートA4・要判断1 |
| オラクル(正解どおりに入れたとき)の上限と、取りこぼしの中身 | パートA5 |
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.stage3_frontstage.fact_extractor import (  # noqa: E402
    normalize_value,
    quote_in_clause,
)
from src.stage3_frontstage.fact_gold import (  # noqa: E402
    load_items,
    load_start_seed,
)
from src.stage3_frontstage.fact_ledger import FactLedger  # noqa: E402
from src.stage3_frontstage.run_fact_eval import run, teach  # noqa: E402
from src.stage3_generate.registry import Registry  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT_PATH = ROOT / "testdata" / "fact_gold" / "fact_gold_holdout_v1.json"
CANDIDATES_PATH = ROOT / "testdata" / "candidates" / "candidates_round5.json"
SEED_PATH = "docs/eval/fact_holdout_start_ledger_v017.json"

#: 評価に入れる6件の順(第61回 Q1＝はい。18→20→19 に入れ替えた並びのうち include の件)
EVAL_ORDER = [
    "ipa_secguide_v4_7_1_policy_unpublished",
    "ipa_secguide_v4_2_2_password_browser",
    "ipa_secguide_v4_2_1_4_4_lan_connect",
    "mhlw_r7dec_art43_1",
    "mhlw_r7dec_art47_1",
    "mhlw_r7dec_art45_1",
]

#: 値が条文の語のままでないもの(D44 が許す、並列で共有された語の展開。FU1)
VALUE_NOT_VERBATIM = [
    (
        "ipa_secguide_v4_2_1_4_4_lan_connect",
        "device_management",
        "当社が管理するサーバー",
        "当社が管理するパソコン及びサーバー",
        "並列で共有された語の展開(D44)",
    ),
]

#: 第1要素の保留用の正解で承認済みの「接続」の定義(2026-11-22)
APPROVED_CONNECT_DEFINITION = "機器を他の機器やネットワークにつなぐこと"


@pytest.fixture(scope="module")
def payload() -> dict:
    return json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def candidates() -> dict:
    raw = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8"))
    return {c["candidate_id"]: c for c in raw["candidates"]}


@pytest.fixture(scope="module")
def items() -> list[dict]:
    return load_items(HOLDOUT_PATH)


def test_the_holdout_file_is_marked_as_holdout_and_still_partial(payload):
    """保留用であること、出発点が別ファイルであること、まだ途中であること。"""
    meta = payload["_meta"]
    assert meta["split"] == "holdout"
    assert meta["ledger_seed_file"] == SEED_PATH
    # 6件では、すり抜け0件がたまたまかどうかを見分けられない(2026-12-08 の判断)
    assert meta["status"] == "partial"
    assert meta["new_actions"] == ["接続", "支払", "控除"]


def test_the_six_items_are_in_the_decided_order(payload):
    """第61回 Q1: 評価の順は候補ファイルの順のうち 18→20→19 に入れ替えたもの。"""
    assert [i["gold_id"] for i in payload["items"]] == EVAL_ORDER
    assert [i["order"] for i in payload["items"]] == [1, 2, 3, 4, 5, 6]
    assert all(i["kind"] == "fact_gold" for i in payload["items"])
    assert all(i["split"] == "holdout" for i in payload["items"])


def test_the_fourteen_excluded_items_are_recorded(payload, candidates):
    """外した14件は、理由つきで残す。20件を漏れなく分けている。"""
    kept = [i["gold_id"] for i in payload["items"]]
    dropped = [e["gold_id"] for e in payload["excluded"]]
    assert len(dropped) == 14
    assert len(set(kept) | set(dropped)) == 20
    assert set(kept) & set(dropped) == set()
    assert set(kept) | set(dropped) == set(candidates)
    # 外した理由は2つの型に分かれる(許可の取得が主の規範／出来事をきっかけにする)
    escalation = [e for e in payload["excluded"] if e["axis1"] == "エスカレーション基準"]
    procedural = [e for e in payload["excluded"] if e["axis2"] == "手続き的"]
    assert len(escalation) == 9
    assert len(procedural) == 5
    assert all(e["reason"] for e in payload["excluded"])


def test_the_clause_text_and_source_match_the_candidates_file(payload, candidates):
    """条文の本文と出典は、候補ファイルから一字一句写したものである。"""
    for item in payload["items"]:
        cand = candidates[item["gold_id"]]
        assert item["clause_text"] == cand["text_raw"], item["gold_id"]
        assert item["source"]["locator"] == cand["source"]["locator"]
        assert item["source"]["url"] == cand["source"]["url"]
        assert item["clause_ref"] == (
            f"{cand['source']['name']} {cand['source']['section']}"
        )
        # 候補の分類(軸1・軸2)も写してある
        assert item["axis1"] and item["axis2"]


def test_every_quote_is_verbatim_in_the_clause(payload):
    """根拠の語句は条文本文に逐語である(手順2。`context` を持つ件は無い)。"""
    assert all(item.get("context") is None for item in payload["items"])
    problems = []
    for item in payload["items"]:
        for fact in item["facts"]:
            for value in fact["values"]:
                if not quote_in_clause(value["quote"], item["clause_text"]):
                    problems.append((item["gold_id"], fact["variable"], value["quote"]))
    assert problems == []


def test_values_are_written_as_the_clause_writes_them(payload):
    """値は条文の語のまま書く(10.5節)。例外は表にして理由を書く(D44・FU1)。"""
    allowed = {(gid, var, val) for gid, var, val, _, _ in VALUE_NOT_VERBATIM}
    problems = []
    for item in payload["items"]:
        clause = normalize_value(item["clause_text"])[0]
        for fact in item["facts"]:
            for value in fact["values"]:
                if normalize_value(value["value"])[0] in clause:
                    continue
                key = (item["gold_id"], fact["variable"], value["value"])
                if key not in allowed:
                    problems.append(key)
    assert problems == []
    # 例外の表そのものも、根拠の語句が条文に逐語であることを確かめる
    by_id = {i["gold_id"]: i for i in payload["items"]}
    for gid, _var, _val, quote, _why in VALUE_NOT_VERBATIM:
        assert quote_in_clause(quote, by_id[gid]["clause_text"])


def test_the_action_surface_is_in_the_clause_and_has_no_modality(payload):
    """Action の surface は条文に逐語で出ていて、様相を含まない(D71)。"""
    for item in payload["items"]:
        gold = item["action_gold"]
        assert gold["surface"] == item["action_surface"]
        assert gold["surface"] in item["clause_text"], item["gold_id"]
        assert gold["normalized"] == item["action"]
        for modality in ("してはならない", "しないこと", "禁止", "努め", "速やかに"):
            assert modality not in gold["surface"], (item["gold_id"], modality)


def test_a_new_action_carries_a_definition_and_an_existing_one_does_not(payload):
    """新しい Action は定義を持ち、既存の Action は持たない。"""
    new = {i["action"] for i in payload["items"] if i["action_gold"]["is_new"]}
    assert new == {"接続", "支払", "控除"}
    for item in payload["items"]:
        gold = item["action_gold"]
        if gold["is_new"]:
            assert gold["kind"] == "concrete"
            assert gold["parent"] is None
            assert gold["definition"]["text"]
        else:
            assert gold["definition"] is None
    # 同じ行為が2件に出るときは、2件目が既存になっている(支払)
    pay = [i for i in payload["items"] if i["action"] == "支払"]
    assert [i["action_gold"]["is_new"] for i in pay] == [True, False]


def test_the_connect_action_keeps_the_definition_approved_for_element_one(payload):
    """パートA4: 「接続」は第1要素の保留用の正解で承認済み(2026-11-22)。

    付録の文（「機器を通信ネットワークにつなぐこと。」）と違ったので、**承認が先の文**を
    使い、どちらを採るかは要判断として報告した（第63回 要判断1）。
    """
    approved = json.loads(
        (ROOT / "testdata" / "action_gold" / "action_gold_holdout_v2.json").read_text(
            encoding="utf-8"
        )
    )
    first = {
        i["clause_id"]: i["expected"]
        for i in approved["items"]
        if i["expected"]["normalized"] == "接続"
    }
    assert first, "第1要素の正解に「接続」が無い"
    text = next(iter(first.values()))["definition"]["text"]
    assert text == APPROVED_CONNECT_DEFINITION
    connect = next(i for i in payload["items"] if i["action"] == "接続")
    assert connect["action_gold"]["definition"]["text"] == APPROVED_CONNECT_DEFINITION
    assert connect["action_gold"]["kind"] == next(iter(first.values()))["kind"]
    assert connect["action_gold"]["parent"] == next(iter(first.values()))["parent"]
    # 付録と違えたことは、ファイルの中に書いてある
    assert any("接続" in n for n in payload["_meta"]["notes"])


def test_every_item_is_approved(payload):
    """全件が承認済みで、承認の日付が入っている。"""
    assert payload["_meta"]["approved"]["by"] == "Kazuhiro"
    assert payload["_meta"]["approved"]["at"] == "2026-12-08"
    for item in payload["items"]:
        assert item["review"]["approved_by"] == "Kazuhiro", item["gold_id"]
        assert item["review"]["reviewed_at"] == "2026-12-08", item["gold_id"]


def test_the_start_point_is_read_from_the_separate_file():
    """出発点は、開発用25件を足し終えた状態(層3 44件)から始まる。"""
    seed = load_start_seed(HOLDOUT_PATH)
    assert seed is not None
    assert seed["path"] == SEED_PATH
    assert len(seed["ledger_seed"]) == 44


def test_existing_facts_are_already_in_the_ledger_when_the_item_runs(items):
    """P42: 既存として書いた fact は、その件を流す時点で層3にある。"""
    seed = load_start_seed(HOLDOUT_PATH)
    ledger = FactLedger.from_json(seed["ledger_seed"])
    registry = Registry.load(ROOT / "registry" / "registry.json")
    ledger.wiring = FactLedger.from_registry(registry).wiring
    ledger.wiring.tables = [dict(t) for t in seed["wiring_seed"]["tables"]]
    ledger.wiring.rows = [dict(r) for r in seed["wiring_seed"]["rows"]]

    problems = []
    for item in items:
        entry = item["gold"]["fact_gold"]
        for fact in entry["facts"]:
            if fact["status"] != "existing":
                continue
            found = ledger.find(fact["variable"])
            if found is None:
                problems.append((entry["gold_id"], fact["variable"], "層3に無い"))
                continue
            for value in fact["values"]:
                have = value["value"] in found.possible_values
                if value.get("is_addition") and have:
                    problems.append(
                        (entry["gold_id"], fact["variable"], f"{value['value']} はもうある")
                    )
                if not value.get("is_addition") and not have:
                    problems.append(
                        (entry["gold_id"], fact["variable"], f"{value['value']} が無い")
                    )
        teach(ledger, item["gold"])
    assert problems == []
    # 6件で層3は 44 → 59件になる(新しい列15件)
    assert len(ledger.entries) == 59


def test_a_new_action_is_added_to_the_action_ledger_after_its_item(items):
    """パートA4: `is_new` の Action は、その件の後で行為の台帳に足される。"""
    seed = load_start_seed(HOLDOUT_PATH)
    registry = Registry.load(ROOT / "registry" / "registry.json")
    ledger = FactLedger.from_json(seed["ledger_seed"])
    ledger.wiring = FactLedger.from_registry(registry).wiring
    ledger.wiring.action_ledger = [
        dict(a) for a in seed["wiring_seed"]["action_ledger"]
    ]
    before = {a["name"] for a in ledger.wiring.action_ledger}
    assert "接続" not in before

    for item in items:
        teach(ledger, item["gold"])
    after = {a["name"] for a in ledger.wiring.action_ledger}
    assert after - before == {"接続", "支払", "控除"}
    connect = next(a for a in ledger.wiring.action_ledger if a["name"] == "接続")
    assert connect["definition"] == APPROVED_CONNECT_DEFINITION
    assert connect["kind"] == "concrete"
    assert connect["parent"] is None
    assert connect["approved_by"] == "Kazuhiro"
    # 2件目の「支払」で二重に足さない
    assert sum(1 for a in ledger.wiring.action_ledger if a["name"] == "支払") == 1


def test_the_oracle_shows_the_ceiling_of_the_six_items():
    """パートA5: 正解どおりに入れたときの上限と、取りこぼしの中身。

    6件すべてが「正しい＋提案で救える」に入る（正しい3＋提案で救える3）。
    届かない3件はどれも**既存の列への値の追加**で、手順3a は値が
    `possible_values` と完全一致しないと寄せられない（P37・P43 と同じ型）。
    """
    out = run(
        registry_path=ROOT / "registry" / "registry.json",
        gold_file=HOLDOUT_PATH,
        use_oracle=True,
        verbose=False,
    )
    summary = out["summary"]
    assert summary["items"] == 6
    assert summary["slipped"] == 0  # 合格の条件(P40)
    assert summary["correct"] == 3
    assert summary["correct_or_rescuable"] == 6
    assert summary["matched_values"] == 20
    assert summary["gold_values"] == 23
    assert summary["errors_by_kind"]["reuse_missed"] == 3
    for kind in ("condition_added", "condition_dropped", "wrong_reuse", "value_mistaken",
                 "notation_differs", "grouping_differs"):
        assert summary["errors_by_kind"][kind] == 0, kind
    # 届かない3件は、どれも既存の列への値の追加で、手順3b が正解の列を当てている
    missed = [
        (item["gold_id"], err["value"], err["gold_fact"])
        for item in out["items"]
        for err in (item.get("errors") or [])
        if err["kind"] == "reuse_missed"
    ]
    assert missed == [
        ("ipa_secguide_v4_7_1_policy_unpublished", "サービス", "usage_target"),
        ("ipa_secguide_v4_2_2_password_browser", "ブラウザ", "storage_medium"),
        ("mhlw_r7dec_art47_1", "全額", "payment_amount"),
    ]
    assert summary["suggestion_hits"] == 3
    assert summary["suggestion_false_alarms"] == 0
    assert out["_meta"]["ledger_source"] == f"seed: {SEED_PATH}"
