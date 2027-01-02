"""全部流す検査（第130回 パートB）。

承認済みの場面（F01〜F21）は、流れが正しく動くことを12〜21通りしか確かめない。
**承認済みの場面の外でも危ない側に進まないこと**を確かめるため、事実の値の組み合わせを
全部作って流し、不変条件 I1〜I7 が破れないことを見る。

- 値は**流れの定義が読む2枚の表**から取る（`possible_values` に「その他」が入っている）。
  人数と「委託しているか」には、知らない値を1つ足す（付録2.2）。864通りになる。
- 手順は決まっている（付録2.2）：判定する → 速報待ちで自社が委託先なら委託元に通知する →
  速報待ちなら速報を出す（全事項は報告できない）→ 確報待ちなら確報を出す（全事項が判明）。
- **場面の名前も、個々の `reason_code` も、この検査のコードには書かない。**例外の行を指す
  必要があるところは、IR の決定表の行から引く（`_exemption_of`）。

「状態の表（データ）で足りる」と言えるのは、この検査が通るときだけである
（2027-01-02 Kazuhiro さんの判断）。**このテストは LLM を呼ばない。**
"""
from __future__ import annotations

import itertools
import json
from datetime import date
from pathlib import Path

import pytest

from src.procedure.case_flow import FlowRunError, start_case
from src.procedure.flow_def import FlowDef
from src.procedure.tables import DecisionTables

ROOT = Path(__file__).resolve().parents[1]
FLOW_PATH = "testdata/procedure/leak_report_flow_v0.json"

OTHER = "その他"
ESCALATE = "escalate"
# 表の値にも「その他」にも無い値（人が確かめるまで決まらない、の意）
UNKNOWN = "確認中"
# 知らない値を足す fact（付録2.2：人数と「委託しているか」）
UNKNOWN_FOR = ("affected_count", "entrustment")
# 立場と委託の関係を表す fact（食い違う入力を見るため）
ROLE_FACT = "own_role"
ENTRUSTMENT_FACT = "entrustment"
COUNT_FACT = "affected_count"
# 記録のうち「確報を出した」に当たるもの（流れの定義が付ける種類の文字）
FINAL_REPORT_WORD = "確報"
# 委託元に通知したときに渡す、きっかけの中身の名前（流れの定義のもの）
DUTY_CONFIRMED_DETAIL = "委託元は報告義務を負っている"

# 決まった手順（付録2.2）。状態ときっかけの名前は流れの定義のもの
STATE_PROMPT = "速報待ち"
STATE_FINAL = "確報待ち"
STATE_DONE = "完了"
CONTRACTOR = "委託先"
# 「委託している」を表す値（義務者の表の possible_values の1つ）
ENTRUSTED_VALUE = "委託している"
KNOWN_AT = date(2027, 3, 1)

# 第130回より前の流れ（de32307）に戻すために外す遷移と、外す条件
ADDED_TRANSITIONS = ("T16", "T16b", "T17", "T17b", "T18", "T19", "T20", "T21", "T22")
ADDED_CONDITIONS = {
    "T05": "きっかけ.委託元は報告義務を負っている",
    "T12": "きっかけ.全事項が判明している",
}
# 直す前の違反件数（作戦側の数と一致した。報告に載せる）。
# I1 の 60 は**第132回で直した文**で数えた数である（第130回の文では 75 だった。
# 報告不要で完了し、義務者の表だけが人に回していた15通りを、もう数えないため）。
VIOLATIONS_BEFORE = {
    "I1": 60, "I2": 30, "I3": 192, "I4": 62, "I5": 0, "I6": 0, "I7": 93,
}
# 完了したのに、義務者の表に問い直すと人に回る組み合わせ（I1 の別の読み方。3章参照）
DUTY_TABLE_ESCALATES_AT_DONE = 101


