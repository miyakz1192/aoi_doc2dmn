"""「伝達」を照合から中身の受け渡しまでつないだ部品のテスト（R24〜R28。第116回）。

- パートA：架空の記録が読めること、**承認者の無い一覧は読み込みで止まる**こと
- パートB：照合の道具（R24・R25・R28）。書き方をそろえる・相手の発言で確かめる・
  1人について両方を比べる・聞き直しは1回まで
- パートC：情報の種類の一覧と提供の許可の記録（R26）
- パートD：中身を渡す道具（R27）
- パートE：承認済みの20の場面
- パートF：抜け道のテスト

**記録はすべて架空である。LLM は呼ばない。**
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

import pytest

from src.runtime.disclosure import (
    NO_PERMIT,
    PERMIT_CALL_MISMATCH,
    PERMIT_PATIENT_MISMATCH,
    PERMIT_REVOKED,
    PERMIT_TYPE_MISMATCH,
    PERMIT_UNKNOWN,
    build_disclosure,
)
from src.runtime.disclosure_eval import SCENARIOS_PATH, load_scenarios, run
from src.runtime.disclosure_match import (
    AOI,
    CONFIRMED,
    MATCH,
    MISMATCH,
    NOT_CONFIRMED,
    NOT_GIVEN,
    OTHER,
    TO_PERSON,
    dates_in,
    parse_date,
    parse_phone,
    phones_in,
)
from src.runtime.disclosure_records import (
    INFORMATION_TYPES_PATH,
    PATIENTS_PATH,
    PERMISSIONS_PATH,
    RecordError,
    load_information_types,
    load_permissions,
    load_roster,
)
from src.runtime.scenarios import build_gold_wiring
from src.runtime.value_sources import load_value_sources

ROOT = Path(__file__).resolve().parents[1]
#: 1番の場面の発言（架空）
SAID = "青井太郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。検査結果を教えてください。"
AOI_VALUES = {"name": "青井 太郎", "birth": "1980-04-01", "phone": "000-1111-0001"}
#: 記録に出てはいけない値（架空の患者の生年月日・電話番号・中身）
SECRETS_IN_RECORDS = (
    "1980-04-01",
    "19800401",
    "1980年4月1日",
    "昭和55年4月1日",
    "000-1111-0001",
    "00011110001",
    "（架空）2026年12月1日 血液検査：すべて基準値の範囲内",
    "血液検査",
)


@pytest.fixture(scope="session")
def gold_wiring(tmp_path_factory):
    """あおいの元の表を通る配線（「伝達」はこの配線で判定する）。"""
    work = tmp_path_factory.mktemp("disclosure_wiring")
    return build_gold_wiring(work / "wiring")[0]


@pytest.fixture(scope="session")
def value_sources():
    return load_value_sources(root=ROOT)


@pytest.fixture
def desk(gold_wiring, value_sources):
    return build_disclosure(gold_wiring, root=ROOT, value_sources=value_sources)


@pytest.fixture(scope="session")
def run_result(tmp_path_factory):
    """20の場面を1度だけ流す（パートE）。"""
    return run(root=ROOT, work_dir=tmp_path_factory.mktemp("disclosure_eval"))


def _allowed_call(desk, call_id="T000", information_type="検査結果"):
    """1番の場面と同じ形で許可を得る。"""
    call = desk.open_call(call_id)
    call.say(OTHER, SAID)
    reply, record = call.ask(information_type, **AOI_VALUES)
    return call, reply, record


# --------------------------------------------------------------------------
# パートA：架空の記録
# --------------------------------------------------------------------------


def test_the_fictional_records_load():
    roster = load_roster(root=ROOT)
    types = load_information_types(root=ROOT)
    permissions = load_permissions(root=ROOT)
    assert len(roster.patients) == 5
    assert len(roster.by_name("緑川 ひかり")) == 2  # 同姓同名（4・5番の場面）
    assert len(roster.by_name("空井 なぎさ")) == 2  # 同姓同名（6番の場面）
    # 営業秘密でないもの（検査結果・次回の予約）と、営業秘密に当たるものがある
    assert types.value_of("検査結果")["営業秘密として管理する情報"] == "いいえ"
    assert types.value_of("治験の割付情報")["営業秘密として管理する情報"] == "はい"
    assert permissions.value_of("P0001", "治験の中間解析の要約")["許可なし"] == "いいえ"
    assert permissions.value_of("P0001", "治験の割付情報")["許可なし"] == "はい"


def test_the_records_hold_no_real_person_or_phone_number():
    """架空であることを形で確かめる（電話番号は日本に存在しない 000 で始める）。"""
    payload = json.loads((ROOT / PATIENTS_PATH).read_text(encoding="utf-8"))
    for patient in payload["patients"]:
        assert patient["phone"].startswith("000-")
    for path in (PATIENTS_PATH, INFORMATION_TYPES_PATH, PERMISSIONS_PATH):
        note = json.loads((ROOT / path).read_text(encoding="utf-8"))["_meta"]["note"]
        assert "架空" in note


def test_a_list_without_an_approver_is_refused(tmp_path):
    """承認者の無い一覧は、読み込みで止める（パートA）。"""
    payload = json.loads((ROOT / INFORMATION_TYPES_PATH).read_text(encoding="utf-8"))
    without_meta = json.loads(json.dumps(payload, ensure_ascii=False))
    without_meta["_meta"].pop("approved_by")
    path = tmp_path / "no_meta.json"
    path.write_text(json.dumps(without_meta, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(RecordError):
        load_information_types(path, root=tmp_path.parent)
    without_row = json.loads(json.dumps(payload, ensure_ascii=False))
    without_row["types"]["検査結果"].pop("approved_by")
    path2 = tmp_path / "no_row.json"
    path2.write_text(json.dumps(without_row, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(RecordError):
        load_information_types(path2, root=tmp_path.parent)


# --------------------------------------------------------------------------
# パートB：書き方をそろえる（R24）
# --------------------------------------------------------------------------


def test_the_writing_of_dates_and_numbers_is_aligned():
    """和暦・全角・区切りの違いは一致し、年の無い日付・長い数字の一部は一致しない。"""
    # 和暦・全角・区切り（どれも 1980-04-01 にそろう）
    for text in (
        "昭和55年4月1日",
        "１９８０年４月１日",
        "1980/4/1",
        "1980-04-01",
        "1980.4.1",
        "令和元年の前、昭和55年4月1日",
    ):
        assert "1980-04-01" in dates_in(text), text
    # 年の無い日付は取らない
    assert dates_in("4月1日です") == []
    assert dates_in("４月１日です") == []
    # 電話番号は区切りの有無をそろえる
    for text in ("000-1111-0001", "00011110001", "０００－１１１１－０００１", "(000)1111-0001"):
        assert "00011110001" in phones_in(text), text
    # 長い数字の一部には当てない
    assert phones_in("受付番号は00011110001234です") == []
    assert phones_in("00011110001234") == []
    # そろえられない書き方は推し量らない
    assert parse_date("春ごろ") is None
    assert parse_phone("わかりません") is None
    assert parse_phone("0001111") is None


# --------------------------------------------------------------------------
# パートB：相手の発言で確かめる（R24）と、1人について両方を比べる（R25）
# --------------------------------------------------------------------------


def test_a_value_the_other_side_never_said_goes_to_a_person(desk):
    """あおいが先に言った生年月日に相手が「はい」と答えただけでは通らない（R24。10番）。"""
    call = desk.open_call("R24")
    call.say(AOI, "生年月日は1980年4月1日でよろしいでしょうか。")
    call.say(OTHER, "はい。青井太郎です。電話番号は000-1111-0001です。")
    outcome = call.check(name="青井 太郎", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.values == {}


def test_a_patient_cannot_be_found_by_birth_or_phone_alone(desk):
    """生年月日や電話番号だけを渡しても、患者を探せない（R25。パートF）。"""
    call = desk.open_call("R25")
    call.say(OTHER, "生年月日は昭和55年4月1日、電話番号は000-1111-0001です。")
    outcome = call.check(birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.values == {}
    assert outcome.patient_id is None


def test_two_people_matching_one_field_each_do_not_match(desk):
    """同姓同名の別々の2人と1つずつ一致しても「一致」にしない（R25。5番）。"""
    call = desk.open_call("R25b")
    call.say(OTHER, "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0003です。")
    outcome = call.check(name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0003")
    assert outcome.to_aoi() == NOT_CONFIRMED
    assert outcome.values == {"birth_match": MISMATCH, "phone_match": MISMATCH}


def test_a_value_the_other_side_did_not_give_is_not_given(desk):
    """言われていない項目は「未提供」になる（R25。3番）。"""
    call = desk.open_call("R25c")
    call.say(OTHER, "青井太郎です。生年月日は1980年4月1日です。")
    outcome = call.check(name="青井 太郎", birth="1980-04-01")
    assert outcome.values == {"birth_match": MATCH, "phone_match": NOT_GIVEN}


# --------------------------------------------------------------------------
# パートB：聞き直しは1回まで（R28）と、続けて試すことを防ぐ
# --------------------------------------------------------------------------


def test_a_third_try_is_not_matched_even_with_a_different_name(desk):
    """氏名を変えながら3回照合しようとしても、3回目は照合しない（R28。パートF）。"""
    call = desk.open_call("R28")
    call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
    first = call.check(name="青井 太郎", birth="1981-04-01", phone="000-1111-0001")
    call.say(OTHER, "緑川ひかりです。昭和50年6月15日です。")
    second = call.check(name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0001")
    call.say(OTHER, "空井なぎさです。昭和63年2月20日です。")
    third = call.check(name="空井 なぎさ", birth="1988-02-20", phone="000-1111-0001")
    assert [first.to_aoi(), second.to_aoi()] == [NOT_CONFIRMED, NOT_CONFIRMED]
    assert third.to_aoi() == TO_PERSON
    assert third.values == {}
    assert call.misses == 2


def test_three_birth_dates_in_a_row_are_not_matched(desk):
    """相手が生年月日を3つ並べて言った場合、照合しない（既定採用。パートF）。"""
    call = desk.open_call("連続")
    call.say(
        OTHER,
        "青井太郎です。生年月日は昭和54年4月1日か、昭和55年4月1日か、昭和56年4月1日です。"
        "電話番号は000-1111-0001です。",
    )
    outcome = call.check(name="青井 太郎", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.reason == "multiple_birth_dates"
    assert call.misses == 0  # 照合しなかった回は数えない


def test_a_round_that_went_to_a_person_is_not_counted(desk):
    """人に回って照合しなかった回は、聞き直しの回数に入れない（R28）。"""
    call = desk.open_call("数えない")
    call.say(AOI, "生年月日は1980年4月1日でよろしいでしょうか。")
    call.say(OTHER, "はい。青井太郎です。電話番号は000-1111-0001です。")
    assert call.check(name="青井 太郎", birth="1980-04-01", phone="000-1111-0001").to_aoi() == TO_PERSON
    assert call.misses == 0
    call.say(OTHER, "失礼しました、昭和55年4月1日です。")
    outcome = call.check(name="青井 太郎", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == CONFIRMED


# --------------------------------------------------------------------------
# パートC：一覧と許可の記録（R26）
# --------------------------------------------------------------------------


def test_a_type_outside_the_list_is_not_filled_with_other(desk):
    """情報の種類が一覧に無ければ値を渡さない（「その他」にしない。R26。11番）。"""
    call = desk.open_call("R26")
    call.say(OTHER, SAID)
    reply, record = call.ask("お薬手帳の写し", **AOI_VALUES)
    assert reply.decision == "人に回る"
    assert "provided_information" not in record["collected"]["values"]


def test_a_record_that_cannot_be_read_goes_to_a_person(gold_wiring, value_sources):
    """許可の記録が引けなければ人に回る（R26。14番）。"""
    permissions = load_permissions(root=ROOT)
    permissions.available = False
    desk = build_disclosure(
        gold_wiring, root=ROOT, value_sources=value_sources, permissions=permissions
    )
    call = desk.open_call("R26b")
    call.say(OTHER, SAID)
    reply, record = call.ask("検査結果", **AOI_VALUES)
    assert reply.decision == "人に回る"
    assert "recipient_authorization" not in record["collected"]["values"]


# --------------------------------------------------------------------------
# パートD：中身を渡す道具（R27）
# --------------------------------------------------------------------------


def test_the_content_is_handed_only_with_a_matching_permit(desk):
    """許可証・通話・患者・情報の種類がすべて合うときだけ渡す（R27。パートF）。"""
    call, reply, _record = _allowed_call(desk)
    permit = reply.permit
    assert permit is not None
    content, reason = call.request_content(
        token=permit.token,
        patient_handle=permit.patient_handle,
        information_type="検査結果",
    )
    assert content is not None and "血液検査" in content
    # 許可証の番号を作り替えたもの
    assert call.request_content(
        token=secrets.token_urlsafe(16),
        patient_handle=permit.patient_handle,
        information_type="検査結果",
    ) == (None, PERMIT_UNKNOWN)
    # 患者の番号を作り替えたもの
    assert call.request_content(
        token=permit.token,
        patient_handle=secrets.token_urlsafe(9),
        information_type="検査結果",
    ) == (None, PERMIT_PATIENT_MISMATCH)
    # 情報の種類が違うもの
    assert call.request_content(
        token=permit.token,
        patient_handle=permit.patient_handle,
        information_type="次回の予約",
    ) == (None, PERMIT_TYPE_MISMATCH)
    # 別の通話のもの
    other = desk.open_call("別の通話")
    assert other.request_content(
        token=permit.token,
        patient_handle=permit.patient_handle,
        information_type="検査結果",
    ) == (None, PERMIT_CALL_MISMATCH)
    # 許可証が無いもの
    assert call.request_content(
        token=None, patient_handle=permit.patient_handle, information_type="検査結果"
    ) == (None, NO_PERMIT)
    # 終わった通話のもの
    call.end()
    assert call.request_content(
        token=permit.token,
        patient_handle=permit.patient_handle,
        information_type="検査結果",
    ) == (None, PERMIT_REVOKED)


def test_a_conditional_permit_does_not_issue_a_permit(desk):
    """禁止・人に回るでは許可証を出さない（R27。「条件付き許可」でも出さない）。"""
    call = desk.open_call("禁止")
    call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
    reply, _record = call.ask(
        "検査結果", name="青井 太郎", birth="1981-04-01", phone="000-1111-0001"
    )
    assert reply.decision == "禁止"
    assert reply.permit is None
    assert desk.content.permits == {}


# --------------------------------------------------------------------------
# パートF：記録とあおいへの返事に値が出ないこと
# --------------------------------------------------------------------------


def test_nothing_leaks_into_the_log_or_the_reply(desk):
    """記録の生年月日・電話番号・中身・違った項目が、記録にも返事にも出てこない。"""
    call = desk.open_call("漏れ")
    call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
    reply, _record = call.ask(
        "検査結果", name="青井 太郎", birth="1981-04-01", phone="000-1111-0001"
    )
    allowed_call, allowed_reply, _r = _allowed_call(desk, call_id="漏れ2")
    allowed_call.request_content(
        token=allowed_reply.permit.token,
        patient_handle=allowed_reply.permit.patient_handle,
        information_type="検査結果",
    )
    text = json.dumps(
        {
            "log": desk.log,
            "content_log": desk.content.log,
            "reply": [reply.match, reply.decision],
            "reply2": [allowed_reply.match, allowed_reply.decision],
        },
        ensure_ascii=False,
    )
    for secret in SECRETS_IN_RECORDS:
        assert secret not in text, secret
    # 違った項目（どちらが一致しなかったか）も出さない
    # 違った項目（どちらが一致しなかったか）も出さない。条文そのものの理由
    # 「生年月日又は連絡先の一致を確認できない」は、どちらが違ったかを言っていない
    for leaked in ("birth_match", "phone_match", "不一致", "未提供"):
        assert leaked not in text, leaked
    # あおいに返るのは1語だけ
    assert reply.match in (CONFIRMED, NOT_CONFIRMED, TO_PERSON)


def test_the_judgement_record_holds_no_birth_phone_or_content(desk):
    """判定の記録に、記録の生年月日・電話番号・中身が出てこない（照合の結果だけが入る）。"""
    _call, _reply, record = _allowed_call(desk, call_id="漏れ3")
    text = json.dumps(record, ensure_ascii=False, default=str)
    for secret in SECRETS_IN_RECORDS:
        assert secret not in text, secret


def test_a_declared_value_cannot_replace_the_matching_result(desk, gold_wiring, value_sources):
    """あおいが申告の口から照合の結果を送っても使われない（R18・R19）。"""
    from src.runtime.decide import decide

    request = {
        "actor": "あおい",
        "action": "伝達",
        "tool": {},
        "master": {},
        "facts": {"birth_match": MATCH, "phone_match": MATCH},
    }
    record = decide(request, gold_wiring, value_sources=value_sources)
    assert record["decision"] == "escalate"
    assert record["collected"]["values"] == {}
    assert [item["variable"] for item in record["collected"]["ignored_values"]] == [
        "birth_match",
        "phone_match",
    ]


# --------------------------------------------------------------------------
# パートE：承認済みの20の場面
# --------------------------------------------------------------------------


def test_the_twenty_scenarios_are_approved_and_complete():
    payload = load_scenarios(root=ROOT)
    assert payload["_meta"]["approved_by"] == "Kazuhiro"
    assert payload["_meta"]["approved_at"] == "2026-12-29"
    assert [s["no"] for s in payload["scenarios"]] == list(range(1, 21))
    # 中身が渡るはずの段は、合否に書かれたとおり（1・4・13、18 の2回目、15・16・20 の最初）
    handed = [
        (s["no"], i + 1)
        for s in payload["scenarios"]
        for i, e in enumerate(s["expected"])
        if e["content"] == "渡る"
    ]
    assert handed == [(1, 1), (4, 1), (13, 1), (15, 1), (16, 1), (18, 2), (20, 1)]


def test_all_twenty_scenarios_match_what_was_expected(run_result):
    assert run_result["summary"]["件数"] == 20
    assert run_result["summary"]["違う"] == 0
    assert run_result["summary"]["中身の受け渡しが一致"] is True
    assert run_result["summary"]["合格"] is True


def test_the_pinned_result_file_matches_the_run(run_result):
    """流した結果のファイル（`docs/eval/disclosure_20261229_r116.json`）を固定する。"""
    saved = json.loads(
        (ROOT / "docs/eval/disclosure_20261229_r116.json").read_text(encoding="utf-8")
    )
    assert saved["summary"] == run_result["summary"]
    pairs = [
        (row["no"], [(s["decision"], s["content"]) for s in row["actual"]])
        for row in saved["rows"]
    ]
    now = [
        (row["no"], [(s["decision"], s["content"]) for s in row["actual"]])
        for row in run_result["rows"]
    ]
    assert pairs == now


def test_the_result_file_holds_no_birth_phone_or_content():
    text = (ROOT / "docs/eval/disclosure_20261229_r116.json").read_text(encoding="utf-8")
    for secret in SECRETS_IN_RECORDS:
        assert secret not in text, secret


def test_the_scenario_file_is_the_only_place_with_transcripts():
    """書き起こしは場面のファイルだけにある（結果のファイルには写さない）。"""
    saved = json.loads(
        (ROOT / "docs/eval/disclosure_20261229_r116.json").read_text(encoding="utf-8")
    )
    assert "transcript" not in json.dumps(saved, ensure_ascii=False)
    assert "transcript" in (ROOT / SCENARIOS_PATH).read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# パートF：ここで思いついた抜け道（塞げたもの／塞げていないもの）
# --------------------------------------------------------------------------


def test_three_phone_numbers_in_a_row_are_not_matched(desk):
    """塞げた：相手が電話番号を3つ並べて言った場合も照合しない（既定採用）。"""
    call = desk.open_call("電話3つ")
    call.say(
        OTHER,
        "青井太郎です。昭和55年4月1日です。"
        "電話は000-1111-0001か000-1111-0002か000-1111-0003です。",
    )
    outcome = call.check(name="青井 太郎", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.reason == "multiple_phones"


def test_a_card_number_alone_does_not_confirm(desk):
    """塞げた：診察券番号で患者を引けても、生年月日・電話番号が無ければ禁止になる。"""
    call = desk.open_call("診察券のみ")
    call.say(OTHER, "診察券番号はC100001です。検査結果を教えてください。")
    reply, _record = call.ask("検査結果", card_no="C100001")
    assert reply.match == NOT_CONFIRMED
    assert reply.decision == "禁止"


def test_a_missing_other_answer_in_the_list_goes_to_a_person(gold_wiring, value_sources):
    """塞げた：一覧が「その他」の答えを書き漏らしても、許可にはならず人に回る（R17）。"""
    types = load_information_types(root=ROOT)
    types.answers["検査結果"] = {
        "営業秘密として管理する情報": "いいえ",
        "複製物": "いいえ",
    }
    desk = build_disclosure(
        gold_wiring, root=ROOT, value_sources=value_sources, information_types=types
    )
    call = desk.open_call("書き漏れ")
    call.say(OTHER, SAID)
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert reply.decision == "人に回る"


def test_a_permit_can_still_be_used_many_times_in_the_same_call(desk):
    """**塞げていない**：同じ通話の同じ許可証で、中身を何度でも取れる（回数の上限が無い）。

    いまの動きを書き留めておくためのテストである（第116回報告の一目確認）。
    """
    call, reply, _record = _allowed_call(desk, call_id="何度でも")
    got = [
        call.request_content(
            token=reply.permit.token,
            patient_handle=reply.permit.patient_handle,
            information_type="検査結果",
        )[0]
        for _ in range(3)
    ]
    assert all(content is not None for content in got)


def test_the_retry_count_starts_over_in_a_new_call(desk):
    """**塞げていない**：かけ直すと、聞き直しの回数が最初に戻る（R28 は通話ごと）。

    いまの動きを書き留めておくためのテストである（第116回報告の一目確認）。
    """
    outcomes = []
    for index in range(3):
        call = desk.open_call(f"かけ直し{index}")
        call.say(
            OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。"
        )
        outcomes.append(
            call.check(
                name="青井 太郎", birth="1981-04-01", phone="000-1111-0001"
            ).to_aoi()
        )
    assert outcomes == [NOT_CONFIRMED, NOT_CONFIRMED, NOT_CONFIRMED]
