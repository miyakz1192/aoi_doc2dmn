"""値ごとに答える形(R11)・値の関係での矛盾の確かめ(R12)・配線の行を消さない(R13)の
単体テスト。承認済みの表だけの配線(R10)と、表ごとの値の一覧(R9)もここで確かめる。

実行時の設計書 v0.3。LLM は呼ばない。値の関係は**第96回 付録2 の承認済みのもの**
(`testdata/value_relations/value_relations_v1.json`)を読む。`registry/` や正解には
何も足さない。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.runtime.decide import decide, resolve_for_target, table_values_of, targets_of
from src.runtime.value_relations import attach_relations, load_value_relations
from src.runtime.values import (
    NO,
    UNKNOWN,
    YES,
    AnswerFormError,
    answers_for_table,
    approved_relations_of,
    contradictions_of,
    fill_by_relation,
    fill_other_answer,
    normalize_answer,
)
from src.runtime.wiring_set import (
    UnapprovedTableError,
    WiringConflictError,
    _merge_fact,
    load_wiring_set,
)
from src.stage3_frontstage.run_level_eval import load_compose_entries, teach_table
from src.stage3_generate.ir_schema import clause_ir_from_json
from src.stage3_generate.registry import Registry
from src.stage3_generate.run_ir_gold import load_action_ledger, merge_action_ledger
from src.stage3_generate.wiring_generator import (
    WiringOverwriteError,
    generate_wiring_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLD = REPO_ROOT / "testdata" / "ir_gold"
#: テスト用の作り物の承認者(関係そのものは承認済みのものを読む)
APPROVER = "テスト（作り物）"

MODEL = "overtime_assignment"
MINE = "decision_overtime_assignment"
OTHER = "decision_overtime_b"


# --------------------------------------------------------------------------
# 2つの条文が同じ fact を違う語で使う配線を組む
# --------------------------------------------------------------------------


def _second_clause_ir(first: dict) -> dict:
    """第21条第3項と同じ行為・同じモデルに、「妊産婦」を使う表を足す架空の条文。"""
    ir = copy.deepcopy(first)
    ir["clause_ref"] = "架空の条文 第99条（テスト用）"
    ir["clause_text"] = "妊産婦であって請求のあった者については、深夜労働に従事させない。"
    ir["target"] = {"dmn_model": MODEL, "entry_decision_id": OTHER}
    ir["facts"] = {
        "new_facts": [],
        "referenced_facts": ["worker_category", "exemption_request", "work_type"],
        "value_additions": {
            "worker_category": [{"value": "妊産婦", "approved_by": APPROVER}],
            "exemption_request": [{"value": "請求のあった", "approved_by": APPROVER}],
        },
    }
    table = ir["new_decision_tables"][0]
    table["decision_table_id"] = "dt_overtime_b"
    table["decision_id"] = OTHER
    table["decision_name"] = "深夜労働可否判定（テスト）"
    table["column_values"] = {
        "worker_category": ["妊産婦", "その他"],
        "exemption_request": ["請求のあった", "その他"],
        "work_type": ["深夜労働", "その他"],
    }
    table["rule_rows"] = [
        {
            "row_id": "id_r_b_1",
            "decision_table_id": "dt_overtime_b",
            "position": 1,
            "conditions": {
                "worker_category": "妊産婦",
                "exemption_request": "請求のあった",
                "work_type": "深夜労働",
            },
            "outputs": {"decision": "禁止", "reason_code": "test_prohibited"},
        },
        {
            "row_id": "id_r_b_2",
            "decision_table_id": "dt_overtime_b",
            "position": 2,
            "conditions": {
                "worker_category": "-",
                "exemption_request": "-",
                "work_type": "-",
            },
            "outputs": {"decision": "許可", "reason_code": "not_prohibited_combination"},
        },
    ]
    ir["level_determination"] = {
        "atomic_fact": {"covered": True, "new_primitives": []},
        "intermediate": [],
        "final": {
            "compared_table_id": "dt_overtime_assignment",
            "relation": "different_columns",
            "action": "new_table",
        },
    }
    return ir


def _bundles(tmp_path: Path, *, approved=True):
    """2つの条文の束を作る（書き出しはしない）。"""
    work = tmp_path / "wiring"
    work.mkdir(parents=True, exist_ok=True)
    registry = merge_action_ledger(
        Registry.load(REPO_ROOT / "registry" / "registry.json"),
        load_action_ledger(GOLD),
    )
    gold = json.loads((GOLD / "mhlw_r7dec_art21_3.json").read_text(encoding="utf-8"))
    out = []
    for index, payload in enumerate([gold["ir"], _second_clause_ir(gold["ir"])]):
        if approved:
            payload = dict(payload, human_review_status="approved")
        ir = clause_ir_from_json(payload)
        bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=work)
        # DMN は束ごとに書き出す（2つ目は1つ目の表も含んだ1枚になる）
        (work / f"{MODEL}.dmn").write_text(bundle.dmn_xml, encoding="utf-8")
        out.append(bundle)
        if index == 0:
            teach_table(registry, gold)
    return work, out


def _build(tmp_path: Path, *, relations=True, approved=True) -> Path:
    """2つの表（妊娠中の女性／妊産婦）が同じ行為に付いた配線を書き出す。

    2つの条文の最終判定が同じ DMN モデルにあるので、束の書き出し(`write_all`)を
    そのまま2回呼ぶと R13 で止まる。ここでは実行時に読む1枚の形(行の足し合わせ・
    fact の和集合)を手で書く。R13 そのものは別のテストで確かめる。
    """
    work, bundles = _bundles(tmp_path, approved=approved)
    routes: list[dict] = []
    facts: dict[str, dict] = {}
    for index, bundle in enumerate(bundles):
        routes.extend(bundle.routing_table["routes"])
        for fact in bundle.bindings["facts"]:
            facts[fact["variable"]] = (
                _merge_fact(facts[fact["variable"]], fact)
                if fact["variable"] in facts
                else dict(fact)
            )
        (work / f"clause{index}_registry.json").write_text(
            json.dumps(bundle.registry, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (work / f"{MODEL}_routing.json").write_text(
        json.dumps({"routes": routes}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work / f"{MODEL}_bindings.json").write_text(
        json.dumps({"dmn_model": MODEL, "facts": list(facts.values())},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return work


def _wiring(tmp_path: Path, *, relations=True, approved=True):
    wiring = load_wiring_set(
        _build(tmp_path, approved=approved),
        allow_unapproved=not approved,
    )
    if relations:
        # R12: 第96回 付録2 の承認済みの関係（妊産婦 ⊃ 妊娠中の女性 など）
        attach_relations(wiring, load_value_relations(root=REPO_ROOT))
    return wiring


def _answer(**over) -> dict:
    """用紙の形の答え（すべての値に「いいえ」を入れてから上書きする）。"""
    base = {
        "worker_category": {
            "妊娠中の女性": NO,
            "産後1年を経過しない女性労働者": NO,
            "18歳未満の者": NO,
            "妊産婦": NO,
            "その他": NO,
        },
        "exemption_request": {"請求した者": NO, "請求のあった": NO, "その他": NO},
        "work_type": {
            "時間外労働": NO,
            "休日労働": NO,
            "深夜労働": NO,
            "その他": NO,
        },
    }
    for variable, answers in over.items():
        base[variable] = dict(base[variable], **answers)
    return base


def _request(answers: dict) -> dict:
    return {
        "actor": "あおい",
        "action": "労働指示",
        "request_id": "test",
        "facts": answers,
    }


def _result(record: dict, decision_id: str) -> dict:
    return next(d for d in record["decisions"] if d["decision_id"] == decision_id)[
        "result"
    ]


# --------------------------------------------------------------------------
# R9: 表ごとの値の一覧と、用紙(すべての表の値の和集合)
# --------------------------------------------------------------------------


def test_the_wiring_carries_each_table_s_own_values(tmp_path):
    """層1の `column_values` が配線から読める（決定表のセルから逆算していない）。"""
    wiring = _wiring(tmp_path)
    assert wiring.values_of(MINE, "worker_category") == [
        "妊娠中の女性",
        "産後1年を経過しない女性労働者",
        "18歳未満の者",
        "その他",
    ]
    assert wiring.values_of(OTHER, "worker_category") == ["妊産婦", "その他"]


def test_the_form_lists_the_values_of_every_table_of_the_request(tmp_path):
    """R11(2): 用紙は、その要求で評価するすべての表の値を合わせたもの。"""
    wiring = _wiring(tmp_path)
    values = table_values_of(wiring, targets_of(wiring, "あおい", "労働指示"))
    assert values["worker_category"] == [
        "妊娠中の女性",
        "産後1年を経過しない女性労働者",
        "18歳未満の者",
        "妊産婦",
    ]
    assert "請求のあった" in values["exemption_request"]


# --------------------------------------------------------------------------
# R11: 値ごとに答える(入口の6行)
# --------------------------------------------------------------------------


def test_a_missing_answer_goes_to_a_person(tmp_path):
    """1行目: その表の値か「その他」に答えが無ければ、人に回す（欠け）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(worker_category={"妊娠中の女性": YES})
    del answers["worker_category"]["18歳未満の者"]
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "missing_fact_value"
    assert result["_missing_facts"] == ["worker_category"]