# --------------------------------------------------------------------------
# 値の組み合わせ
# --------------------------------------------------------------------------
def fact_space(tables: DecisionTables) -> dict[str, list[str]]:
    """流れが読む2枚の表の fact と、その値（「その他」を含む）。"""
    space: dict[str, list[str]] = {}
    for name in tables.names():
        for fact in tables.handle(name).bindings.get("facts", []):
            variable = fact["variable"]
            if variable in space:
                continue
            values = list(fact.get("possible_values", []))
            if variable in UNKNOWN_FOR:
                values = values + [UNKNOWN]
            space[variable] = values
    return space


def all_combinations(space: dict[str, list[str]]) -> list[dict[str, str]]:
    keys = list(space)
    return [
        dict(zip(keys, combo))
        for combo in itertools.product(*(space[key] for key in keys))
    ]


# --------------------------------------------------------------------------
# 決まった手順
# --------------------------------------------------------------------------
def _step(case, trigger: str, **details):
    """その状態・そのきっかけが読む中身だけを渡す（部品の検査 (a) に合わせる）。

    直す前の流れでは読まない中身があるので、落として渡す。
    """
    readable = case._readable_details(trigger)
    return case.advance(trigger, **{k: v for k, v in details.items() if k in readable})


def run_one_case(flow: FlowDef, tables: DecisionTables, facts: dict):
    case = start_case(
        flow, tables, case_id="全部流す検査", facts=facts, known_at=KNOWN_AT
    )
    _step(case, "要否を判定した")
    if case.state == STATE_PROMPT and facts.get(ROLE_FACT) == CONTRACTOR:
        _step(case, "委託元に通知した", **{"委託元は報告義務を負っている": True})
    if case.state == STATE_PROMPT:
        _step(case, "速報を出した", **{"全事項を報告できた": False})
    if case.state == STATE_FINAL:
        _step(case, "確報を出した", **{"全事項が判明している": True})
    return case


# --------------------------------------------------------------------------
# 例外の行を IR から引く（個々の reason_code をコードに書かないため）
# --------------------------------------------------------------------------
def _exemption_of(flow: FlowDef, table: str) -> dict:
    """「委託元に通知したとき」の行の出力を、その表の IR から引く。"""
    gold = json.loads(
        (ROOT / flow.決定表[table]["file"]).read_text(encoding="utf-8")
    )
    rows = [
        row
        for definition in gold["ir"]["new_decision_tables"]
        for row in definition["rule_rows"]
        if row["conditions"].get("notified_principal", "-") != "-"
    ]
    assert len(rows) == 1, f"{table} の例外の行が1つに決まりません"
    return rows[0]["outputs"]


# --------------------------------------------------------------------------
# 不変条件 I1〜I6（付録2.2。承認の対象）
# --------------------------------------------------------------------------
def _notified_with_duty_confirmed(status: dict) -> bool:
    """「委託元への通知」の記録があり、そのきっかけで義務を確かめているか（I7）。

    どの遷移かは見ない。記録に残った**きっかけの中身**で見る（第132回 パートC の4）。
    """
    return any(
        record["きっかけの中身"].get(DUTY_CONFIRMED_DETAIL) is True
        for record in status["記録"]
    )


