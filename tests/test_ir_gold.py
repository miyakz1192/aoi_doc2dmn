"""正解IR(testdata/ir_gold/)のテスト。

第21回 HANDOFF パートB。`src/stage3_generate/run_ir_gold.py` が行う確認を pytest から
かけ、正解IR の下書きが壊れたら気付けるようにする。

| 確かめること | 根拠 |
| --- | --- |
| manifest の順に全件が C1〜C11 を通り、シナリオがすべて一致する | 設計書6.2・D43 |
| 評価が `registry/` を書き換えない(メモリ上と一時ディレクトリだけで行う) | D43 |
| ファイルのキーが揃い、承認者がすべて None である | 設計書6.2・HANDOFF 3.4節 |
| 表しきれなかった条文が記録されている | 設計書6章冒頭 |

`review.status` は下書き(`draft`)である。Kazuhiro さんが承認して `approved` にしたものだけが
正解になる(設計書6.2 手順5)ので、このテストは status が draft であることまでしか言わない。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.stage3_generate.ir_schema import (  # noqa: E402
    OTHER_VALUE,
    PassthroughFact,
    clause_ir_from_json,
)
from src.stage3_generate.run_ir_gold import (  # noqa: E402
    REQUIRED_KEYS,
    _check_envelope,
    _default_row_outputs,
    _falls_to_default_row,
    _passthrough_facts_in_tables,
    load_manifest,
    run_all,
)
from src.stage3_generate.registry import Registry  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLD_DIR = REPO_ROOT / "testdata" / "ir_gold"
REGISTRY_PATH = REPO_ROOT / "registry" / "registry.json"
DMN_DIR = REPO_ROOT / "registry" / "dmn"


@pytest.fixture(scope="module")
def gold_results():
    """manifest の順に全件を通した結果(モジュール内で1回だけ流す)。"""
    return run_all(GOLD_DIR, REGISTRY_PATH, DMN_DIR, verbose=False)


def _gold_files() -> list[Path]:
    return [GOLD_DIR / entry["file"] for entry in load_manifest(GOLD_DIR)]


# 正解IR ではないファイル(manifest と、評価で使う Action 台帳の階層。D73)
NOT_GOLD_FILES = {"manifest.json", "action_ledger.json"}


def test_manifest_lists_every_gold_file():
    """manifest に載っていない正解IR のファイルが取り残されていないこと。"""
    listed = {p.name for p in _gold_files()}
    on_disk = {
        p.name for p in GOLD_DIR.glob("*.json") if p.name not in NOT_GOLD_FILES
    }
    assert listed == on_disk


def test_action_ledger_declares_the_hierarchy_used_by_the_evaluation():
    """評価で使う Action 台帳が、段と親と承認を持つこと(D73・タスクA2)。"""
    from src.stage3_generate.run_ir_gold import load_action_ledger

    entries = load_action_ledger(GOLD_DIR)
    by_name = {e["name"]: e for e in entries}
    # v1.11 の名前(D82)。外部送信とデータ送信は「送信」にまとめ、共有を足した
    assert by_name["提供"]["kind"] == "abstract"
    for child in ("送信", "伝達", "共有"):
        assert by_name[child]["kind"] == "concrete"
        assert by_name[child]["parent"] == "提供"
    for entry in entries:
        # 親子関係は人が承認する(D60)。定義は案のまま(P18)
        assert entry["name_status"] == "approved"
        assert entry["approved_by"] == "Kazuhiro"
        assert entry["definition_status"] == "provisional"
    # 正解IR が使う Action はすべて台帳にある
    actions = {json.loads(p.read_text(encoding="utf-8"))["ir"]["action"]["normalized"]
               for p in _gold_files()}
    assert actions <= set(by_name)


def test_golden_path_is_first():
    """ゴールデンパスを先頭に置く(設計書6.1)。"""
    assert load_manifest(GOLD_DIR)[0]["gold_id"] == "ipa_secguide_v4_6_7_1"


def test_every_gold_ir_passes(gold_results):
    """全件が C1〜C11 を通り、シナリオもすべて一致する。"""
    failed = {r.gold_id: r.problems for r in gold_results if not r.ok}
    assert not failed, failed
    assert len(gold_results) == 5


def test_every_scenario_matches(gold_results):
    """シナリオの合計が全件一致する(既定の行に落ちる場合を含む)。"""
    total = sum(r.scenarios_total for r in gold_results)
    ok = sum(r.scenarios_ok for r in gold_results)
    assert total == ok
    assert total >= len(gold_results), "各正解IR に1件以上のシナリオがある"


def test_gates_are_raised_because_nothing_is_approved(gold_results):
    """承認前なので、全件で少なくとも Action のゲートが立つ(これが正しい状態)。

    新しい fact・値・中間判定の出力値を持たない条文(第14条。既存の fact を
    再利用するだけ)では `new_fact_unapproved` は立たない。
    """
    for result in gold_results:
        assert "new_action_unapproved" in result.gates, result.gold_id
    with_new_vocabulary = [
        r for r in gold_results if "new_fact_unapproved" in r.gates
    ]
    assert len(with_new_vocabulary) == 4, "新しい語彙を持つのは4件"


def test_evidence_has_no_unsupported_item(gold_results):
    """D44・D47: evidence の根拠が「逐語」か「正規化」か「既定の行」で、根拠なしが無い。"""
    for result in gold_results:
        assert result.evidence_basis["none"] == 0, result.gold_id
        assert result.evidence_basis["verbatim"] > 0, result.gold_id


def test_every_gold_ir_has_an_escalation_scenario(gold_results):
    """D46: 知らない値が人の確認に回るシナリオが全件にある(envelope の確認の裏取り)。"""
    for result in gold_results:
        assert result.scenarios_total >= 4, result.gold_id


def test_running_the_gold_irs_does_not_touch_the_registry(gold_results):
    """D43: 評価は registry/ に反映しない。"""
    before = REGISTRY_PATH.read_bytes()
    run_all(GOLD_DIR, REGISTRY_PATH, DMN_DIR, verbose=False)
    assert REGISTRY_PATH.read_bytes() == before
    assert (DMN_DIR / "aoi_transmission.dmn").read_text(encoding="utf-8").count(
        "id_r_art14"
    ) == 0, "第14条の行が永続台帳の DMN に書き込まれていないこと"


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_gold_file_shape(path):
    """設計書6.2「正解 IR のファイル」のキーが揃い、承認が review に記録されている。

    D53: 正解IR の承認と、語彙(Action・fact・値)の承認は別物である。承認は
    `review.status` 側に記録し、IR の中の `approved_by` は None のまま残す。
    `human_review_status` は前段の出力のレビュー状態を表す欄なので pending のまま。
    """
    gold = json.loads(path.read_text(encoding="utf-8"))
    for key in REQUIRED_KEYS:
        assert key in gold, key
    assert gold["gold_id"] == path.stem
    review = gold["review"]
    assert review["status"] == "approved"
    assert review["reviewed_by"] == "Kazuhiro"
    # 初回の承認は 2026-11-02。あとで本体を直して承認を記録し直したものは、
    # その日付が review.history に残っている(D53・D71)
    reviewed_at = review["reviewed_at"]
    if reviewed_at != "2026-11-02":
        assert any(
            entry.get("at") == reviewed_at and entry.get("approved_by") == "Kazuhiro"
            for entry in review.get("history", [])
        ), (path.stem, reviewed_at)
    assert review["decisions"], "レビューの判断点の結果を書く(D53)"
    assert review["notes"], "レビューで見てほしい点を書く"
    # 語彙の承認者はすべて None のまま(D53)
    ir = clause_ir_from_json(gold["ir"])
    assert ir.action.approved_by is None
    assert all(f.approved_by is None for f in ir.facts.new_facts)
    assert ir.human_review_status == "pending"


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_passthrough_facts_have_an_other_value_note(path):
    """D55・D62: 区分の値の fact は「その他」が指す状態の注記を持つ。

    注記を持つのは `PassthroughFact` だけである(比較の fact は型の上で欄を
    持たない)。
    """
    gold = json.loads(path.read_text(encoding="utf-8"))
    ir = clause_ir_from_json(gold["ir"])
    for fact in ir.facts.new_facts:
        if isinstance(fact, PassthroughFact):
            assert fact.other_value_note, fact.variable
        else:
            assert not hasattr(fact, "other_value_note"), fact.variable


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_other_value_scenario_exists_for_every_passthrough_fact(path):
    """D63: 「その他」が既定の行に落ちるシナリオを fact ごとに1件以上持つ。

    other_value_note(D55)が指す状態を fact ごとに確かめる手段がほかにない。
    条文単位の要求では、passthrough の fact が3つある条文で1つ分しか無くても
    通っていた(第26回の穴3)。
    """
    gold = json.loads(path.read_text(encoding="utf-8"))
    ir = clause_ir_from_json(gold["ir"])
    registry = Registry.load(REGISTRY_PATH)
    default_outputs = _default_row_outputs(ir)
    for variable in _passthrough_facts_in_tables(ir, registry):
        assert any(
            (s.get("facts") or {}).get(variable) == OTHER_VALUE
            and _falls_to_default_row(s, default_outputs)
            for s in gold["scenarios"]
        ), variable


def test_the_d63_check_catches_a_missing_other_value_scenario():
    """D63 の確認そのものの失敗テスト(fact 1つ分のシナリオを外すと落ちる)。

    条文単位の要求だったときは、ゴールデンパスから「その他」のシナリオを2件
    外しても通っていた。
    """
    path = GOLD_DIR / "ipa_secguide_v4_6_7_1.json"
    gold = json.loads(path.read_text(encoding="utf-8"))
    ir = clause_ir_from_json(gold["ir"])
    registry = Registry.load(REGISTRY_PATH)
    facts = _passthrough_facts_in_tables(ir, registry)
    assert len(facts) == 3

    gold["scenarios"] = [
        s
        for s in gold["scenarios"]
        if (s.get("facts") or {}).get("target_environment") != OTHER_VALUE
    ]
    problems = _check_envelope(gold, ir, passthrough_facts=facts)
    assert any(
        "target_environment" in p and "D63" in p for p in problems
    ), problems
    # 残りの2件は足りているので、その分は報告されない
    assert not any("operator_role" in p and "D63" in p for p in problems), problems


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_values_use_halfwidth_digits(path):
    """D56: 実行時に文字列一致で引かれる値に全角数字がない。"""
    from src.stage3_generate.run_ir_gold import _check_halfwidth_digits

    gold = json.loads(path.read_text(encoding="utf-8"))
    assert _check_halfwidth_digits(gold, clause_ir_from_json(gold["ir"])) == []


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_evidence_covers_every_possible_value(path):
    """evidence に、new_facts の各値と各行の根拠が書かれている(設計書6.2)。"""
    gold = json.loads(path.read_text(encoding="utf-8"))
    ir = clause_ir_from_json(gold["ir"])
    evidence = gold["evidence"]

    documented = {(e["fact"], e["value"]) for e in evidence.get("possible_values", [])}
    for fact in ir.facts.new_facts:
        # 比較型の値はプリミティブの定義から導くので、条文側の根拠は要らない(D62)
        if not isinstance(fact, PassthroughFact):
            continue
        for value in fact.possible_values:
            assert (fact.variable, value) in documented, (fact.variable, value)

    rows = {e["row_id"] for e in evidence.get("rule_rows", [])}
    for row in ir.rule_row_additions:
        assert row.row_id in rows, row.row_id
    for table in ir.new_decision_tables:
        for row in table.rule_rows:
            assert row.row_id in rows, row.row_id

    for change in ir.level_determination.intermediate:
        for name, additions in change.new_output_values.items():
            documented_outputs = {
                (e["output"], e["value"]) for e in evidence.get("new_output_values", [])
            }
            for addition in additions:
                assert (name, addition.value) in documented_outputs

    assert evidence["action_surface"]["value"] == ir.action.surface


@pytest.mark.parametrize("path", _gold_files(), ids=lambda p: p.stem)
def test_action_surface_is_verbatim_and_free_of_modality(path):
    """D71: action.surface は条文の部分文字列で、規範の様相を含まない。

    様相(してはならない・しないこと・禁止する、「させない」の「ない」)は決定表の
    結論の側の情報である。第29回で5件中4件の surface を直した。「させ」は使役で
    様相ではないので残す(前段設計書6.1節)。
    """
    from src.stage3_frontstage.modality import check_surface  # noqa: PLC0415

    gold = json.loads(path.read_text(encoding="utf-8"))
    surface = gold["ir"]["action"]["surface"]
    check = check_surface(surface, gold["ir"]["clause_text"])
    assert check.ok, (path.stem, surface, check.reasons())
    # evidence も同じ語句で、逐語として記録されている
    evidence = gold["evidence"]["action_surface"]
    assert evidence["value"] == surface
    assert evidence["quote"] == surface
    assert evidence["basis"] == "verbatim"


def test_not_expressible_clauses_are_recorded():
    """型で表しきれなかった条文が、理由とともに記録されている(設計書6章冒頭)。"""
    manifest = json.loads((GOLD_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["not_expressible"], "表しきれなかった条文の一覧"
    note = (GOLD_DIR / "NOT_EXPRESSIBLE.md").read_text(encoding="utf-8")
    for entry in manifest["not_expressible"]:
        assert entry["clause_id"] in note
        assert entry["reason"]


def test_axis_labels_come_from_the_testdata_oracle():
    """設計書6.2: 軸1・軸2は testdata の正解ラベル(oracle)を使う。

    testdata にある条文(4件)について、正解IR のラベルが oracle と一致することを
    確かめる。あおいの第14条は testdata に無いので、出典の資料のラベルを使っている
    (`source.testdata` が null)。
    """
    clauses = json.loads(
        (REPO_ROOT / "testdata" / "clauses" / "clauses_v1.json").read_text(
            encoding="utf-8"
        )
    )["clauses"]
    oracle = {c["clause_id"]: c for c in clauses}

    checked = 0
    for path in _gold_files():
        gold = json.loads(path.read_text(encoding="utf-8"))
        clause = oracle.get(gold["gold_id"])
        if clause is None:
            assert gold["source"]["testdata"] is None, gold["gold_id"]
            continue
        checked += 1
        assert gold["ir"]["axis1_result"]["label"] == clause["oracle"]["axis1"]
        assert gold["ir"]["axis2_result"]["label"] == clause["oracle"]["axis2"]
        assert clause["oracle"]["cell_id"] == "hard_declarative"
        # 条文本文も testdata の text_raw と一致する(②の分類器が受け取るのと同じテキスト)
        assert gold["ir"]["clause_text"] == clause["text_raw"]
        assert gold["source"]["text_variant"] == "text_raw"
    assert checked == 4, "testdata 由来の正解IR は4件"


def test_article14_quote_matches_the_committed_fixture():
    """第14条の条文本文が、コミットした出典のファイルと逐語で一致する(A6)。

    `reference/` はリポジトリに入っていないので、条文本文と出典だけを
    `tests/fixtures/article14_clause.json` に写してコミットした(D42 と同じ扱い)。
    オラクル(あおいの既存実装が期待する IR の中身)は写していない。
    """
    fixture = json.loads(
        (REPO_ROOT / "tests" / "fixtures" / "article14_clause.json").read_text(
            encoding="utf-8"
        )
    )
    gold = json.loads(
        (GOLD_DIR / "aoi_johokanri_art14.json").read_text(encoding="utf-8")
    )
    assert gold["ir"]["clause_text"] == fixture["clause_text"]
    assert gold["ir"]["clause_ref"] == fixture["clause_ref"]
    assert gold["ir"]["actor"] == fixture["actor"]
    # オラクルは写していない(正解IR を独立に作る建前と混ざらないようにする)
    assert "oracle" not in fixture
    # 引用の出典がファイル名で辿れる
    assert any("article14_clause.json" in q for q in gold["source"]["quoted_from"])


def test_article14_does_not_touch_the_shared_intermediate_decision():
    """D49: 1条文だけの基準のために、共有の中間判定を変えない。

    第22回は本人確認判定に新しい確認レベルを足していたが、それを参照する送信可否判定に
    受け止める行が無く、外部送信が実行時に失敗した(C12 が止める形)。作り直した IR は
    生年月日・連絡先を直接の入力列にしている。
    """
    gold = json.loads(
        (GOLD_DIR / "aoi_johokanri_art14.json").read_text(encoding="utf-8")
    )
    ir = clause_ir_from_json(gold["ir"])
    assert ir.rule_row_additions == []
    assert ir.level_determination.intermediate == []
    assert ir.new_decision_tables[0].input_columns == ["birth_match", "phone_match"]
    assert ir.review_gates.gate_names() == ["new_action_unapproved"]


def test_gold_irs_do_not_carry_the_action_parent(): 
    """D78: 正解IR に action.parent が無いこと。

    親子関係を IR と台帳の2か所に持つと、どちらが規範かが決まらない。実際に
    `aoi_johokanri_art14`(情報開示)と `mhlw_r7dec_art11_1`(会社資源利用)が台帳の
    親と食い違っていた(第32回 6.8節)。
    """
    for path in _gold_files():
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert "parent" not in payload["ir"]["action"], path.name


def test_the_two_revised_gold_irs_record_the_removal_in_their_history():
    """D78: parent を消した2件は、消した値と再承認を履歴に残し approved のまま。"""
    expected = {
        "aoi_johokanri_art14": "情報開示",
        "mhlw_r7dec_art11_1": "会社資源利用",
    }
    for gold_id, removed in expected.items():
        payload = json.loads((GOLD_DIR / f"{gold_id}.json").read_text(encoding="utf-8"))
        review = payload["review"]
        assert review["status"] == "approved"
        entries = [h for h in review["history"] if h["change"] == "action_parent_removed"]
        assert len(entries) == 1, gold_id
        entry = entries[0]
        assert entry["before"]["parent"] == removed
        assert entry["fields"] == ["ir.action.parent"]
        assert entry["reason"] == "D78"
        assert entry["approved_by"] == "Kazuhiro"
        assert entry["at"] == "2026-11-11"


def test_an_old_ir_that_still_writes_the_parent_is_read_with_a_warning():
    """D78: 古い IR(parent 付き)はエラーにせず、無視して警告に残す。"""
    from src.stage3_generate.ir_schema import clear_ir_load_warnings, ir_load_warnings

    payload = json.loads(
        (GOLD_DIR / "aoi_johokanri_art14.json").read_text(encoding="utf-8")
    )["ir"]
    payload["action"]["parent"] = "情報開示"
    clear_ir_load_warnings()
    ir = clause_ir_from_json(payload)
    assert not hasattr(ir.action, "parent")
    assert ir.action.normalized == "伝達"  # D82(旧: 口頭伝達)
    warnings = ir_load_warnings()
    assert len(warnings) == 1
    assert "action.parent" in warnings[0] and "情報開示" in warnings[0]
    clear_ir_load_warnings()


def test_the_hierarchy_comes_only_from_the_ledger():
    """D78: 前段も後半も、親子関係は台帳からだけ引くこと。

    台帳の親を書き換えると祖先・子孫が変わり、IR には親の欄が無いことを確かめる。
    """
    from src.stage3_generate.registry import Registry as _Registry
    from src.stage3_frontstage.action_ledger import ActionLedger

    ledger = [
        {"name": "情報提供", "kind": "abstract", "parent": None},
        {"name": "口頭伝達", "kind": "concrete", "parent": "情報提供"},
    ]
    registry = _Registry.empty()
    registry.action_ledger = [dict(e) for e in ledger]
    assert registry.action_ancestors("口頭伝達") == ["情報提供"]
    assert registry.action_descendants("情報提供") == ["口頭伝達"]
    # 前段(台帳)でも同じ親子関係が引ける
    front = ActionLedger.from_json([dict(e) for e in ledger])
    assert front.ancestors("口頭伝達") == ["情報提供"]
    # 台帳の親を外せば、IR を1文字も変えなくても親子関係は消える
    registry.action_ledger[1]["parent"] = None
    assert registry.action_ancestors("口頭伝達") == []


def test_every_gold_ir_has_the_unknown_value_entry(gold_results):
    """P69（C13）: 正解IR 5件の配線は、ルートの fact すべてに入口の設定を持つ。

    C13 は `generate_wiring_bundle` の中で止めるので、全件が通ったこと
    （`test_every_gold_ir_passes`）自体が検査を通った証拠である。ここでは、
    ルートの fact が1つ以上あること（検査が空振りしていないこと）を押さえる。
    """
    routed = {f for r in gold_results for route in r.routes for f in route["required_facts"]}
    assert len(routed) >= 5, routed