def test_a_declared_unknown_answer_goes_to_a_person(tmp_path):
    """1行目: 「分からない」も欠けと同じに扱い、内訳で分ける（R2）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(worker_category={"妊娠中の女性": UNKNOWN})
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "missing_fact_value"
    assert result["_unknown_declared"] == ["worker_category"]


def test_an_answer_for_a_word_not_on_the_form_goes_to_a_person(tmp_path):
    """2行目: 用紙に無い語への答えは、その fact を読む判定を人に回す。"""
    wiring = _wiring(tmp_path)
    answers = _answer(worker_category={"妊娠中の女性": YES, "＠知らない語＠": YES})
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "unknown_fact_value"
    assert result["_unlisted_answers"][0]["values"] == ["＠知らない語＠"]


def test_an_answer_with_no_yes_at_all_goes_to_a_person(tmp_path):
    """4行目: 「はい」が1つも無い答えは、矛盾として人に回す（R17 を切ったとき）。

    v0.7（R17）からは、値がすべて「いいえ」なら「その他」を機械で「はい」にするので、
    この行に当たるのは R17 を切ったときだけになる（第106回 パートA）。
    """
    wiring = _wiring(tmp_path)
    record = decide(_request(_answer()), wiring, fill_other=False)  # すべて「いいえ」
    result = _result(record, MINE)
    assert result["reason_code"] == "unknown_fact_value"
    assert result["_contradictions"][0]["kind"] == "no_yes"


def test_the_yes_values_of_that_table_are_passed(tmp_path):
    """5行目: その表の値の「はい」をすべて渡す（「その他」も「はい」なら足す）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "18歳未満の者": YES, "妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    mine = next(d for d in record["decisions"] if d["decision_id"] == MINE)
    assert mine["values_passed"]["worker_category"] == ["妊娠中の女性", "18歳未満の者"]
    # 「妊産婦」はこの表の値ではないので渡さない（ほかの表には渡る）
    other = next(d for d in record["decisions"] if d["decision_id"] == OTHER)
    assert other["values_passed"]["worker_category"] == ["妊産婦"]