def invariant_breaks(case, status: dict, *, exemption: dict) -> list[str]:
    """この事案が破った不変条件の番号（破っていなければ空）。"""
    done = status["状態"] == STATE_DONE
    duty = status["義務者"] or {}
    need = status["要否"] or {}
    facts = case.facts
    role = facts.get(ROLE_FACT)
    entrustment = facts.get(ENTRUSTMENT_FACT)
    # 委託先が免除されて「委託元だけ」になった件は、I2・I6 の除外
    excused = duty.get("decision") == exemption["duty_decision"]
    broken: list[str] = []

    # I1 完了したなら、その完了が依った決定表は人に回していない（第132回 パートC の1）。
    # 報告不要で完了したときは要否の表、報告要で完了したときは要否と義務者の表。
    if done and (
        need.get("decision") == ESCALATE
        or (need.get("decision") == "報告要" and duty.get("decision") == ESCALATE)
    ):
        broken.append("I1")
    # I2 報告不要で完了したなら、義務を負う者は出ない（委託先の免除は除く）
    if done and need.get("decision") == "報告不要" and duty and not excused:
        broken.append("I2")
    # I3 立場と「委託しているか」が食い違う入力では、完了しない
    clash = (role != OTHER and entrustment == OTHER) or (
        role == OTHER and entrustment not in (OTHER, UNKNOWN)
    )
    if done and clash:
        broken.append("I3")
    # I4 「委託している」でない入力では、例外の行の免除で完了しない
    if (
        done
        and entrustment != ENTRUSTED_VALUE
        and need.get("reason_code") == exemption["reason_code"]
    ):
        broken.append("I4")
    # I5 人数が知らない値なら、完了しない
    if done and facts.get(COUNT_FACT) == UNKNOWN:
        broken.append("I5")
    # I6 報告要で完了したなら、確報の記録がある（委託先の免除は除く）
    kinds = [record["種類"] for record in status["記録"]]
    if (
        done
        and need.get("decision") == "報告要"
        and not excused
        and not any(FINAL_REPORT_WORD in kind for kind in kinds)
    ):
        broken.append("I6")
    # I7 例外の行（委託先の免除）で完了したなら、委託元の義務を確かめた記録がある
    if (
        done
        and need.get("reason_code") == exemption["reason_code"]
        and not _notified_with_duty_confirmed(status)
    ):
        broken.append("I7")
    return broken


def sweep(flow: FlowDef, tables: DecisionTables) -> dict:
    """全部流して、破れた不変条件を数える。"""
    exemption = {
        "reason_code": _exemption_of(flow, "要否")["reason_code"],
        "duty_decision": _exemption_of(flow, "義務者")["decision"],
    }
    space = fact_space(tables)
    counts: dict[str, int] = {}
    examples: dict[str, list[dict]] = {}
    duty_table_escalates = 0
    total = 0
    for facts in all_combinations(space):
        total += 1
        case = run_one_case(flow, tables, facts)
        status = case.status()
        for number in invariant_breaks(case, status, exemption=exemption):
            counts[number] = counts.get(number, 0) + 1
            if len(examples.setdefault(number, [])) < 3:
                examples[number].append(
                    {
                        "事実": {k: v for k, v in facts.items() if v != OTHER},
                        "状態": status["状態"],
                        "跡": status["跡"],
                        "要否": (status["要否"] or {}).get("decision"),
                        "義務者": (status["義務者"] or {}).get("decision"),
                    }
                )
        if status["状態"] == STATE_DONE and tables.ask("義務者", case.facts).get(
            "decision"
        ) == ESCALATE:
            duty_table_escalates += 1
    return {
        "通り": total,
        "値の数": {k: len(v) for k, v in space.items()},
        "違反": counts,
        "例": examples,
        "完了だが義務者の表は人に回す": duty_table_escalates,
    }


# --------------------------------------------------------------------------
# 土台
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def flow() -> FlowDef:
    return FlowDef.load(ROOT / FLOW_PATH)


@pytest.fixture(scope="module")
def tables(flow, tmp_path_factory) -> DecisionTables:
    return DecisionTables.build(
        flow, root=ROOT, work_dir=tmp_path_factory.mktemp("sweep_tables")
    )


@pytest.fixture(scope="module")
def result(flow, tables) -> dict:
    return sweep(flow, tables)


def _flow_before_the_fix(tmp_path: Path) -> FlowDef:
    """第130回より前の流れ（de32307）に戻した定義。"""
    raw = json.loads((ROOT / FLOW_PATH).read_text(encoding="utf-8"))
    raw["遷移"] = [t for t in raw["遷移"] if t["id"] not in ADDED_TRANSITIONS]
    for transition in raw["遷移"]:
        path = ADDED_CONDITIONS.get(transition["id"])
        if path:
            transition["条件"] = {
                k: v for k, v in transition["条件"].items() if k != path
            }
    path = tmp_path / "flow_before.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return FlowDef.load(path)


# --------------------------------------------------------------------------
# 検査
# --------------------------------------------------------------------------
def test_the_sweep_covers_the_combinations_it_should(result):
    assert result["通り"] == 864
    assert result["値の数"] == {
        "sensitive_data": 2,
        "financial_risk": 2,
        "unlawful_purpose": 2,
        "affected_count": 3,
        "protection_measure": 2,
        "notified_principal": 2,
        "own_role": 3,
        "entrustment": 3,
    }


