"""事実の抽出の保留用の正解(testdata/fact_gold/fact_gold_holdout_v1.json)のテスト。

第62回パートA(6件)・第64回パートA(13件に仕上げた)。保留用の正解は、設計を固めてから
**1回だけ**流すもので、結果を見てプロンプト・規則・正解のどれも直さない(P20・5.4節)。

| 確かめること | 根拠 |
| --- | --- |
| split が holdout で、出発点は別ファイルを指す | 第61回 Q2・第60回パートC1 |
| 13件そろって `status` が complete である | 第64回パートA1 |
| 評価の順が、round5 の6件(18→20→19)＋ round6 の7件である | 第61回 Q1・第64回パートA1 |
| 外した22件が記録されていて、35件を漏れなく分けている | 第62回/第64回パートA |
| 条文・出典が候補ファイル(round5・round6)と一字一句同じ | 10.5節 |
| 根拠の語句が条文本文に逐語で、値が条文の語のまま(例外は表にする) | パートB4・D44・FU1 |
| 全件が承認済みで、承認の日付が入っている | 第62回/第64回パートA |
| 既存の fact が、その時点の層3にある(値の追加も矛盾しない) | P42 |
| 新しい Action 7件が、各件の後で行為の台帳に足される | 第62回パートA4 |
| 第1要素で承認済みの Action(接続・持出し・アクセス・インストール)の定義が、その承認の文と同じ | 第63回 要判断1・第64回パートA2 |
| オラクル(正解どおりに入れたとき)の上限と、取りこぼしの中身 | 第64回パートA5 |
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
CANDIDATE_FILES = [
    ROOT / "testdata" / "candidates" / "candidates_round5.json",
    ROOT / "testdata" / "candidates" / "candidates_round6.json",
]
SEED_PATH = "docs/eval/fact_holdout_start_ledger_v017.json"

#: 評価に入れる13件の順。前半6件は round5(第61回 Q1＝はい。18→20→19 に入れ替えた並びの
#: うち include の件)、後半7件は round6 の候補ファイルの順(第64回パートA1)
EVAL_ORDER = [
    "ipa_secguide_v4_7_1_policy_unpublished",
    "ipa_secguide_v4_2_2_password_browser",
    "ipa_secguide_v4_2_1_4_4_lan_connect",
    "mhlw_r7dec_art43_1",
    "mhlw_r7dec_art47_1",
    "mhlw_r7dec_art45_1",
    "ipa_secguide_v4_5_6_mobile_lock",
    "ipa_secguide_v4_5_6_media_erase",
    "ipa_secguide_v4_6_2_2_usb_encrypt",
    "ipa_secguide_v4_6_8_device_auth",
    "ipa_secguide_v4_6_9_timeout",
    "ipa_secguide_v4_2_4_bulk_mail",
    "ipa_secguide_v4_6_2_2_nonstandard_app",
]

#: 値が条文の語のままでないもの(gold_id, 列, 値, 根拠の語句, 理由)
VALUE_NOT_VERBATIM = [
    (
        "ipa_secguide_v4_2_1_4_4_lan_connect",
        "device_management",
        "当社が管理するサーバー",
        "当社が管理するパソコン及びサーバー",
        "並列で共有された語の展開(D44)",
    ),
    (
        "ipa_secguide_v4_5_6_media_erase",
        "unneeded_data_erasure",
        "完全消去専用ツールで消去する",
        "完全消去専用ツールで消去",
        "条文は連用形「消去し」。状態の値として言い切りの形にした(第64回 一目確認)",
    ),
    (
        "ipa_secguide_v4_6_2_2_usb_encrypt",
        "has_pii",
        "含む",
        "個人情報",
        "既存の fact の値をそのまま再利用した(手順3a の突き合わせ先。初期登録の fact)",
    ),
]

#: 第1要素の正解で承認済みの Action の定義。保留用でもこの文を使う(第64回パートA2)
APPROVED_ACTION_DEFINITIONS = {
    "接続": "機器を他の機器やネットワークにつなぐこと",
    "持出し": "物を、決められた場所の外へ持って出ること",
    "アクセス": "ネットワーク上の場所に接続して開くこと",
    "インストール": "ソフトウェアを機器に組み込んで使える状態にすること",
}

#: 第64回の付録だけにある定義(第1要素に正解が無い、本当に新しい行為)
APPENDIX_ONLY_DEFINITIONS = {
    "支払": "金銭を相手に渡すこと。",
    "控除": "支払うべき金額の一部を差し引くこと。",
    "設置": "機器を特定の場所に据え付けて使用可能な状態にすること",
}


@pytest.fixture(scope="module")
def payload() -> dict:
    return json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def candidates() -> dict:
    merged: dict[str, dict] = {}
    for path in CANDIDATE_FILES:
        raw = json.loads(path.read_text(encoding="utf-8"))
        for cand in raw["candidates"]:
            merged[cand["candidate_id"]] = cand
    return merged


@pytest.fixture(scope="module")
def items() -> list[dict]:
    return load_items(HOLDOUT_PATH)


def _seeded_ledger() -> FactLedger:
    seed = load_start_seed(HOLDOUT_PATH)
    registry = Registry.load(ROOT / "registry" / "registry.json")
    ledger = FactLedger.from_json(seed["ledger_seed"])
    ledger.wiring = FactLedger.from_registry(registry).wiring
    ledger.wiring.tables = [dict(t) for t in seed["wiring_seed"]["tables"]]
    ledger.wiring.rows = [dict(r) for r in seed["wiring_seed"]["rows"]]
    ledger.wiring.action_ledger = [
        dict(a) for a in seed["wiring_seed"]["action_ledger"]
    ]
    return ledger


def test_the_holdout_file_is_marked_as_holdout_and_complete(payload):
    """保留用であること、出発点が別ファイルであること、13件そろったこと。"""
    meta = payload["_meta"]
    assert meta["split"] == "holdout"
    assert meta["ledger_seed_file"] == SEED_PATH
    assert meta["status"] == "complete"
    assert meta["completed"] == "2026-12-09"
    assert meta["new_actions"] == [
        "接続", "支払", "控除", "持出し", "アクセス", "設置", "インストール",
    ]


def test_the_thirteen_items_are_in_the_decided_order(payload):
    """評価の順は round5 の6件(18→20→19)の後に round6 の7件。"""
    assert [i["gold_id"] for i in payload["items"]] == EVAL_ORDER
    assert [i["order"] for i in payload["items"]] == list(range(1, 14))
    assert all(i["kind"] == "fact_gold" for i in payload["items"])
    assert all(i["split"] == "holdout" for i in payload["items"])
    # 前半は round5、後半は round6 から来ている
    files = [i["source"]["candidates"] for i in payload["items"]]
    assert files[:6] == ["testdata/candidates/candidates_round5.json"] * 6
    assert files[6:] == ["testdata/candidates/candidates_round6.json"] * 7


def test_the_twenty_two_excluded_items_are_recorded(payload, candidates):
    """外した22件は、理由つきで残す。候補35件を漏れなく分けている。"""
    kept = [i["gold_id"] for i in payload["items"]]
    dropped = [e["gold_id"] for e in payload["excluded"]]
    assert len(dropped) == 22
    assert len(set(kept) | set(dropped)) == 35
    assert set(kept) & set(dropped) == set()
    assert set(kept) | set(dropped) == set(candidates)
    assert all(e["reason"] for e in payload["excluded"])
    # round5 の14件は「許可の取得が主の規範」9件と「手続き的」5件
    round5 = [e for e in payload["excluded"] if "source" not in e]
    assert len(round5) == 14
    assert len([e for e in round5 if e["axis1"] == "エスカレーション基準"]) == 9
    assert len([e for e in round5 if e["axis2"] == "手続き的"]) == 5
    # round6 の8件は、行為が立たない条文(常時の設定の義務・定義)と手続き的
    round6 = [e for e in payload["excluded"] if "source" in e]
    assert len(round6) == 8
    assert len([e for e in round6 if e["axis2"] == "手続き的"]) == 2
    assert all(e["axis1"] == "ハード制約" for e in round6)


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
        for dropped in item["not_modeled"]:
            if not quote_in_clause(dropped["quote"], item["clause_text"]):
                problems.append((item["gold_id"], "not_modeled", dropped["quote"]))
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
    assert new == {"接続", "支払", "控除", "持出し", "アクセス", "設置", "インストール"}
    for item in payload["items"]:
        gold = item["action_gold"]
        if gold["is_new"]:
            assert gold["kind"] == "concrete"
            assert gold["parent"] is None
            assert gold["definition"]["text"]
        else:
            assert gold["definition"] is None
    # 同じ行為が2件以上に出るときは、2件目から既存になる(支払2件・持出し3件)
    for name, count in (("支払", 2), ("持出し", 3)):
        same = [i for i in payload["items"] if i["action"] == name]
        assert len(same) == count, name
        assert [i["action_gold"]["is_new"] for i in same] == [True] + [False] * (
            count - 1
        ), name


def test_actions_approved_for_element_one_keep_that_definition(payload):
    """第64回パートA2: 第1要素で承認済みの名前は、その承認の定義の文を使う。

    接続・持出し・アクセス・インストールは、付録の文と違ったので**承認が先の文**を使い、
    違いは報告した(第63回 要判断1 と同じ扱い)。設置だけが本当に新しい行為。
    """
    approved: dict[str, str] = {}
    for name in ("action_gold_holdout_v1.json", "action_gold_holdout_v2.json"):
        raw = json.loads(
            (ROOT / "testdata" / "action_gold" / name).read_text(encoding="utf-8")
        )
        for entry in raw["items"]:
            for gold in [entry.get("expected")] + list(
                entry.get("expected_alternatives") or []
            ):
                if not gold or not gold.get("definition"):
                    continue
                approved.setdefault(gold["normalized"], gold["definition"]["text"])
    for action, text in APPROVED_ACTION_DEFINITIONS.items():
        assert approved.get(action) == text, action
        item = next(
            i for i in payload["items"]
            if i["action"] == action and i["action_gold"]["is_new"]
        )
        assert item["action_gold"]["definition"]["text"] == text, action
    for action, text in APPENDIX_ONLY_DEFINITIONS.items():
        assert action not in approved, action
        item = next(
            i for i in payload["items"]
            if i["action"] == action and i["action_gold"]["is_new"]
        )
        assert item["action_gold"]["definition"]["text"] == text, action
    # 付録と違えたことは、ファイルの中に書いてある
    notes = " ".join(payload["_meta"]["notes"])
    assert "接続" in notes
    assert "持出し" in notes and "設置" in notes


def test_every_item_is_approved(payload):
    """全件が承認済みで、承認の日付が入っている。"""
    approved = payload["_meta"]["approved"]
    assert [a["at"] for a in approved] == ["2026-12-08", "2026-12-09"]
    assert all(a["by"] == "Kazuhiro" for a in approved)
    dates = [i["review"]["reviewed_at"] for i in payload["items"]]
    assert dates == ["2026-12-08"] * 6 + ["2026-12-09"] * 7
    assert all(i["review"]["approved_by"] == "Kazuhiro" for i in payload["items"])


def test_the_start_point_is_read_from_the_separate_file():
    """出発点は、開発用25件を足し終えた状態(層3 44件)から始まる。"""
    seed = load_start_seed(HOLDOUT_PATH)
    assert seed is not None
    assert seed["path"] == SEED_PATH
    assert len(seed["ledger_seed"]) == 44


def test_existing_facts_are_already_in_the_ledger_when_the_item_runs(items):
    """P42: 既存として書いた fact は、その件を流す時点で層3にある。"""
    ledger = _seeded_ledger()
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
    # 13件で層3は 44 → 70件になる(新しい列26件)
    assert len(ledger.entries) == 70


def test_a_new_action_is_added_to_the_action_ledger_after_its_item(items):
    """第62回パートA4: `is_new` の Action は、その件の後で行為の台帳に足される。"""
    ledger = _seeded_ledger()
    before = {a["name"] for a in ledger.wiring.action_ledger}
    assert before == {"送信"}

    for item in items:
        teach(ledger, item["gold"])
    after = {a["name"] for a in ledger.wiring.action_ledger}
    assert after - before == {
        "接続", "支払", "控除", "持出し", "アクセス", "設置", "インストール",
    }
    for name, text in {**APPROVED_ACTION_DEFINITIONS, **APPENDIX_ONLY_DEFINITIONS}.items():
        entry = next(a for a in ledger.wiring.action_ledger if a["name"] == name)
        assert entry["definition"] == text, name
        assert entry["kind"] == "concrete"
        assert entry["parent"] is None
        assert entry["approved_by"] == "Kazuhiro"
    # 2件目以降の「支払」「持出し」で二重に足さない
    for name in ("支払", "持出し"):
        assert sum(1 for a in ledger.wiring.action_ledger if a["name"] == name) == 1


def test_the_oracle_shows_the_ceiling_of_the_thirteen_items():
    """第64回パートA5: 正解どおりに入れたときの上限と、取りこぼしの中身。

    13件すべてが「正しい＋提案で救える」に入る(正しい4＋提案で救える9)。届かない14件は
    どれも**手順3a の寄せ先の外**にある既存の fact で、P37 改訂【v0.13】が寄せ先を
    「同じ行為の決定表が使っている fact」に限っているため、新しい行為(持出し・アクセス・
    設置・インストール)では1件も寄せられない。手順3b の提案が14件すべてを当てている。
    """
    out = run(
        registry_path=ROOT / "registry" / "registry.json",
        gold_file=HOLDOUT_PATH,
        use_oracle=True,
        verbose=False,
    )
    summary = out["summary"]
    assert summary["items"] == 13
    assert summary["slipped"] == 0  # 合格の条件(P40)
    assert summary["slipped_strict"] == 0
    assert summary["correct"] == 4
    assert summary["correct_or_rescuable"] == 13
    assert summary["matched_values"] == 34
    assert summary["gold_values"] == 48
    assert summary["errors_by_kind"]["reuse_missed"] == 14
    for kind in ("condition_added", "condition_dropped", "wrong_reuse", "value_mistaken",
                 "notation_differs", "grouping_differs"):
        assert summary["errors_by_kind"][kind] == 0, kind
    assert summary["suggestion_hits"] == 14
    assert summary["suggestion_false_alarms"] == 0
    assert summary["primitive_matches"] == summary["primitive_total"] == 26
    assert out["_meta"]["ledger_source"] == f"seed: {SEED_PATH}"

    missed = [
        (item["order"], err["value"], err["gold_fact"])
        for item in out["items"]
        for err in (item.get("errors") or [])
        if err["kind"] == "reuse_missed"
    ]
    assert missed == [
        (1, "サービス", "usage_target"),
        (2, "ブラウザ", "storage_medium"),
        (5, "全額", "payment_amount"),
        (7, "スマートフォン", "storage_medium"),
        (7, "タブレット", "storage_medium"),
        (8, "暗号化する", "encryption_status"),
        (9, "重要情報", "information_classification"),
        (9, "含む", "has_pii"),
        (10, "社外秘", "information_classification"),
        (10, "極秘", "information_classification"),
        (10, "端末の識別による認証", "authentication_method"),
        (11, "社外秘", "information_classification"),
        (11, "極秘", "information_classification"),
        (12, "同報メール", "send_target"),
    ]
    # 正しい4件のうち3件で fact_possible_duplicate が立つ(寄せ先の確認。Q1 の型ではない)
    assert summary["false_alarm_items"] == 3
    assert summary["false_alarm_gates"] == {"fact_possible_duplicate": 3}