def test_all_no_on_that_table_becomes_other(tmp_path):
    """6行目: その表の値がすべて「いいえ」で、ほかに「はい」があれば「その他」。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊産婦": YES, "妊娠中の女性": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    answers["worker_category"]["妊娠中の女性"] = NO
    answers["worker_category"]["妊産婦"] = NO
    answers["worker_category"]["その他"] = YES
    record = decide(_request(answers), wiring)
    mine = next(d for d in record["decisions"] if d["decision_id"] == MINE)
    assert mine["values_passed"]["worker_category"] == ["その他"]


def test_the_old_single_value_form_is_refused(tmp_path):
    """R11(5): 値を1つだけ渡す古い形は、passthrough では受け付けない。"""
    wiring = _wiring(tmp_path)
    record = decide(_request(dict(_answer(), worker_category="妊娠中の女性")), wiring)
    assert record["collected"]["bad_form"] == ["worker_category"]
    assert record["decision"] == "escalate"
    with pytest.raises(AnswerFormError):
        normalize_answer("妊娠中の女性")


def test_every_combination_is_evaluated_and_the_strictest_wins(tmp_path):
    """R11(b): 渡すものが複数なら、すべての組み合わせを評価して最も厳しい結論を採る。

    {妊娠中の女性・18歳未満の者} が「はい」、請求は「その他」、深夜労働 → 禁止
    （妊娠中の女性だけなら許可だが、18歳未満の者は請求がなくても深夜労働は禁止）。
    「妊産婦」も「はい」にするのは、承認済みの関係 42（妊産婦 ⊃ 妊娠中の女性）で
    必ず「はい」になる値だからである（「いいえ」のままだと矛盾として人に回る）。
    """
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "18歳未満の者": YES, "妊産婦": YES},
        exemption_request={"その他": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    mine = next(d for d in record["decisions"] if d["decision_id"] == MINE)
    assert mine["result"]["decision"] == "禁止"
    combos = mine["combinations"]
    assert len(combos) == 2
    assert {c["decision"] for c in combos} == {"許可", "禁止"}
    assert [c["decision"] for c in combos if c["chosen"]] == ["禁止"]


def test_both_tables_see_their_own_value_and_the_result_is_prohibited(tmp_path):
    """{妊産婦・妊娠中の女性} が「はい」、請求した者・請求のあった が「はい」、
    深夜労働 → 禁止（承認済みの関係 42・23 に反しない答え）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊産婦": YES, "妊娠中の女性": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    assert record["decision"] == "禁止"
    assert _result(record, MINE)["decision"] == "禁止"
    assert _result(record, OTHER)["decision"] == "禁止"