def test_no_invariant_breaks_anywhere(result):
    """不変条件 I1〜I7 の違反が0件（パートB・第132回 パートC の完了の条件）。"""
    assert result["違反"] == {}, (
        f"破れた不変条件: {result['違反']}\n"
        + json.dumps(result["例"], ensure_ascii=False, indent=2)
    )


def test_the_sweep_would_have_caught_the_old_flow(tmp_path, tables):
    """直す前の流れでは、5種類の不変条件が破れていたこと（作戦側の数と一致）。"""
    before = sweep(_flow_before_the_fix(tmp_path), tables)
    counts = {number: before["違反"].get(number, 0) for number in VIOLATIONS_BEFORE}
    assert counts == VIOLATIONS_BEFORE
    assert before["通り"] == 864


def test_the_other_reading_of_the_first_invariant_is_pinned(result):
    """I1 をもう1つの読み方で見た数（**違反ではない**。第131回報告の要判断）。

    I1 は第132回で「完了したなら、**その完了が依った**決定表は人に回していない」に
    直した（要判断1 の (A)）。報告不要で完了した事案では、義務を負う者の判断は要らない
    （S079 の主体は報告対象事態を前提にしている）ので、義務者の表は完了が依った表では
    ない。それでも、完了した事案の事実で義務者の表に**問い直す**と人に回る組み合わせは
    残る。違反としては数えず、数が変わったら気づけるように固定する。
    """
    assert result["完了だが義務者の表は人に回す"] == DUTY_TABLE_ESCALATES_AT_DONE


def test_the_sweep_does_not_name_a_scenario_or_a_reason_code():
    """検査のコードに、場面の名前や個々の reason_code を書かない（パートB の2）。"""
    source = Path(__file__).read_text(encoding="utf-8")
    # この確かめ自身が当たらないように、語をつなげて作る
    for word in ("rule" + "7_", "protected_" + "S078", "notified_principal_" + "S041"):
        assert word not in source, f"検査のコードに {word} があります"
    for number in range(1, 22):
        assert '"F' + f"{number:02d}" + '"' not in source


def test_the_fixed_procedure_never_hits_an_error(flow, tables):
    """決まった手順は、どの組み合わせでも部品の誤りを起こさない。"""
    space = fact_space(tables)
    for facts in all_combinations(space)[:: 37]:
        try:
            run_one_case(flow, tables, facts)
        except FlowRunError as exc:  # pragma: no cover - 起きたら止める
            pytest.fail(f"{facts} で止まりました: {exc}")


# 決まった手順（付録2.2）では通らない遷移。このうち T07・T17・T17b は、
# 場面21件（tests/test_procedure_flow.py）でも通らない（報告の3.2）
NOT_TAKEN_BY_THE_SWEEP = (
    "T07", "T08", "T11", "T12", "T13", "T14", "T15", "T17", "T17b", "T21", "T22",
)


def test_which_transitions_the_sweep_never_takes(flow, tables):
    """どの遷移が1度も通らないかを固定する（通らない＝害ではないが、知っておく）。

    決まった手順は「速報は全事項を報告できない」「確報は全事項が判明している」と決めて
    いるので、その反対側の遷移（T08・T11・T12・T21）と、きっかけを与えない遷移
    （T13〜T15・T22）は通らない。場面21件の側で通している。
    - `T07`・`T17`・`T17b` は、委託元に通知した後の段にある。通知すると要否は必ず
      例外の行になり、義務者が人に回ることも無いので、この3つには届かない。
      **届かないが、条件が変わったときの歯止めとして残す。**
    """
    space = fact_space(tables)
    taken: set[str] = set()
    for facts in all_combinations(space):
        taken.update(step.遷移 for step in run_one_case(flow, tables, facts).跡)
    never = tuple(sorted({t.id for t in flow.transitions} - taken))
    assert never == tuple(sorted(NOT_TAKEN_BY_THE_SWEEP))
