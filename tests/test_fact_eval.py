"""事実の抽出の評価の単体テスト。前段設計書10.4節(P40・P42)。

| 確かめること | 根拠 |
| --- | --- |
| 正解の値は facts 欄と決定表の行から求める | 10.4.1節・D25 |
| 誤りの重さは6分類(重大3・中3) | P40 |
| 合格の条件は「すり抜けた重大な誤りが0件」 | P40・10.4.2節 |
| 教師ありで正解の fact を層3に足す(「その他」を含む) | P42・D45 |
| 評価の判断を含む値は評価から外し、件数だけ数える | FU2 |
| オラクルで通したときの上限と、その理由 | パートB の確認 |
| 表記の違い(中)の分け方 | **P40 改訂【v0.13】** |
| 重大な誤りで疑いのゲートが無い件(参考指標) | Q2(第50回) |
| 済んだ結果を LLM なしで数え直す | 第50回パートB3 |
| 寄せ先の確認で立った近さは誤報に数えない | Q1(第52回) |
| 正解が既存の列で新しい列を作ったら取りこぼし(中) | **P40 再改訂【v0.14】** |
| 既存の列に寄せて値が違えば値の取り違え(重大) | **P40 再改訂【v0.14】** |
| 提案で救える取りこぼしを別に数える | **P40 再改訂【v0.14】** |
| 出典付きの context の語句も逐語と認める | **P36 改訂【v0.14】** |
| 逐語の付け足しを参考指標で数える(内訳も) | **P44【v0.16】** |
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.stage3_frontstage.fact_extractor import (  # noqa: E402
    ConditionValue,
    FactExtractionResult,
    FactExtractionTrace,
    NewFactProposal,
)
from src.stage3_frontstage.fact_ledger import FactLedger, ValueMatch  # noqa: E402
from src.stage3_frontstage.fact_gold import load_items as load_fact_gold_items  # noqa: E402
from src.stage3_frontstage.run_fact_eval import (  # noqa: E402
    MIDDLE_KINDS,
    SEVERE_KINDS,
    GoldValue,
    ItemResult,
    OutValue,
    build_summary,
    classify_added_value,
    gold_values,
    judge,
    load_items,
    reclassify,
    run,
    teach,
)
from src.stage3_generate.ir_schema import (  # noqa: E402
    OTHER_VALUE,
    FactUsage,
    ReviewGates,
)
from src.stage3_generate.registry import Registry  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def items() -> list[dict]:
    return load_items(ROOT / "testdata" / "ir_gold")


@pytest.fixture(scope="module")
def oracle_run() -> dict:
    """オラクル(正解を返す偽の LLM)で5件を通した結果。Ollama は要らない。"""
    return run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        use_oracle=True,
        verbose=False,
    )


def fake_result(
    *,
    values: list[tuple[str, str]],
    new: bool = True,
    matches: list[tuple[str, str]] | None = None,
    gates: ReviewGates | None = None,
    duplicate_scope_only: bool = False,
) -> FactExtractionResult:
    """手で作った出力(突き合わせの単体テスト用)。

    `values` は (fact の名前, 値) の並び(新規候補)、`matches` は 3a で寄せた
    (fact の名前, 値)。
    """
    conditions = [
        ConditionValue(quote=value, value=value, kind="状況", in_clause=True)
        for _fact, value in [*values, *(matches or [])]
    ]
    proposals = []
    for fact, value in values:
        found = next((p for p in proposals if p.variable == fact), None)
        if found is None:
            proposals.append(
                NewFactProposal(variable=fact, primitive="passthrough", values=[value])
            )
        else:
            found.values.append(value)
    trace = FactExtractionTrace(
        conditions=conditions,
        proposals=proposals,
        matches=[
            ValueMatch(value=value, matches=[fact])
            for fact, value in (matches or [])
        ],
        duplicate_scope_only=duplicate_scope_only,
    )
    return FactExtractionResult(
        facts=FactUsage(), trace=trace, gates=gates or ReviewGates()
    )


# --------------------------------------------------------------------------
# 正解の値の求め方(10.4.1節)
# --------------------------------------------------------------------------


def test_the_gold_values_come_from_the_new_facts(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    values = gold_values(golden)
    assert [(g.variable, g.value, g.is_new) for g in values] == [
        ("operator_role", "システム開発担当", True),
        ("target_environment", "本番環境", True),
        ("requested_privilege", "特権", True),
    ]


def test_the_gold_values_of_an_existing_fact_come_from_the_rows(items):
    """D25 の向き: 既存の fact が取る値は、IR が書いた行から求める。"""
    art14 = next(i["gold"] for i in items if i["gold"]["gold_id"] == "aoi_johokanri_art14")
    values = gold_values(art14)
    assert [(g.variable, g.value, g.is_new) for g in values] == [
        ("birth_match", "一致", False),
        ("phone_match", "一致", False),
    ]
    # 根拠の語句は evidence.fact_mapping から引く
    assert values[0].quote == "当該患者の生年月日"


def test_the_gold_values_are_normalized_the_same_way_as_the_output(items):
    """D56: 全角数字は半角にしてから突き合わせる。"""
    art21 = next(i["gold"] for i in items if i["gold"]["gold_id"] == "mhlw_r7dec_art21_3")
    values = [g.value for g in gold_values(art21)]
    assert "18歳未満の者" in values
    assert "産後1年を経過しない女性労働者" in values


# --------------------------------------------------------------------------
# 誤りの分類(P40)
# --------------------------------------------------------------------------


def test_a_value_the_clause_does_not_have_is_a_severe_addition(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            ("requested_privilege", "特権"),
            ("time_window", "深夜"),
        ]
    )
    judged = judge(1, golden, result)
    kinds = [e["kind"] for e in judged.errors]
    assert kinds == ["condition_added"]
    assert "condition_added" in SEVERE_KINDS
    assert judged.verdict == "severe"
    assert judged.slipped is True  # ゲートを立てていないので、すり抜け


def test_a_different_value_for_the_same_condition_is_a_severe_mistake(items):
    """根拠の語句が正解と重ならない値の違いは、これまでどおり重大(P40)。"""
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            # 「特権」ではなく「特別権限」にした(正解の根拠の語句に無い書き方)
            ("requested_privilege", "特別権限"),
        ]
    )
    judged = judge(1, golden, result)
    assert [e["kind"] for e in judged.errors] == ["value_mistaken"]
    assert judged.errors[0]["gold_value"] == "特権"
    assert "value_mistaken" in SEVERE_KINDS


def test_the_same_basis_quote_with_another_wording_is_only_a_notation_difference(items):
    """P40 改訂【v0.13】: 根拠の語句が同じで同じ列なら「表記の違い(中)」。

    正解 IR は「特権/管理者権限」という並列の前半を値に採り、「『管理者権限』を別の
    値として足すかは要レビュー」と注記している。つまり、どちらの書き方にするかは人が
    承認するときに決まることなので、重大な「値の取り違え」にしない。
    """
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            ("requested_privilege", "管理者権限"),
        ]
    )
    judged = judge(1, golden, result)
    assert [e["kind"] for e in judged.errors] == ["notation_differs"]
    assert judged.errors[0]["gold_value"] == "特権"
    assert "notation_differs" in MIDDLE_KINDS
    assert judged.verdict == "middle"


def test_a_notation_difference_needs_the_column_to_be_one_to_one(items):
    """表記の違いの条件3: その列が別の正解の列にも結びついていたら重大のまま。"""
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            # 1つの列に、別の正解の列の値(本番環境)と、書き方の違う値を混ぜた
            ("target_environment", "本番環境"),
            ("target_environment", "管理者権限"),
        ]
    )
    judged = judge(1, golden, result)
    kinds = [e["kind"] for e in judged.errors]
    assert "value_mistaken" in kinds
    assert "notation_differs" not in kinds


def test_putting_a_value_into_another_existing_fact_is_a_severe_wrong_reuse(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("target_environment", "本番環境"),
            ("requested_privilege", "特権"),
        ],
        matches=[("contact_consent", "システム開発担当")],
    )
    judged = judge(1, golden, result)
    assert [e["kind"] for e in judged.errors] == ["wrong_reuse"]
    assert judged.errors[0]["gold_fact"] == "operator_role"


def test_a_missing_value_is_a_middle_drop(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
        ]
    )
    judged = judge(1, golden, result)
    assert [e["kind"] for e in judged.errors] == ["condition_dropped"]
    assert "condition_dropped" in MIDDLE_KINDS
    assert judged.verdict == "middle"
    assert judged.slipped is False  # 中の誤りはすり抜けに数えない(P40)


def test_merging_two_columns_into_one_is_a_middle_grouping_error(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            # 3つの値を1つの列にまとめた
            ("operation_condition", "システム開発担当"),
            ("operation_condition", "本番環境"),
            ("operation_condition", "特権"),
        ]
    )
    judged = judge(1, golden, result)
    assert {e["kind"] for e in judged.errors} == {"grouping_differs"}
    assert judged.verdict == "middle"


def test_a_value_with_a_judgment_word_is_excluded_from_the_evaluation(items):
    """FU2: 評価の判断を含む条件(D51)は評価から外し、件数だけ数える。"""
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            ("requested_privilege", "特権"),
            ("operation_manner", "正当な理由なし"),
        ]
    )
    judged = judge(1, golden, result)
    assert judged.errors == []
    assert judged.correct is True
    assert judged.excluded_values == [
        {"value": "正当な理由なし", "fact": "operation_manner", "words": ["正当な理由"]}
    ]


# --------------------------------------------------------------------------
# 教師あり(P42)
# --------------------------------------------------------------------------


def test_teaching_adds_the_gold_facts_with_the_reserved_word(items):
    """P42・D45: 正解の fact を層3に足す。passthrough には「その他」が付く。"""
    registry = Registry.load(ROOT / "registry" / "registry.json")
    ledger = FactLedger.from_json(registry.fact_registry)
    before = len(ledger.entries)
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    log = teach(ledger, golden)
    assert len(ledger.entries) == before + 3
    entry = ledger.find("operator_role")
    assert entry is not None
    assert entry.possible_values == ["システム開発担当", OTHER_VALUE]
    assert entry.defined_by == golden["ir"]["clause_ref"]
    assert len(log) == 3


def test_teaching_a_clause_that_only_reuses_facts_adds_nothing(items):
    registry = Registry.load(ROOT / "registry" / "registry.json")
    ledger = FactLedger.from_json(registry.fact_registry)
    art14 = next(i["gold"] for i in items if i["gold"]["gold_id"] == "aoi_johokanri_art14")
    log = teach(ledger, art14)
    assert ledger.names() == [e["variable"] for e in registry.fact_registry]
    assert log == ["新しい fact・値は無い(既存の fact を使う条文)"]


# --------------------------------------------------------------------------
# オラクルで通したとき(パートB の確認)
# --------------------------------------------------------------------------


def test_the_oracle_run_has_no_slipped_severe_error(oracle_run):
    """P40 の合格の条件: ゲートをすり抜けた重大な誤りが0件。"""
    assert oracle_run["summary"]["slipped"] == 0
    assert oracle_run["summary"]["items"] == 5
    assert oracle_run["summary"]["conditions_verbatim"] == (
        oracle_run["summary"]["conditions_total"]
    )


def test_the_oracle_reaches_four_of_five_after_the_p37_revision(oracle_run):
    """**手順どおりで正解 IR 5件のうち4件に届く**(P37 改訂【v0.13】の効き方)。

    第49回(v0.12)は 3/5 だった。届かなかった2件のうち1件が、寄せ先を同じ行為の
    fact に限ることで直った。

    1. `ipa_secguide_v4_personnel_2` の「許可なし」は、第11条(行為「使用」)で層3に
       入った `usage_authorization` の値と完全に一致するが、この条文の行為は「提供」
       なので**寄せない**。値が一致したことは記録に残り、新規候補の値が既存の fact と
       同じなので `fact_possible_duplicate`(疑い)で人に見せる
    2. `aoi_johokanri_art14` の「一致」は比較型の fact の値で、比較型は手順3a の相手に
       しない(Q1)。**取りこぼし(中)** が2件残る。手順3b は正解の列を当てているので、
       提案の受け入れ(PU14)が入れば救える
    """
    summary = oracle_run["summary"]
    assert summary["correct"] == 4
    assert summary["slipped"] == 0
    assert summary["slipped_strict"] == 0
    by_item = {i["gold_id"]: i for i in oracle_run["items"]}
    personnel = by_item["ipa_secguide_v4_personnel_2"]
    assert personnel["errors"] == []
    assert "fact_possible_duplicate" in personnel["gates"]
    # 値は一致したが別の行為の fact なので寄せていない(P37 改訂)
    assert [h["facts"] for h in personnel["out_of_scope_hits"]] == [
        ["usage_authorization"]
    ]
    assert summary["out_of_scope_matches"] == 1
    art14 = by_item["aoi_johokanri_art14"]
    assert [e["kind"] for e in art14["errors"]] == ["reuse_missed", "reuse_missed"]
    assert art14["gates"] == ["fact_reuse_suggested"]
    # 提案は正解の列を当てている(受け入れれば救える。P37)
    assert summary["suggestions"] == 2
    assert summary["suggestion_hits"] == 2


def test_the_oracle_run_teaches_the_layer3_in_order(oracle_run):
    """P42: 1件ずつ正解を層3に足すので、後の条文は前の条文の fact を見られる。"""
    names = [e["variable"] for e in oracle_run["ledger_after"]]
    # 初期登録の7件 + 正解 IR が定義する11件
    assert len(names) == 18
    assert names[:7] == [
        "name_match",
        "birth_match",
        "phone_match",
        "has_medical",
        "has_pii",
        "identifiable",
        "contact_consent",
    ]
    assert "recipient_authorization" in names


# --------------------------------------------------------------------------
# 参考指標と数え直し(第50回パートB)
# --------------------------------------------------------------------------


def test_a_severe_error_with_only_a_design_check_gate_is_counted_strictly(items):
    """参考指標(Q2): 重大な誤りで**疑いの**ゲートが1つも立たない件を数える。

    `new_fact_unapproved`(設計上の確認)は新しい fact を提案すればほぼ毎件立つので、
    それだけで止まっている件は「人が気づける」とは言いにくい。合格の条件は P40 の
    まま(`slipped`)で、この指標は併記する。
    """
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[("time_window", "深夜")],
        gates=ReviewGates(new_fact_unapproved=True),
    )
    judged = judge(1, golden, result)
    assert judged.verdict == "severe"
    # P40 の合格の条件ではすり抜けではない(ゲートは1本立っている)
    assert judged.slipped is False
    # 参考指標では数える(疑いのゲートが1つも無い)
    assert judged.slipped_strict is True


def test_a_severe_error_with_a_suspicion_gate_is_not_counted_strictly(items):
    golden = next(i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1")
    result = fake_result(
        values=[("time_window", "深夜")],
        gates=ReviewGates(fact_value_unverified=True),
    )
    judged = judge(1, golden, result)
    assert judged.slipped is False
    assert judged.slipped_strict is False


def test_reclassifying_the_round49_result_moves_four_values_to_notation(items):
    """パートB3: 第49回の結果を LLM なしで数え直す。

    重大な「値の取り違え」4件(#3 の「営業秘密」と #4 の3件)は、どれも根拠の語句が
    正解と重なり同じ列に入っているので「表記の違い(中)」に移る。残る重大な誤りは
    #3 の誤った再利用と #5 の条件の付け足しの2件である。
    """
    before = json.loads(
        (ROOT / "docs" / "eval" / "fact_eval_irgold_20261125_v012.json").read_text(
            encoding="utf-8"
        )
    )
    assert before["summary"]["errors_by_kind"]["value_mistaken"] == 4
    after = reclassify(before)
    summary = after["summary"]
    assert summary["errors_by_kind"]["value_mistaken"] == 0
    assert summary["errors_by_kind"]["notation_differs"] == 4
    assert summary["severe_errors"] == 2
    assert summary["slipped"] == 0
    # 参考指標では、#3 が疑いのゲート無しの重大な誤りとして残る
    assert summary["slipped_strict_items"] == ["ipa_secguide_v4_personnel_2"]
    # 出力そのものは変えていない(値の数は同じ)
    assert summary["output_values"] == before["summary"]["output_values"]
    assert summary["gold_values"] == before["summary"]["gold_values"]


def test_reclassifying_counts_the_suggestions_by_column(items):
    """パートC3: 提案の当たりは列の単位で数える。

    第49回は、正解の列(`birth_match`・`phone_match`)を当てていたのに、渡した値が
    正解の値「一致」ではなかったため値の単位では誤報2と数えていた。
    """
    before = json.loads(
        (ROOT / "docs" / "eval" / "fact_eval_irgold_20261125_v012.json").read_text(
            encoding="utf-8"
        )
    )
    assert before["summary"]["suggestion_hits"] == 0
    after = reclassify(before)
    assert after["summary"]["suggestions"] == 2
    assert after["summary"]["suggestion_hits"] == 2
    assert after["summary"]["suggestion_false_alarms"] == 0
    assert [r["answer"] for r in after["summary"]["suggestion_rows"]] == [
        "birth_match",
        "phone_match",
    ]


def test_the_eval_uses_the_wiring_so_step_3a_is_scoped(oracle_run):
    """評価は配線付きの台帳で流す(P37 改訂が効いていることの確かめ)。

    配線を読み忘れると 3a が v0.12 の挙動(層3の全体が相手)に戻ってしまうので、
    寄せ先の範囲が記録に残っていることを確かめる。
    """
    by_item = {i["gold_id"]: i for i in oracle_run["items"]}
    # 第11条(使用)を教えた後の提供の条文で、寄せ先の範囲が空である
    personnel = by_item["ipa_secguide_v4_personnel_2"]
    assert personnel["reuse_scope_facts"] == []
    assert personnel["out_of_scope_hits"]
    # 教師ありで層1も育っている(行為「使用」の表が入っている)
    taught = [line for e in oracle_run["ledger_log"] for line in e["taught"]]
    assert any("行為「使用」の判定" in line for line in taught)


# --------------------------------------------------------------------------
# 第52回 Q1: 寄せ先の確認で立った fact_possible_duplicate は誤報に数えない
# --------------------------------------------------------------------------


def test_a_duplicate_for_the_reuse_scope_is_not_a_false_alarm(items):
    """P37 改訂で立つようになった近さを、別枠(寄せ先の確認)で数える(Q1)。"""
    golden = next(
        i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1"
    )
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            ("requested_privilege", "特権"),
        ],
        gates=ReviewGates(new_fact_unapproved=True, fact_possible_duplicate=True),
        duplicate_scope_only=True,
    )
    judged = judge(1, golden, result)
    assert judged.correct is True
    # ゲートは立てたまま(人は寄せ先を確かめたい)
    assert "fact_possible_duplicate" in judged.gates
    assert judged.reuse_scope_check is True
    # 誤報には数えない
    assert judged.false_alarm_gates == []


def test_a_duplicate_that_is_not_a_scope_check_is_still_a_false_alarm(items):
    golden = next(
        i["gold"] for i in items if i["gold"]["gold_id"] == "ipa_secguide_v4_6_7_1"
    )
    result = fake_result(
        values=[
            ("operator_role", "システム開発担当"),
            ("target_environment", "本番環境"),
            ("requested_privilege", "特権"),
        ],
        gates=ReviewGates(new_fact_unapproved=True, fact_possible_duplicate=True),
        duplicate_scope_only=False,
    )
    judged = judge(1, golden, result)
    assert judged.correct is True
    assert judged.reuse_scope_check is False
    assert judged.false_alarm_gates == ["fact_possible_duplicate"]


# --------------------------------------------------------------------------
# 第52回パートB5: 開発用25件のオラクルの上限
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def oracle_dev25() -> dict:
    """開発用25件(正解 IR 5件＋付録20件)をオラクルで通した結果。"""
    return run(
        ROOT / "testdata" / "ir_gold",
        ROOT / "registry" / "registry.json",
        use_oracle=True,
        verbose=False,
        gold_file=ROOT / "testdata" / "fact_gold" / "fact_gold_dev_v1.json",
    )


def test_the_oracle_on_the_dev_twenty_five_stops_at_eleven(oracle_dev25):
    """正解どおりに入れても 11/25 が上限である(パートB5)。

    残る14件はすべて**中の誤りだけ**(取りこぼし)で、重大な誤りは1件も出ない。
    手順3a は値の**完全一致**でしか寄せないので、既存の列に新しい値を足す場面
    (`is_addition`)は原理的に寄せられない。寄せ先は手順3b の提案が当てている。
    """
    s = oracle_dev25["summary"]
    assert s["items"] == 25
    assert s["correct"] == 11
    assert s["slipped"] == 0 and s["slipped_strict"] == 0
    assert s["severe_errors"] == 0
    assert s["by_verdict"] == {"correct": 11, "severe": 0, "middle": 14}
    assert s["errors_by_kind"]["reuse_missed"] == 26
    assert s["errors_by_kind"]["condition_dropped"] == 0
    # 寄せられなかった26件は、手順3b の提案がすべて当てている(列の単位)
    assert s["suggestion_hits"] == 26
    assert s["suggestion_false_alarms"] == 0


def test_the_oracle_shows_why_the_twenty_six_values_are_not_reused(oracle_dev25):
    """取りこぼし26件の理由を3つに分ける(パートB5 の一覧の根拠)。"""
    gold = json.loads(
        (ROOT / "testdata" / "fact_gold" / "fact_gold_dev_v1.json").read_text(
            encoding="utf-8"
        )
    )
    addition = {
        (item["gold_id"], fact["variable"], value["value"]): bool(
            value.get("is_addition")
        )
        for item in gold["items"]
        if item["kind"] == "fact_gold"
        for fact in item["facts"]
        for value in fact["values"]
    }
    counts = {"値の追加": 0, "別の行為の列": 0, "比較型の列": 0}
    for item in oracle_dev25["items"]:
        scope = set(item["reuse_scope_facts"])
        for error in item["errors"]:
            if error["kind"] != "reuse_missed":
                continue
            key = (item["gold_id"], error["gold_fact"], error["value"])
            if addition.get(key):
                counts["値の追加"] += 1
            elif key not in addition:
                # 正解 IR 5件の比較型の既存 fact(第14条の birth_match・phone_match)
                counts["比較型の列"] += 1
            else:
                assert error["gold_fact"] not in scope
                counts["別の行為の列"] += 1
    assert counts == {"値の追加": 17, "別の行為の列": 7, "比較型の列": 2}


def test_the_oracle_counts_one_duplicate_as_a_reuse_scope_check(oracle_dev25):
    """Q1: 別の行為の fact と値が一致して立った近さは、誤報ではなく別枠。"""
    s = oracle_dev25["summary"]
    assert s["reuse_scope_check_items"] == ["ipa_secguide_v4_personnel_2"]
    # 残りの誤報は**名前の近さ**で立ったものである(第53回の要判断)。
    # P36 改訂【v0.14】で context も照合するので、fact_value_unverified の誤報は
    # 無くなった(#7・#12・#14 の context の値)
    assert s["false_alarm_gates"] == {"fact_possible_duplicate": 6}


def test_the_oracle_verifies_context_values(oracle_dev25):
    """P36 改訂【v0.14】: 出典付きの context の語句も逐語と認める(パートB)。"""
    s = oracle_dev25["summary"]
    # 80件すべてが逐語になる(条文本文 75件＋context 5件)
    assert (s["conditions_verbatim"], s["conditions_total"]) == (80, 80)
    assert s["conditions_in_clause"] == 75
    assert s["conditions_from_context"] == 5
    # context から取った条件は、すべて正解の値に当たっている
    assert s["conditions_from_context_hit"] == 5
    # どの件の、どの出典から取ったか
    by_item = {}
    for row in s["conditions_from_context_rows"]:
        by_item.setdefault(row["order"], []).append(row["value"])
    assert by_item == {
        7: ["レベル2領域"],
        12: ["レベル1領域"],
        14: ["IT機器", "電子媒体", "利用期間中"],
    }
    assert all(row["where"] for row in s["conditions_from_context_rows"])
    # この3件に fact_value_unverified は立たない(パートB の完了の条件)
    for item in oracle_dev25["items"]:
        if item["order"] in (7, 12, 14):
            assert "fact_value_unverified" not in item["gates"]
    assert "fact_value_unverified" not in s["gates"]


def test_the_oracle_counts_rescuable_missed(oracle_dev25):
    """P40 再改訂【v0.14】: 提案で救える取りこぼしを別に数える(パートA2)。"""
    s = oracle_dev25["summary"]
    # オラクルの取りこぼし26件は、P37 改訂で寄せ先を同じ行為に限った結果である。
    # そのほとんどは手順3b の提案が正解の列を当てている
    assert s["reuse_missed"] == 26
    assert s["reuse_missed_rescuable"] == 25
    # 「正しい」の数え方は変えない(上限 11/25。Q4)
    assert s["correct"] == 11


@pytest.fixture(scope="module")
def dev25_items() -> list[dict]:
    """開発用25件の正解(正解 IR 5件＋付録20件)。"""
    return load_fact_gold_items(
        ROOT / "testdata" / "fact_gold" / "fact_gold_dev_v1.json"
    )


def _dev_gold(dev25_items: list[dict], gold_id: str) -> dict:
    return next(i["gold"] for i in dev25_items if i["gold"]["gold_id"] == gold_id)


def test_a_new_column_for_an_existing_gold_column_is_a_middle_miss(dev25_items):
    """P40 再改訂【v0.14】: 正解が既存の列なら、値の書き方が違っても取りこぼし(中)。

    #6 の正解は既存の列 `requested_privilege` に値「特権」を入れる。前段が値を
    「特権的操作」と書いて**新しい列**を作った場合、新しい列は必ず人が承認するので、
    実行時に別の列で判定される危険は無い。だから重大ではなく中に数える。
    """
    gold = _dev_gold(dev25_items, "ipa_secguide_v4_6_1_5")
    result = fake_result(values=[("privileged_operation", "特権的操作")])
    judged = judge(6, gold, result)
    missed = [e for e in judged.errors if e["kind"] == "reuse_missed"]
    assert missed, [e["kind"] for e in judged.errors]
    assert missed[0]["gold_fact"] == "requested_privilege"
    assert missed[0]["gold_value"] == "特権"
    assert "value_mistaken" not in [e["kind"] for e in judged.errors]
    assert "reuse_missed" in MIDDLE_KINDS
    assert judged.verdict == "middle"


def test_reusing_an_existing_column_with_a_wrong_value_stays_severe(dev25_items):
    """P40 再改訂の但し書き: 既存の列に寄せて値が違えば、値の取り違え(重大)。"""
    gold = _dev_gold(dev25_items, "ipa_secguide_v4_6_1_5")
    result = fake_result(
        values=[], matches=[("requested_privilege", "特権的操作")]
    )
    judged = judge(6, gold, result)
    kinds = [e["kind"] for e in judged.errors]
    assert "value_mistaken" in kinds
    assert "value_mistaken" in SEVERE_KINDS
    assert judged.verdict == "severe"


def test_rescuable_missed_needs_the_suggestion_to_hit_the_gold_column(dev25_items):
    """提案が正解の列を当てたときだけ「提案で救える取りこぼし」に数える。"""
    from src.stage3_frontstage.run_fact_eval import _rescuing_suggestion

    error = {
        "kind": "reuse_missed",
        "value": "特権的操作",
        "gold_value": "特権",
        "gold_fact": "requested_privilege",
    }
    # 出力の値の書き方で提案しても当たりとする
    assert _rescuing_suggestion(
        error, [{"value": "特権的操作", "answer": "requested_privilege"}]
    )
    # 正解の値の書き方でも当たりとする
    assert _rescuing_suggestion(
        error, [{"value": "特権", "answer": "requested_privilege"}]
    )
    # 別の列を提案したら救えない
    assert not _rescuing_suggestion(
        error, [{"value": "特権的操作", "answer": "operator_role"}]
    )
    # 該当なし(提案しなかった)は救えない
    assert not _rescuing_suggestion(
        error, [{"value": "特権的操作", "answer": None}]
    )


def _bare_item(errors, suggestions):
    """集計だけを確かめるための、最小の1件。"""
    return ItemResult(
        order=1,
        gold_id="g1",
        clause_ref="第1条",
        clause_text="第1条 本文",
        action="共有",
        gold=[GoldValue(variable="phone_match", value="一致", is_new=False)],
        output=[OutValue(variable="phone_number_match", value="一致", is_new=True)],
        errors=errors,
        suggestions=suggestions,
    )


def test_the_goal_counts_items_whose_only_errors_are_rescuable():
    """P43【v0.15】: 誤りが「提案で救える取りこぼし」だけの件は、目標に数える。

    「正しい」の数え方は変えない。救える件は別に数えて足す。
    """
    item = _bare_item(
        errors=[
            {
                "kind": "reuse_missed",
                "value": "一致",
                "fact": "phone_number_match",
                "gold_fact": "phone_match",
            }
        ],
        # 手順3b の提案が正解の列を当てている
        suggestions=[{"value": "一致", "answer": "phone_match"}],
    )

    summary = build_summary([item], 1.0, [])

    assert summary["correct"] == 0, "「正しい」の数え方は変えない"
    assert summary["rescuable_items"] == ["g1"]
    assert summary["correct_or_rescuable"] == 1


def test_the_goal_does_not_count_an_item_with_another_kind_of_error():
    """誤りが取りこぼし以外も含む件は、救えるに数えない。"""
    item = _bare_item(
        errors=[
            {
                "kind": "reuse_missed",
                "value": "一致",
                "fact": "phone_number_match",
                "gold_fact": "phone_match",
            },
            {"kind": "condition_dropped", "value": "社外", "gold_fact": "scope"},
        ],
        suggestions=[{"value": "一致", "answer": "phone_match"}],
    )

    summary = build_summary([item], 1.0, [])

    assert summary["rescuable_items"] == []
    assert summary["correct_or_rescuable"] == 0


def test_the_goal_does_not_count_a_missed_reuse_without_a_matching_suggestion():
    """提案が正解の列を当てていない取りこぼしは、救えるに数えない。"""
    item = _bare_item(
        errors=[
            {
                "kind": "reuse_missed",
                "value": "一致",
                "fact": "phone_number_match",
                "gold_fact": "phone_match",
            }
        ],
        # 別の列を名指ししている
        suggestions=[{"value": "一致", "answer": "birth_match"}],
    )

    summary = build_summary([item], 1.0, [])

    assert summary["rescuable_items"] == []
    assert summary["correct_or_rescuable"] == 0


def test_the_claude_cli_model_flag_is_recognised():
    """`--model claude:sonnet` は claude コマンドの経路を選ぶ(第56回パートB)。"""
    from src.stage3_frontstage.fact_extractor import (
        ClaudeCliLlm,
        is_claude_cli_model,
    )

    assert is_claude_cli_model("claude") is True
    assert is_claude_cli_model("claude:sonnet") is True
    assert is_claude_cli_model("qwen2.5:14b-instruct") is False
    assert is_claude_cli_model(None) is False
    assert ClaudeCliLlm("claude").model == "sonnet"
    assert ClaudeCliLlm("claude:opus").model == "opus"


def test_the_claude_cli_call_drops_tools_and_settings():
    """ツールと設定を落とした引数で呼ぶ(ファイルの読み書きをさせない)。"""
    from src.common.claude_cli import _base_args

    args = _base_args("sonnet")

    assert args[:2] == ["claude", "-p"]
    # ツールを全部落とす
    assert args[args.index("--tools") + 1] == ""
    # 許可を聞かれたら拒否する
    assert args[args.index("--permission-prompts") + 1] == "none"
    # ユーザ/プロジェクトの設定と MCP、スキルを読まない
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in args
    assert "--disable-slash-commands" in args
    # 答えを機械で取り出せる形で受け取る
    assert args[args.index("--output-format") + 1] == "json"
    # Claude Code 自身のシステムプロンプトを差し替える
    assert "--system-prompt" in args
    # temperature は渡せない
    assert not any(a.startswith("--temperature") for a in args)


def test_the_claude_cli_strips_fences_and_prose_from_the_answer():
    """答えに前置きやコードブロックの印が付いても JSON を取り出す。"""
    from src.common.claude_cli import ClaudeCliError, extract_json_object

    assert extract_json_object('{"conditions": []}') == {"conditions": []}
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('はい。\n{"a": 1}\nです。') == {"a": 1}
    with pytest.raises(ClaudeCliError):
        extract_json_object("JSON ではない文章")


# --------------------------------------------------------------------------
# P44【v0.16】: 逐語の付け足し(参考指標)と、その内訳
# --------------------------------------------------------------------------


def _added_item(*, gold, output, conditions, matched, errors):
    """条件の付け足しの数え方だけを確かめるための1件。"""
    item = ItemResult(
        order=1,
        gold_id="g1",
        clause_ref="第1条",
        clause_text="第1条 本文",
        action="共有",
        gold=gold,
        output=output,
        conditions=conditions,
    )
    item.errors = errors
    item.matched = matched
    return item


def test_the_breakdown_of_an_added_value_tells_an_enumeration_from_a_split():
    """内訳の分け方: 列挙の展開／1つの値の分解／その他(P44)。"""
    # 列挙: 根拠の語句が区切りで割れ、足した値がその中の1つ
    assert (
        classify_added_value("本社執務室", "本社執務室・社長室・書庫", ["レベル2領域"])
        == "enumeration"
    )
    assert classify_added_value("管理者権限", "特権/管理者権限", ["特権"]) == "enumeration"
    assert classify_added_value("代理人", "患者又はその代理人", ["一致"]) == "enumeration"
    # 分解: 足した値が、同じ件の正解の値(か根拠の語句)の一部
    assert (
        classify_added_value(
            "女性労働者", "女性労働者", ["産後8週間を経過していない女性労働者"]
        )
        == "split"
    )
    # その他: 条文には載っているが、正解の条件とは別のことを条件にした
    assert classify_added_value("目の届く範囲", "目の届く範囲", ["機器", "書類"]) == "other"


def test_a_verbatim_added_value_needs_a_correct_value_in_the_same_item():
    """P44 の3つの条件: 付け足し・同じ件で正解の値も出せている・逐語。"""
    gold = [GoldValue(variable="area_level", value="レベル2領域", is_new=True)]
    output = [
        OutValue(variable="area_level", value="レベル2領域", is_new=True),
        OutValue(variable="security_area", value="本社執務室", is_new=True),
    ]
    conditions = [
        {
            "value": "本社執務室",
            "quote": "本社執務室・社長室・書庫",
            "in_clause": False,
            # 出典付きの context に逐語で載っている(P36 改訂)
            "in_context": True,
            "source": "context",
        }
    ]
    errors = [
        {
            "kind": "condition_added",
            "label": "条件の付け足し",
            "fact": "security_area",
            "value": "本社執務室",
        }
    ]
    matched = [
        {
            "value": "レベル2領域",
            "fact": "area_level",
            "gold_fact": "area_level",
            "gold_is_new": True,
            "out_is_new": True,
        }
    ]

    item = _added_item(
        gold=gold, output=output, conditions=conditions, matched=matched, errors=errors
    )
    summary = build_summary([item], 1.0, [])

    # 重大の数え方は変えない
    assert summary["errors_by_kind"]["condition_added"] == 1
    assert summary["verbatim_added"] == 1
    assert summary["verbatim_added_breakdown"]["enumeration"] == 1

    # 同じ件で正解の値を1つも出せていなければ、参考指標には数えない
    bare = _added_item(
        gold=gold, output=output, conditions=conditions, matched=[], errors=errors
    )
    bare_summary = build_summary([bare], 1.0, [])
    assert bare_summary["errors_by_kind"]["condition_added"] == 1
    assert bare_summary["verbatim_added"] == 0
    # 全件の内訳には出る(逐語でない分・正解の値が無い件も見えるようにする)
    assert bare_summary["condition_added_breakdown"]["enumeration"] == 1


def test_an_added_value_that_is_not_verbatim_is_not_counted_as_verbatim():
    """条文にも context にも無い語句の付け足しは、参考指標に数えない。"""
    item = _added_item(
        gold=[GoldValue(variable="leave_place", value="複合機", is_new=True)],
        output=[
            OutValue(variable="leave_place", value="複合機", is_new=True),
            OutValue(variable="area_scope", value="セキュリティ領域内", is_new=True),
        ],
        conditions=[
            {
                "value": "セキュリティ領域内",
                "quote": "セキュリティ領域内注意事項",
                "in_clause": False,
                "in_context": False,
                "source": "none",
            }
        ],
        matched=[
            {
                "value": "複合機",
                "fact": "leave_place",
                "gold_fact": "leave_place",
                "gold_is_new": True,
                "out_is_new": True,
            }
        ],
        errors=[
            {
                "kind": "condition_added",
                "label": "条件の付け足し",
                "fact": "area_scope",
                "value": "セキュリティ領域内",
            }
        ],
    )

    summary = build_summary([item], 1.0, [])

    assert summary["errors_by_kind"]["condition_added"] == 1
    assert summary["verbatim_added"] == 0


# --------------------------------------------------------------------------
# 第60回パートA3: 戻したことの確認（最終の基準値）
# --------------------------------------------------------------------------


def test_the_final_baseline_reproduces_the_round55_numbers():
    """パートA3【v0.17】: 手順1 を戻したら、第55回と1件も違わない。

    手順B7・B8 を消して v0.15 の文面に戻したので、temperature 0.0 の 14b では
    第55回（`fact_eval_dev25_20261203_v014.json`）と同じ答えになるはずである。
    ずれていれば戻し方を間違えている（運用メモ S6）。LLM は回さず、保存した結果を
    いまの数え方（v0.17）で数え直して比べる。
    """
    def recount(name: str) -> dict:
        path = ROOT / "docs" / "eval" / name
        return reclassify(
            json.loads(path.read_text(encoding="utf-8")), design="前段 v0.17"
        )

    before = recount("fact_eval_dev25_20261203_v014.json")
    after = recount("fact_eval_dev25_20261207_v017_baseline.json")

    for key in (
        "slipped",
        "slipped_strict",
        "correct",
        "correct_or_rescuable",
        "matched_values",
        "gold_values",
        "output_values",
        "conditions_total",
        "conditions_verbatim",
        "suggestion_hits",
        "suggestion_false_alarms",
        "verbatim_added",
        "errors_by_kind",
    ):
        assert before["summary"][key] == after["summary"][key], key
    # 合格の条件（P40）と目標（P43）の値そのもの
    assert after["summary"]["slipped"] == 0
    assert after["summary"]["correct_or_rescuable"] == 2
    assert after["summary"]["matched_values"] == 21
    assert after["summary"]["gold_values"] == 80
    # 件ごとに見ても、判定と出力の値が同じである
    def by_id(payload: dict) -> dict:
        return {item["gold_id"]: item for item in payload["items"]}

    def shape(values: list[dict]) -> list[str]:
        return sorted(json.dumps(v, ensure_ascii=False, sort_keys=True) for v in values)

    old_items, new_items = by_id(before), by_id(after)
    assert set(old_items) == set(new_items)
    for gold_id, old in old_items.items():
        new = new_items[gold_id]
        assert old["verdict"] == new["verdict"], gold_id
        assert shape(old["output"]) == shape(new["output"]), gold_id