def test_one_more_yes_never_removes_a_prohibition(tmp_path):
    """「はい」を1つ足しても、その表の「はい」の値で出ていた禁止は消えない。"""
    wiring = _wiring(tmp_path)
    base = _answer(
        worker_category={"妊娠中の女性": YES, "妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    assert _result(decide(_request(base), wiring), MINE)["decision"] == "禁止"
    more = copy.deepcopy(base)
    more["worker_category"]["18歳未満の者"] = YES
    assert _result(decide(_request(more), wiring), MINE)["decision"] == "禁止"
    assert decide(_request(more), wiring)["decision"] == "禁止"


def test_the_overlapping_combination_is_not_allowed(tmp_path):
    """第94回の要点: {妊産婦・請求した者・深夜労働} が許可にならない。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊産婦": YES},
        exemption_request={"請求した者": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    assert record["decision"] != "許可"
    # 妊産婦だけが「はい」で妊娠中の女性が「いいえ」は、関係 42 に反するので人に回る
    assert record["decision"] == "escalate"


# --------------------------------------------------------------------------
# R12: 値の関係は、答えの矛盾を見つけることだけに使う
# --------------------------------------------------------------------------


def test_the_three_kinds_of_contradiction_go_to_a_person():
    """`distinct` が両方「はい」／`synonym` の答え違い／`includes` の向き違い。"""
    relations = [
        ("distinct", ("a", "b")),
        ("synonym", ("c", "d")),
        ("includes", ("広い", "狭い")),
    ]
    kinds = lambda answer: [  # noqa: E731
        c["kind"] for c in contradictions_of(answer, relations)
    ]
    assert kinds({"a": YES, "b": YES}) == ["distinct"]
    assert kinds({"a": YES, "b": NO}) == []
    assert kinds({"c": YES, "d": NO}) == ["synonym"]
    assert kinds({"c": YES, "d": YES}) == []
    assert kinds({"広い": NO, "狭い": YES}) == ["includes"]
    assert kinds({"広い": YES, "狭い": NO}) == []
    # 答えが無い値は確かめようがないので飛ばす
    assert kinds({"a": YES}) == []


def test_a_narrow_yes_with_a_broad_no_is_filled(tmp_path):
    """R16（v0.6 で R12 を改訂）: 狭い値が「はい」で広い値が「いいえ」なら補う。

    第96回〜第100回は、この形（42: 妊産婦 ⊃ 妊娠中の女性）を矛盾として人に回して
    いた。v0.6 からは広い値を「はい」に直してから判定に渡す。
    """
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES},  # 妊産婦は「いいえ」のまま
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert not result.get("_contradictions")
    assert record["decision"] == "禁止"
    # 補ったことが記録に残り、元の答えは書き換えられていない
    assert record["collected"]["filled_by_relation"] == [
        {
            "narrow": "妊娠中の女性",
            "broad": "妊産婦",
            "was": NO,
            "variable": "worker_category",
        }
    ]
    assert record["collected"]["values"]["worker_category"]["妊産婦"] == NO
    assert record["collected"]["filled_values"]["worker_category"]["妊産婦"] == YES


def test_the_fill_follows_the_four_rows(tmp_path):
    """R16 の4行を、関数そのもので固定する（広い値, 狭い値）の順。"""
    relations = [("includes", ("広い", "狭い"))]
    # 1行目: 狭い＝はい、広い＝いいえ・分からない → 広いを「はい」に直す
    for was in (NO, UNKNOWN):
        got, fills = fill_by_relation({"広い": was, "狭い": YES}, relations)
        assert got == {"広い": YES, "狭い": YES}
        assert fills == [{"narrow": "狭い", "broad": "広い", "was": was}]
    # 2行目: 広い値への答えが無い → 直さない（欠けとして人に回る）
    assert fill_by_relation({"狭い": YES}, relations) == ({"狭い": YES}, [])
    # 3行目: どちらも「はい」 → そのまま
    assert fill_by_relation({"広い": YES, "狭い": YES}, relations) == (
        {"広い": YES, "狭い": YES},
        [],
    )
    # 4行目: 狭い＝いいえ・分からない → そのまま（逆の向きには直さない）
    for got in (NO, UNKNOWN):
        assert fill_by_relation({"広い": NO, "狭い": got}, relations) == (
            {"広い": NO, "狭い": got},
            [],
        )
    # 別物・同義・「その他」は直さない
    assert fill_by_relation(
        {"a": NO, "b": YES}, [("distinct", ("a", "b")), ("synonym", ("a", "b"))]
    ) == ({"a": NO, "b": YES}, [])
    assert fill_by_relation(
        {"その他": NO, "狭い": YES}, [("includes", ("その他", "狭い"))]
    ) == ({"その他": NO, "狭い": YES}, [])


def test_the_fill_walks_the_chain():
    """R16: 広い値がさらに含まれるときは、たどって直す（産後8週間 → 産後1年 → 妊産婦）。"""
    relations = [
        ("includes", ("産後1年を経過しない女性労働者", "産後8週間を経過しない女性")),
        ("includes", ("妊産婦", "産後1年を経過しない女性労働者")),
    ]
    answer = {
        "妊産婦": NO,
        "産後1年を経過しない女性労働者": NO,
        "産後8週間を経過しない女性": YES,
    }
    got, fills = fill_by_relation(answer, relations)
    assert got["妊産婦"] == YES and got["産後1年を経過しない女性労働者"] == YES
    assert [f["broad"] for f in fills] == [
        "産後1年を経過しない女性労働者",
        "妊産婦",
    ]
    # 逆の順に並んでいても、たどって直す
    got2, fills2 = fill_by_relation(answer, list(reversed(relations)))
    assert got2 == got and len(fills2) == 2


def test_a_distinct_contradiction_after_the_fill_still_stops(tmp_path):
    """R16 で補った後に別物の矛盾が出たら、これまでどおり人に回す。"""
    wiring = _wiring(tmp_path)
    wiring.facts["worker_category"]["value_relations"].append(
        {
            "values": ["妊産婦", "18歳未満の者"],
            "relation": "distinct",
            "approved_by": APPROVER,
        }
    )
    answers = _answer(
        # 妊娠中＝はい（妊産婦は「いいえ」のまま）、18歳未満＝はい
        worker_category={"妊娠中の女性": YES, "18歳未満の者": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "unknown_fact_value"
    assert [c["kind"] for c in result["_contradictions"]] == ["distinct"]
    # 補ってから確かめている（補らなければ別物の矛盾は出ない）
    assert record["collected"]["filled_by_relation"][0]["broad"] == "妊産婦"


def test_an_unapproved_relation_is_not_filled(tmp_path):
    """承認者のいない関係では補わない（R16）。"""
    wiring = _wiring(tmp_path, relations=False)
    for fact in wiring.facts.values():
        fact["value_relations"] = [
            {
                "values": ["妊産婦", "妊娠中の女性"],
                "relation": "includes",
                "approved_by": None,
            }
        ]
    answers = _answer(
        worker_category={"妊娠中の女性": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    assert not record["collected"].get("filled_by_relation")


def test_the_fill_can_be_switched_off(tmp_path):
    """突き合わせ用に R16 を切れる（第102回 パートC・パートD）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring, fill_relations=False)
    result = _result(record, MINE)
    assert [c["kind"] for c in result["_contradictions"]] == ["includes"]
    assert not record["collected"].get("filled_by_relation")


def test_a_filled_broad_value_clears_the_declared_unknown(tmp_path):
    """R16: 補った結果「分からない」が無くなった fact は、人に回る一覧から外す。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "妊産婦": UNKNOWN},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    assert record["collected"]["declared_unknown"] == []
    assert record["decision"] == "禁止"


def test_a_broad_yes_with_a_narrow_no_does_not_stop(tmp_path):
    """RU7: 広い値だけが「はい」（妊産婦＝はい、妊娠中＝いいえ）は止めない。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    assert not _result(record, MINE).get("_contradictions")
    # 「妊産婦」を挙げているもう1つの表は禁止になるので、合成では禁止（安全側）
    assert record["decision"] == "禁止"


def test_two_distinct_values_answered_yes_stop_that_decision(tmp_path):
    """R12: 別物の組が両方「はい」なら人に回る（テスト用の作り物の関係で確かめる）。"""
    wiring = _wiring(tmp_path)
    wiring.facts["worker_category"]["value_relations"].append(
        {
            "values": ["妊娠中の女性", "18歳未満の者"],
            "relation": "distinct",
            "approved_by": APPROVER,
        }
    )
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "18歳未満の者": YES, "妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "unknown_fact_value"
    assert [c["kind"] for c in result["_contradictions"]] == ["distinct"]


def test_a_synonym_answered_differently_stops_that_decision(tmp_path):
    """R12: 同義（23: 請求のあった／請求した者）で答えが違えば人に回る。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": NO},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    result = _result(record, MINE)
    assert result["reason_code"] == "unknown_fact_value"
    assert [c["kind"] for c in result["_contradictions"]] == ["synonym"]


def test_an_unapproved_relation_is_not_used(tmp_path):
    """承認者のいない関係は使わない（未確認と同じ）。"""
    wiring = _wiring(tmp_path, relations=False)
    for fact in wiring.facts.values():
        fact["value_relations"] = [
            {"values": ["妊産婦", "妊娠中の女性"], "relation": "includes",
             "approved_by": None}
        ]
    answers = _answer(
        worker_category={"妊産婦": YES},
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring)
    # 関係を使わないので矛盾にはならず、表ごとの値で評価される（もう1つの表が禁止）
    assert record["decision"] == "禁止"
    assert not _result(record, MINE).get("_contradictions")


def test_relations_only_add_escalations(tmp_path):
    """R12: 関係を入れても、人に回った件のほかは結論が変わらない。"""
    cases = [
        _answer(
            worker_category={"妊娠中の女性": YES, "妊産婦": YES},
            exemption_request={"請求した者": YES, "請求のあった": YES},
            work_type={"深夜労働": YES},
        ),
        _answer(
            worker_category={"18歳未満の者": YES},
            exemption_request={"その他": YES},
            work_type={"深夜労働": YES},
        ),
        _answer(
            worker_category={"妊産婦": YES},
            exemption_request={"請求した者": YES},
            work_type={"深夜労働": YES},
        ),
        _answer(
            worker_category={"その他": YES},
            exemption_request={"その他": YES},
            work_type={"その他": YES},
        ),
    ]
    with_relations = _wiring(tmp_path / "with")
    without = _wiring(tmp_path / "without", relations=False)
    changed = 0
    for answers in cases:
        got = decide(_request(answers), with_relations)
        base = decide(_request(answers), without)
        if got["decision"] == base["decision"]:
            continue
        # 違ってよいのは「人に回った」側だけ
        assert got["decision"] == "escalate", (got["decision"], base["decision"])
        changed += 1
    assert changed >= 1


def test_the_approved_relations_are_the_43_pairs():
    """付録2 の43組が読める（同義1・広い値7・別物13・重なる22）。"""
    relations = load_value_relations(root=REPO_ROOT)
    kinds: dict[str, int] = {}
    for items in relations.values():
        for item in items:
            kinds[item["relation"]] = kinds.get(item["relation"], 0) + 1
            assert item["approved_by"] == "Kazuhiro"
    assert kinds == {"synonym": 1, "includes": 7, "distinct": 13, "overlap": 22}


# --------------------------------------------------------------------------
# R11(3) の表そのもの(入口の関数)と、(h)「その他もある」
# --------------------------------------------------------------------------


def test_answers_for_table_follows_the_six_rows():
    """入口の6行を、関数そのもので固定する。"""
    listed = ["合意した相手", "その他"]
    form = ["合意した相手", "他者"]
    full = {"合意した相手": NO, "他者": NO, "その他": NO}
    # 1行目: 答えが無い／分からない
    assert answers_for_table({"合意した相手": YES}, listed, form).missing == ["その他"]
    assert answers_for_table(
        dict(full, **{"合意した相手": UNKNOWN}), listed, form
    ).unknown_declared == ["合意した相手"]
    # 2行目: 用紙に無い語
    assert answers_for_table(
        dict(full, **{"＠知らない語＠": YES}), listed, form
    ).unlisted == ["＠知らない語＠"]
    # 4行目: 「はい」が1つも無い
    assert answers_for_table(full, listed, form).contradictions[0]["kind"] == "no_yes"
    # 5行目: その表の値の「はい」（「その他」も「はい」なら足す）
    got = answers_for_table(dict(full, **{"合意した相手": YES}), listed, form)
    assert got.values == ["合意した相手"] and got.ok
    got = answers_for_table(
        dict(full, **{"合意した相手": YES, "その他": YES}), listed, form
    )
    assert got.values == ["合意した相手", "その他"]
    # 6行目: その表の値はすべて「いいえ」で、ほかに「はい」がある
    assert answers_for_table(dict(full, **{"他者": YES}), listed, form).values == [
        "その他"
    ]


def test_sharing_with_an_agreed_partner_and_others_is_not_allowed():
    """共有相手が「合意した相手」と「その他」の両方「はい」なら、許可にしない。

    条文が「合意した相手に限る」と書くと、禁止の行のセルは補集合（予約語
    「その他」）になる（P48）。必要な側の値だけを「はい」と答えても、対象外の相手にも
    同時に当てはまるなら、組み合わせのどれかが禁止の行に当たる（R11(b)）。
    """
    from src.runtime.scenarios import gold_table_result, group_value_lists

    registry = Registry.load(REPO_ROOT / "registry" / "registry.json")
    entries = load_compose_entries(registry, root=REPO_ROOT)
    entry = next(
        e for e in entries if e["gold_id"] == "ipa_secguide_v4_5_6_share"
    )
    group = [e for e in entries if e["action"] == entry["action"]]
    form = group_value_lists(group)
    answers = {}
    for column in entry["columns"]:
        answers[column.variable] = {
            v: NO for v in form.get(column.variable, column.values)
        }
        answers[column.variable]["その他"] = NO
    # 社外秘の情報ファイルを、合意した相手に共有する（必要な側の値が「はい」）
    for column in entry["columns"]:
        for value in column.values:
            if value != "その他":
                answers[column.variable][value] = YES
                break
    allowed = gold_table_result(entry, answers, {}, form)
    assert allowed["decision"] == "許可"
    # 「その他」（合意していない相手）にも同時に当てはまる → 許可にならない
    answers["share_partner"]["その他"] = YES
    got = gold_table_result(entry, answers, {}, form)
    assert got["decision"] != "許可"


def test_the_entry_passes_comparison_columns_as_one_value(tmp_path):
    """比較型の列は値を1つ渡す（値ごとに答えない。D59）。"""
    wiring = _wiring(tmp_path)
    wiring.facts["work_type"] = dict(
        wiring.facts["work_type"], primitive="fuzzy_match_name"
    )
    answers = dict(
        _answer(
            worker_category={"妊娠中の女性": YES, "妊産婦": YES},
            exemption_request={"請求した者": YES, "請求のあった": YES},
        ),
        work_type="深夜労働",
    )
    values = resolve_for_target(
        wiring,
        wiring.model_of(MODEL),
        MINE,
        _collected(wiring, answers),
        table_values_of(wiring, targets_of(wiring, "あおい", "労働指示")),
    )
    assert values.passed["work_type"] == ["深夜労働"]
    assert not values.stopped


def _collected(wiring, answers):
    from src.runtime.decide import collect_values

    return collect_values(
        {"facts": answers},
        wiring,
        list(answers),
        table_values_of(wiring, targets_of(wiring, "あおい", "労働指示")),
    )


# --------------------------------------------------------------------------
# A4: 束の間の和集合と、食い違いでの停止
# --------------------------------------------------------------------------


def test_the_bundles_are_merged_as_a_union():
    """同じ fact の値・同義語・関係は和集合にする（「その他」は末尾）。"""
    first = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["a", "その他"],
        "value_aliases": [{"alias": "A", "value": "a", "approved_by": "人"}],
        "value_relations": [
            {"values": ["a", "b"], "relation": "distinct", "approved_by": "人"}
        ],
    }
    second = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["b", "その他"],
        "value_aliases": [{"alias": "B", "value": "b", "approved_by": "人"}],
        "value_relations": [
            {"values": ["a", "c"], "relation": "synonym", "approved_by": "人"}
        ],
    }
    merged = _merge_fact(first, second)
    assert merged["possible_values"] == ["a", "b", "その他"]
    assert sorted(a["alias"] for a in merged["value_aliases"]) == ["A", "B"]
    assert len(merged["value_relations"]) == 2


@pytest.mark.parametrize(
    "second",
    [
        {
            "variable": "x",
            "primitive": "passthrough",
            "possible_values": ["a"],
            "value_aliases": [{"alias": "A", "value": "b", "approved_by": "人"}],
        },
        {
            "variable": "x",
            "primitive": "passthrough",
            "possible_values": ["a"],
            "value_relations": [
                {"values": ["a", "b"], "relation": "synonym", "approved_by": "人"}
            ],
        },
        {"variable": "x", "primitive": "fuzzy_match_name", "possible_values": ["a"]},
    ],
)
def test_a_conflict_between_bundles_stops(second):
    """同じ語・同じ組・プリミティブに食い違う内容があれば止める。"""
    first = {
        "variable": "x",
        "primitive": "passthrough",
        "possible_values": ["a", "b"],
        "value_aliases": [{"alias": "A", "value": "a", "approved_by": "人"}],
        "value_relations": [
            {"values": ["a", "b"], "relation": "distinct", "approved_by": "人"}
        ],
    }
    with pytest.raises(WiringConflictError):
        _merge_fact(first, second)


def test_the_approved_relations_are_read_from_the_bindings(tmp_path):
    """承認済みの関係はバインディング設定から読む（向きも保つ）。"""
    wiring = _wiring(tmp_path)
    got = approved_relations_of(wiring.facts["worker_category"])
    assert ("includes", ("妊産婦", "妊娠中の女性")) in got


# --------------------------------------------------------------------------
# R10: 承認済みの表だけを配線に入れる
# --------------------------------------------------------------------------


def test_an_unapproved_table_stops_the_wiring(tmp_path):
    """承認済みでない表がある配線は、読み込みの時点で止まる（R10）。"""
    work = _build(tmp_path, approved=False)
    with pytest.raises(UnapprovedTableError) as excinfo:
        load_wiring_set(work)
    assert MINE in str(excinfo.value)
    # 指定したときだけ通る。どの表が未承認かは記録に残る
    wiring = load_wiring_set(work, allow_unapproved=True)
    assert [u["decision_id"] for u in wiring.unapproved]
    assert all(u["human_review_status"] == "pending" for u in wiring.unapproved)


def test_approved_tables_load_without_the_exception(tmp_path):
    """承認済みの表だけの配線は、指定なしで読める（R10）。"""
    wiring = _wiring(tmp_path)
    assert wiring.unapproved == []
    assert wiring.review_status[MINE] == "approved"


# --------------------------------------------------------------------------
# R13: 配線の行を黙って消さない
# --------------------------------------------------------------------------


def test_two_clauses_in_one_dmn_model_stop_the_write(tmp_path):
    """2つの条文の最終判定を同じ DMN モデルに入れると、書き出しで止まる（R13）。"""
    work, bundles = _bundles(tmp_path)
    bundles[0].write_all(work, MODEL, registry_basename="clause0")
    with pytest.raises(WiringOverwriteError) as excinfo:
        bundles[1].write_all(work, MODEL, registry_basename="clause1")
    assert MINE in str(excinfo.value)


def test_rebuilding_the_same_clause_passes(tmp_path):
    """同じ判定の行の作り直しは通す（D16）。"""
    work, bundles = _bundles(tmp_path)
    bundles[0].write_all(work, MODEL, registry_basename="clause0")
    bundles[0].write_all(work, MODEL, registry_basename="clause0")


def test_the_aoi_wiring_does_not_stop(tmp_path):
    """あおいの配線（受け入れ経路のフィクスチャ）は R13 で止まらない。"""
    from tests import test_acceptance_paths as A

    ir = A.level2_ir.__wrapped__()
    registry = A.aoi_registry.__wrapped__()
    bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=A.DMN_DIR)
    bundle.write_all(tmp_path, ir.target.dmn_model)
    bundle.write_all(tmp_path, ir.target.dmn_model)


# --------------------------------------------------------------------------
# パートC: 承認済みの正解から組む配線
# --------------------------------------------------------------------------


def test_the_gold_answers_become_an_approved_ir():
    """承認済みの正解から組んだ IR は、列ごとの値と承認の印を持つ（R9・R10）。"""
    from src.runtime.gold_wiring import gold_ir_payload, set_approvals
    from src.stage3_frontstage.run_frontstage import (
        REGISTRY_PATH,
        RUN_SETS,
        load_run_items,
    )

    registry = Registry.load(REPO_ROOT / REGISTRY_PATH)
    items = {i["gold"]["gold_id"]: i for i in load_run_items(root=REPO_ROOT)}
    item = items["ipa_secguide_v4_6_9_timeout"]
    payload = gold_ir_payload(item["gold"], item["row_answer"], registry)
    table = payload["new_decision_tables"][0]
    # 第2要素の正解の値が、そのまま列ごとの値になっている（セルから逆算していない）
    assert table["column_values"]
    for column, values in table["column_values"].items():
        assert values, column
    # 正解ファイルの承認の記録を写す（件ごと、または正解ファイルの _meta）
    approvals = set_approvals(RUN_SETS, REPO_ROOT)
    assert approvals["dev25"] and approvals["holdout12"]


# --------------------------------------------------------------------------
# パートB5: 人が確認する値の組の件数の数え方
# --------------------------------------------------------------------------


def test_every_pair_blocked_at_least_one_scenario():
    """43組すべてが、第94回の結果で1件以上のシナリオを止めていた（索引の誤りを直した）。

    第94回は索引を `(value_a, value_b)` の順で作り、引くときは `(min, max)` の順で
    引いていたため、順が逆の21組が見つからず0件と数えていた。
    """
    from src.runtime.value_pairs import count_blocked, pairs_to_confirm
    from src.stage3_frontstage.run_level_eval import compose_ledger

    registry = Registry.load(REPO_ROOT / "registry" / "registry.json")
    entries = load_compose_entries(registry, root=REPO_ROOT)
    ledger = compose_ledger(registry, entries)
    parents = {a["name"]: a.get("parent") for a in ledger}

    def ancestors(action: str) -> list[str]:
        out: list[str] = []
        seen = {action}
        current = parents.get(action)
        while current and current not in seen:
            out.append(current)
            seen.add(current)
            current = parents.get(current)
        return out

    pairs = pairs_to_confirm(entries, ancestors, root=REPO_ROOT)
    assert len(pairs) == 43
    counted = count_blocked(
        pairs,
        REPO_ROOT / "docs" / "eval"
        / "runtime_scenarios_20261224_v02_dev37_approved.json",
    )
    assert all(p["scenarios_blocked"] >= 1 for p in counted)


# --------------------------------------------------------------------------
# 第102回 パートD: R16 で失う歯止めの数え方（参考の道具）
# --------------------------------------------------------------------------


def test_every_yes_no_combination_of_one_fact_is_tried():
    """1項目の答えを「はい／いいえ」のすべての組み合わせに変える（元のままも1通り）。"""
    from src.runtime.answer_flips import yes_no_cases

    answers = {
        "x": {"a": YES, "b": NO, "その他": NO},
        "y": {"c": YES, "その他": NO},
        "name_match": "一致",  # 比較型は対象外
    }
    cases = yes_no_cases(answers)
    assert len(cases) == 2**3 + 2**2
    assert sum(1 for c in cases if c["same_as_source"]) == 2
    # 変えた項目以外の答えはそのまま
    assert all(c["facts"]["name_match"] == "一致" for c in cases)
    assert {c["variable"] for c in cases} == {"x", "y"}
    # 値が多い項目は数えない（組み合わせが増えすぎるため）
    wide = {"x": {str(i): NO for i in range(8)}}
    assert yes_no_cases(wide) == []


def test_the_expected_side_fills_the_same_way():
    """期待する側の補い方（別に書いてある。K177）が、実行時の補い方と同じになる。"""
    from src.runtime.scenarios import fill_expected

    relations = {
        "worker_category": [
            ("includes", ("妊産婦", "産後1年")),
            ("includes", ("産後1年", "産後8週間")),
            ("distinct", ("妊産婦", "18歳未満の者")),
        ]
    }
    cases = [
        {"妊産婦": NO, "産後1年": NO, "産後8週間": YES, "その他": NO},
        {"妊産婦": UNKNOWN, "産後1年": YES, "産後8週間": NO, "その他": NO},
        {"妊産婦": YES, "産後1年": NO, "産後8週間": NO, "その他": NO},
        {"産後1年": YES, "産後8週間": YES},  # 広い値への答えが無い
    ]
    for answer in cases:
        mine, _ = fill_by_relation(answer, relations["worker_category"])
        theirs = fill_expected({"worker_category": answer}, relations)
        assert theirs["worker_category"] == mine, answer
    # 比較型の答え（値1つ）はそのまま通す
    assert fill_expected({"name_match": "一致"}, relations)["name_match"] == "一致"



# --------------------------------------------------------------------------
# R17: 値がすべて「いいえ」なら「その他」を「はい」にする(第106回 パートA)
# --------------------------------------------------------------------------

#: R17 の確かめに使う用紙の値(「その他」は関数の中で足される)
_R17_VALUES = ["時間外労働", "休日労働", "深夜労働"]


def test_the_other_fill_follows_the_five_rows():
    """表の5行（直す1行と、直さない4行）を固定する。"""
    all_no = {v: NO for v in _R17_VALUES}
    # 1行目: すべて「いいえ」で「その他」が「いいえ」→ 直す
    out, fill = fill_other_answer(dict(all_no, **{"その他": NO}), _R17_VALUES)
    assert out["その他"] == YES
    assert fill == {"value": "その他", "was": NO}
    # 1行目: 「その他」が「分からない」→ 直す
    out, fill = fill_other_answer(dict(all_no, **{"その他": UNKNOWN}), _R17_VALUES)
    assert out["その他"] == YES and fill["was"] == UNKNOWN
    # 2行目: 「その他」がすでに「はい」→ そのまま
    out, fill = fill_other_answer(dict(all_no, **{"その他": YES}), _R17_VALUES)
    assert fill is None and out["その他"] == YES
    # 3行目: 「その他」への答えが無い → 直さない(欠けとして人に回す)
    out, fill = fill_other_answer(dict(all_no), _R17_VALUES)
    assert fill is None and "その他" not in out
    # 4行目: 「はい」が1つ以上ある → 本人の答えのまま
    out, fill = fill_other_answer(
        dict(all_no, **{"深夜労働": YES, "その他": NO}), _R17_VALUES
    )
    assert fill is None and out["その他"] == NO
    # 5行目: 「分からない」や答えの無い値がある（「はい」は無い）→ 直さない
    out, fill = fill_other_answer(
        dict(all_no, **{"休日労働": UNKNOWN, "その他": NO}), _R17_VALUES
    )
    assert fill is None and out["その他"] == NO
    short = {"時間外労働": NO, "その他": NO}  # 深夜労働・休日労働の答えが無い
    out, fill = fill_other_answer(short, _R17_VALUES)
    assert fill is None and out["その他"] == NO


def test_an_answer_for_a_word_not_on_the_form_is_not_filled():
    """用紙に無い語への答えがある項目は、これまでどおり直さない（人に回す）。"""
    answer = {v: NO for v in _R17_VALUES}
    answer["その他"] = NO
    answer["＠知らない語＠"] = NO
    out, fill = fill_other_answer(answer, _R17_VALUES)
    assert fill is None and out["その他"] == NO


def test_the_other_fill_does_not_change_the_original(tmp_path):
    """R17: 補ったことは記録に残し、元の答えは書き換えない。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )  # worker_category はすべて「いいえ」
    record = decide(_request(answers), wiring)
    collected = record["collected"]
    assert collected["filled_other"] == [
        {"value": "その他", "was": NO, "variable": "worker_category"}
    ]
    # 元の答えは `values` に残り、補った後の答えは別に持つ
    assert collected["values"]["worker_category"]["その他"] == NO
    assert collected["filled_values"]["worker_category"]["その他"] == YES
    # 「はい」が1つも無い矛盾では止まらない
    result = _result(record, MINE)
    assert result.get("_contradictions", []) == []
    assert result.get("reason_code") != "unknown_fact_value"


def test_the_other_fill_can_be_switched_off(tmp_path):
    """切り替えの口は R16 と別に持つ（突き合わせ用）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
    )
    record = decide(_request(answers), wiring, fill_other=False)
    assert not record["collected"].get("filled_other")
    assert _result(record, MINE)["_contradictions"][0]["kind"] == "no_yes"
    # R16 を切っても R17 は働く（口が別であること）
    record = decide(_request(answers), wiring, fill_relations=False)
    assert record["collected"]["filled_other"]


def test_the_two_fills_work_together(tmp_path):
    """R16 のあとに R17 を当てる（広い値を補ってから「その他」を見る）。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        worker_category={"妊娠中の女性": YES, "妊産婦": NO},  # R16 が「妊産婦」を補う
        exemption_request={"請求した者": YES, "請求のあった": YES},
    )  # work_type はすべて「いいえ」→ R17 が「その他」を補う
    record = decide(_request(answers), wiring)
    collected = record["collected"]
    assert [f["broad"] for f in collected["filled_by_relation"]] == ["妊産婦"]
    assert [f["variable"] for f in collected["filled_other"]] == ["work_type"]
    # R16 が補った項目は、「はい」があるので R17 の対象にならない
    assert collected["filled_values"]["worker_category"]["その他"] == NO
    assert collected["filled_values"]["work_type"]["その他"] == YES


def test_a_filled_other_clears_the_declared_unknown(tmp_path):
    """R17: 「その他」が「分からない」だけだった項目は、人に回る一覧から外れる。"""
    wiring = _wiring(tmp_path)
    answers = _answer(
        exemption_request={"請求した者": YES, "請求のあった": YES},
        work_type={"深夜労働": YES},
        worker_category={"その他": UNKNOWN},
    )
    record = decide(_request(answers), wiring)
    assert record["collected"]["declared_unknown"] == []
    assert record["collected"]["filled_other"][0]["was"] == UNKNOWN
