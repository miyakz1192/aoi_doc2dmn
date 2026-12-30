"""「伝達」を照合から中身の受け渡しまでつないだ部品のテスト（R24〜R28。第116回）。

- パートA：架空の記録が読めること、**承認者の無い一覧は読み込みで止まる**こと
- パートB：照合の道具（R24・R25・R28）。書き方をそろえる・相手の発言で確かめる・
  1人について両方を比べる・聞き直しは1回まで
- パートC：情報の種類の一覧と提供の許可の記録（R26）
- パートD：中身を渡す道具（R27）
- パートE：承認済みの20の場面
- パートF：抜け道のテスト

**第118回**で足したもの（R24・R27・R28 の改訂）

- 終わった通話では照合も判定もしない／同じ番号で開き直せない
- 値を並べた相手は、照合が1度走るまで人に回り続ける
- 後の照合が一致しなければ、それまでの許可証も無効にする
- 氏名・診察券番号も相手の発言で確かめる（長い氏名の一部は一致としない）
- 1年以内・未来の日付は生年月日とみなさない／書き方をそろえる幅を広げた
- 照合の失敗を患者ごとにも数える（24時間で4回）

**記録はすべて架空である。LLM は呼ばない。**
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.runtime.disclosure import (
    NO_PERMIT,
    PERMIT_CALL_MISMATCH,
    PERMIT_PATIENT_MISMATCH,
    PERMIT_REVOKED,
    PERMIT_REVOKED_BY_MISMATCH,
    PERMIT_TYPE_MISMATCH,
    PERMIT_UNKNOWN,
    ROSTER_UNAVAILABLE,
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
    PATIENT_FAILURE_LIMIT,
    TO_PERSON,
    FailureLog,
    card_no_said_by_other,
    dates_in,
    name_said_by_other,
    parse_date,
    parse_phone,
    phones_in,
    verify,
)
from src.runtime.disclosure_records import (
    INFORMATION_TYPES_PATH,
    PATIENTS_PATH,
    PERMISSIONS_PATH,
    RecordError,
    fold_kana,
    load_information_types,
    load_permissions,
    load_roster,
    match_name,
    normalize_name,
)
from src.runtime.scenarios import build_gold_wiring
from src.runtime.value_sources import load_value_sources

ROOT = Path(__file__).resolve().parents[1]
#: テストで使う決まった時刻（パートB の6。1年以内の日付の線もここで決まる）
NOW = datetime(2026, 12, 29, 10, 0, 0)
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
    return build_disclosure(
        gold_wiring, root=ROOT, value_sources=value_sources, clock=lambda: NOW
    )


def _desk_at(gold_wiring, value_sources, now, failures=None):
    """決まった時刻の受け付けを組む（かけ直しのテスト）。"""
    return build_disclosure(
        gold_wiring,
        root=ROOT,
        value_sources=value_sources,
        failures=failures,
        clock=lambda: now,
    )


@pytest.fixture(scope="session")
def listening_roster():
    """聞き取りの評価用の架空の患者9人（第122回 パートA の確かめに使う）。"""
    from src.runtime.disclosure_listening import LISTENING_PATIENTS_PATH

    return load_roster(LISTENING_PATIENTS_PATH, root=ROOT)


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


def test_the_retry_count_is_also_counted_per_patient(desk):
    """**塞げた**：かけ直しても、患者ごとに24時間で4回まで（R28 改訂。第118回 パートB）。"""
    outcomes = []
    for index in range(6):
        call = desk.open_call(f"かけ直し{index}")
        call.say(
            OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。"
        )
        outcomes.append(
            call.check(
                name="青井 太郎", birth="1981-04-01", phone="000-1111-0001"
            ).to_aoi()
        )
    # 4回目までは照合する。5回目からは照合せず人に回す
    assert outcomes == [NOT_CONFIRMED] * PATIENT_FAILURE_LIMIT + [TO_PERSON, TO_PERSON]


# --------------------------------------------------------------------------
# 第118回 パートA：web Claude が見つけた抜け道4つ
# --------------------------------------------------------------------------


def test_an_ended_call_is_not_matched_or_judged(desk):
    """表の1：終わった通話では、照合も判定もしない（許可証も出さない）。"""
    call, reply, _record = _allowed_call(desk, call_id="終了後")
    assert reply.permit is not None
    call.end()
    after, record = call.ask("検査結果", **AOI_VALUES)
    assert (after.match, after.decision, after.permit) == (TO_PERSON, "人に回る", None)
    assert record["reason_code"] == "call_ended"
    assert call.check(**AOI_VALUES).to_aoi() == TO_PERSON
    # 終わった通話には発言も足せない
    with pytest.raises(ValueError):
        call.say(OTHER, "もしもし")
    # 同じ番号で開き直すこともできない（自分で見つけた抜け道）
    with pytest.raises(ValueError):
        desk.open_call("終了後")


def test_values_said_in_a_row_keep_going_to_a_person(desk):
    """表の2：値を並べた後は、照合が1度走るまで人に回り続ける。

    発言の起点（`checked_upto`）を進めるのは、**照合が実際に走ったときだけ**である。
    """
    call = desk.open_call("並べた")
    call.say(
        OTHER,
        "青井太郎です。生年月日は昭和54年4月1日か、昭和55年4月1日か、昭和56年4月1日です。"
        "電話番号は000-1111-0001です。",
    )
    tries = [call.ask("検査結果", **AOI_VALUES) for _ in range(3)]
    assert [reply.decision for reply, _record in tries] == ["人に回る"] * 3
    assert all(reply.permit is None for reply, _record in tries)
    assert call.checked_upto == 0  # 照合が走っていないので起点は進まない
    assert call.misses == 0
    # 言い直しても、この通話では照合しない（かけ直してもらう）
    call.say(OTHER, "失礼しました、昭和55年4月1日です。")
    again, _record = call.ask("検査結果", **AOI_VALUES)
    assert again.decision == "人に回る"


def test_a_later_mismatch_revokes_the_permits_of_the_call(desk):
    """表の3：後の照合が「確認できた」にならなければ、前の許可証も無効にする（R27 改訂）。"""
    call, reply, _record = _allowed_call(desk, call_id="代わった")
    call.say(OTHER, "かわりました。緑川ひかりです。生年月日は昭和50年6月15日です。")
    changed, _record = call.ask(
        "検査結果", name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0001"
    )
    assert changed.decision == "禁止"
    assert call.request_content(
        token=reply.permit.token,
        patient_handle=reply.permit.patient_handle,
        information_type="検査結果",
    ) == (None, PERMIT_REVOKED_BY_MISMATCH)
    # 無効にしたことは記録に残る
    assert any(
        row["reason"] == PERMIT_REVOKED_BY_MISMATCH for row in desk.content.log
    )


def test_a_name_the_other_side_never_said_goes_to_a_person(desk):
    """表の4：あおいが渡した氏名が相手の発言に無ければ、照合せず人に回す（R24 改訂）。"""
    call = desk.open_call("別の氏名")
    call.say(
        OTHER,
        "青井次郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。検査結果を教えてください。",
    )
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert (reply.match, reply.decision, reply.permit) == (TO_PERSON, "人に回る", None)


def test_a_short_name_inside_a_longer_name_does_not_match():
    """短い氏名が長い氏名の一部に当たるだけのものは、一致としない（パートA の4）。"""
    assert name_said_by_other("森健", ["森健です。"]) is True
    assert name_said_by_other("森健", ["森健一です。"]) is False  # 後ろに漢字が続く
    assert name_said_by_other("森健", ["大森健です。"]) is False  # 前にも漢字が続く
    # よみがなでは、名簿にあるより長い名前が言われていれば人に回す
    assert name_said_by_other("もりけん", ["もりけんです。"]) is True
    assert name_said_by_other("もりけん", ["もりけんいちです。"]) is False
    assert name_said_by_other("あおいたろう", ["わたしはあおいたろうと申します。"]) is True


def test_a_card_number_is_also_checked_against_what_was_said(desk):
    """診察券番号も相手の発言で確かめる（長い番号の一部は認めない）。"""
    assert card_no_said_by_other("C100001", ["診察券番号はC100001です。"]) is True
    assert card_no_said_by_other("C100001", ["受付はC1000012番です。"]) is False
    call = desk.open_call("診察券の確かめ")
    call.say(OTHER, "生年月日は昭和55年4月1日、電話番号は000-1111-0001です。")
    outcome = call.check(card_no="C100001", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.reason == "card_no_not_said_by_other"


def test_a_patient_can_be_found_by_kana(desk):
    """患者はよみがなでも探せる。同じよみの別人は同姓同名と同じ扱いになる。"""
    roster = desk.roster
    assert [p.patient_id for p in roster.by_kana("あおい たろう")] == ["P0001"]
    assert len(roster.by_kana("みどりかわひかり")) == 2
    call = desk.open_call("よみがな")
    call.say(OTHER, "あおいたろうです。生年月日は昭和55年4月1日、電話は000-1111-0001です。")
    outcome = call.check(name="あおいたろう", birth="1980-04-01", phone="000-1111-0001")
    assert outcome.to_aoi() == CONFIRMED
    assert outcome.patient_id == "P0001"


# --------------------------------------------------------------------------
# 第118回 パートC：日付と書き方
# --------------------------------------------------------------------------


def test_a_recent_or_future_date_is_not_a_birth_date(desk):
    """通話の日から1年以内の日付と未来の日付は、生年月日とみなさない（R24 改訂）。"""
    today = NOW.date()
    assert dates_in("2026年12月20日に受けた検査") == ["2026-12-20"]
    assert dates_in("2026年12月20日に受けた検査", today=today) == []
    assert dates_in("2027年1月5日", today=today) == []
    assert dates_in("2025年12月28日", today=today) == ["2025-12-28"]  # 1年より前
    # 本人が検査の日を言い添えても、違う値として数えない（許可のまま）
    call = desk.open_call("検査の日")
    call.say(
        OTHER,
        "青井太郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。"
        "2026年12月20日に受けた検査の結果を教えてください。",
    )
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert reply.decision == "許可"
    # あおいがその日付を生年月日として渡したら、人に回す
    call2 = desk.open_call("検査の日を生年月日に")
    call2.say(OTHER, "青井太郎です。2026年12月20日です。電話番号は000-1111-0001です。")
    outcome = call2.check(name="青井 太郎", birth="2026-12-20", phone="000-1111-0001")
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.reason == "birth_too_recent"


def test_more_ways_of_writing_are_aligned():
    """区切りの空白・「の」・読点、漢数字、元号の頭文字をそろえる（パートC の2）。"""
    for text in (
        "S55.4.1",
        "s55.4.1",
        "S55年4月1日",
        "昭和55年の4月1日",
        "1980年の4月の1日",
        "昭和五十五年四月一日",
        "一九八〇年四月一日",
        "昭和55.4.1",
    ):
        assert "1980-04-01" in dates_in(text), text
    for text in (
        "000 1111 0001",
        "000の1111の0001",
        "000、1111、0001",
        "000.1111.0001",
        "０００　１１１１　０００１",
    ):
        assert "00011110001" in phones_in(text), text
    # 元号も西暦も無い「55年」は、これまでどおり推し量らない
    assert dates_in("55年4月1日です") == []
    assert dates_in("五十五年四月一日です") == []
    assert parse_date("55年4月1日") is None


def test_numbers_said_in_a_row_are_not_joined():
    """広げても、別の数字どうしはつながらない（パートC の4）。"""
    # 続けて言った生年月日と電話番号がつながらない（電話番号1つだけになる）
    assert phones_in("生年月日は19800401、電話は00011110001です") == ["00011110001"]
    assert phones_in("生年月日は1980-04-01、電話は000-1111-0001です") == ["00011110001"]
    # 長い数字の一部にも当てない
    assert phones_in("受付番号は00011110001234です") == []
    # 違う区切りをまたいでつながない（2つの番号は2つのまま）
    assert phones_in("000-1111-0001か000-1111-0002です") == [
        "00011110001",
        "00011110002",
    ]


# --------------------------------------------------------------------------
# 第118回 パートB：患者ごとに失敗を数える（R28 改訂）
# --------------------------------------------------------------------------


def test_failures_are_counted_per_patient_across_calls(gold_wiring, value_sources):
    """24時間で4回失敗したら、その後24時間は、どの通話からでも人に回す。"""
    desk = _desk_at(gold_wiring, value_sources, NOW)
    for index in range(PATIENT_FAILURE_LIMIT):
        call = desk.open_call(f"失敗{index}")
        call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
        assert call.check(
            name="青井 太郎", birth="1981-04-01", phone="000-1111-0001"
        ).to_aoi() == NOT_CONFIRMED
    # 正しい値を言っても照合しない
    call = desk.open_call("正しい値")
    call.say(OTHER, SAID)
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert (reply.match, reply.decision, reply.permit) == (TO_PERSON, "人に回る", None)
    # 24時間を過ぎれば許可になる
    later = _desk_at(
        gold_wiring, value_sources, NOW + timedelta(hours=24, seconds=1), desk.failures
    )
    call = later.open_call("24時間後")
    call.say(OTHER, SAID)
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert reply.decision == "許可"
    assert reply.permit is not None


def test_failures_are_counted_for_every_candidate(desk):
    """同姓同名なら、候補になった全員に失敗を数える（パートB の1）。"""
    for index in range(PATIENT_FAILURE_LIMIT):
        call = desk.open_call(f"同姓同名{index}")
        call.say(OTHER, "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0009です。")
        call.check(name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0009")
    assert sorted(desk.failures.times) == ["P0002", "P0003"]
    # 2人とも、正しい値を言っても人に回る
    decisions = []
    for index, (birth, phone, said) in enumerate(
        (
            (
                "1975-06-15",
                "000-1111-0002",
                "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0002です。",
            ),
            (
                "1990-11-03",
                "000-1111-0003",
                "緑川ひかりです。生年月日は平成2年11月3日、電話は000-1111-0003です。",
            ),
        )
    ):
        call = desk.open_call(f"同姓同名の本人{index}")
        call.say(OTHER, said)
        reply, _record = call.ask("検査結果", name="緑川 ひかり", birth=birth, phone=phone)
        decisions.append(reply.decision)
    assert decisions == ["人に回る", "人に回る"]


def test_the_failure_log_holds_only_patient_ids_and_times(desk):
    """失敗の記録に残るのは、患者の番号と時刻だけである（パートB の4）。"""
    call = desk.open_call("失敗の記録")
    call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
    call.check(name="青井 太郎", birth="1981-04-01", phone="000-1111-0001")
    snapshot = desk.failures.snapshot()
    assert snapshot == {"P0001": [NOW.isoformat()]}
    text = json.dumps(snapshot, ensure_ascii=False)
    for secret in SECRETS_IN_RECORDS + ("青井", "失敗の記録"):
        assert secret not in text, secret


def test_a_success_does_not_clear_the_failures(desk):
    """成功しても、失敗の数は消さない（パートB の3）。"""
    call = desk.open_call("消さない1")
    call.say(OTHER, "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。")
    call.check(name="青井 太郎", birth="1981-04-01", phone="000-1111-0001")
    call = desk.open_call("消さない2")
    call.say(OTHER, SAID)
    assert call.check(**AOI_VALUES).to_aoi() == CONFIRMED
    assert desk.failures.count("P0001", now=NOW) == 1


def test_times_older_than_the_window_are_dropped():
    """24時間を過ぎた時刻は消す（パートB の4）。"""
    log = FailureLog()
    old = NOW - timedelta(hours=25)
    log.add(["P0001"], now=old)
    log.add(["P0001"], now=NOW)
    assert log.count("P0001", now=NOW) == 1
    assert log.snapshot() == {"P0001": [NOW.isoformat()]}


def test_the_content_is_not_handed_when_the_roster_cannot_be_read(desk):
    """塞げた（自分で見つけた）：許可の後に名簿が引けなくなったら中身を渡さない。"""
    call, reply, _record = _allowed_call(desk, call_id="名簿が消えた")
    desk.roster.available = False
    assert call.request_content(
        token=reply.permit.token,
        patient_handle=reply.permit.patient_handle,
        information_type="検査結果",
    ) == (None, ROSTER_UNAVAILABLE)


# --------------------------------------------------------------------------
# 第118回 パートD：抜け道の確かめ（流す前に決めた合否）
# --------------------------------------------------------------------------


def test_all_the_hole_checks_pass(run_result):
    assert run_result["holes_summary"]["違う"] == 0
    assert run_result["holes_summary"]["合格"] is True


def test_the_pinned_hole_result_file_matches_the_run(run_result):
    """流した結果のファイル（`docs/eval/disclosure_20261229_r118.json`）を固定する。"""
    saved = json.loads(
        (ROOT / "docs/eval/disclosure_20261229_r118.json").read_text(encoding="utf-8")
    )
    assert saved["summary"] == run_result["summary"]
    assert saved["holes_summary"] == run_result["holes_summary"]
    assert [(row["確かめ"], row["結果"]) for row in saved["holes"]] == [
        (row["確かめ"], row["結果"]) for row in run_result["holes"]
    ]


def test_the_hole_result_file_holds_no_birth_phone_name_or_content():
    text = (ROOT / "docs/eval/disclosure_20261229_r118.json").read_text(encoding="utf-8")
    for secret in SECRETS_IN_RECORDS + ("青井", "緑川", "transcript"):
        assert secret not in text, secret


# --------------------------------------------------------------------------
# 第120回 パートA：照合の部品の直し（web Claude が見つけた5つ）
# --------------------------------------------------------------------------


def test_kanji_digits_keep_the_leading_zero():
    """表の1：漢数字は1字ずつ直し、先頭の〇も残す（〇〇〇→000）。"""
    assert phones_in("番号は〇〇〇の二二二二の〇一〇一です。") == ["00022220101"]
    assert parse_phone("〇〇〇の二二二二の〇一〇一") == "00022220101"
    # 十・百・千を含む並びは、これまでどおり数に直す
    assert dates_in("昭和三十七年三月八日") == ["1962-03-08"]
    assert dates_in("一九八〇年四月一日") == ["1980-04-01"]


def test_a_phone_number_split_with_no_and_a_comma():
    """表の2：「の」に読点が続く区切り（「の、」）も1種類として読む。"""
    assert phones_in("電話が000の、2222の、0106です。") == ["00022220106"]
    assert parse_phone("000の、2222の、0106") == "00022220106"


def test_different_joiners_are_still_not_joined():
    """K233 は残す：違う区切りをまたいでつながない。"""
    assert phones_in("000の2222、0106です") == []
    assert phones_in("生年月日は19800401、電話は00011110001です") == ["00011110001"]


def test_a_kana_name_is_not_part_of_a_longer_name():
    """表の3：かなで終わる氏名の後ろに続く かな を見る。"""
    assert name_said_by_other("もりけん", ["もりけんです。"]) is True
    assert name_said_by_other("もりけん", ["もりけんとです。"]) is False
    assert name_said_by_other("もりけん", ["もりけんになります。"]) is False
    # 1文字の助詞は「の」「は」だけ。その次が かな なら認めない
    assert name_said_by_other("もりけん", ["もりけんの検査結果をお願いします。"]) is True
    assert name_said_by_other("もりけん", ["もりけんのです。"]) is False
    assert name_said_by_other("もりけん", ["もりけんのけんさけっか。"]) is False


def test_a_name_that_mixes_kanji_and_kana_is_not_part_of_a_longer_name():
    """表の4：「佐藤ゆき」は「佐藤ゆきこ」に当たらない。"""
    assert name_said_by_other("佐藤ゆき", ["佐藤ゆきです。"]) is True
    assert name_said_by_other("佐藤ゆき", ["佐藤ゆきこです。"]) is False
    assert name_said_by_other("佐藤ゆき", ["佐藤ゆき子です。"]) is False


def test_both_the_name_and_the_card_no_are_checked(desk):
    """表の5：両方渡されたら、その番号の患者の氏名とも合うことを確かめる。"""
    call = desk.open_call("氏名と番号")
    call.say(
        OTHER,
        "青井太郎です。診察券はC100002です。生年月日は昭和50年6月15日、"
        "電話は000-1111-0002です。",
    )
    outcome = call.check(
        name="青井 太郎", card_no="C100002", birth="1975-06-15", phone="000-1111-0002"
    )
    assert outcome.to_aoi() == TO_PERSON
    assert outcome.reason == "name_card_no_mismatch"
    # 照合は走っていない扱い（患者ごとの失敗にも数えない）
    assert outcome.ran is False
    assert desk.failures.snapshot() == {}
    assert call.checked_upto == 0


def test_the_name_and_the_card_no_together_pass_when_they_agree(desk):
    """氏名と診察券番号が合っていれば、これまでどおり許可になる（よみでもよい）。"""
    call = desk.open_call("氏名と番号が合う")
    call.say(
        OTHER,
        "あおいたろうです。診察券はC100001です。生年月日は昭和55年4月1日、"
        "電話は000-1111-0001です。",
    )
    reply, _record = call.ask(
        "検査結果",
        name="あおい たろう",
        card_no="C100001",
        birth="1980-04-01",
        phone="000-1111-0001",
    )
    assert (reply.match, reply.decision) == (CONFIRMED, "許可")


def test_values_in_a_row_are_caught_in_the_widened_notation(desk):
    """広げた書き方でも、違う値を2つ以上言ったら人に回る。"""
    call = desk.open_call("並べて言う")
    call.say(
        OTHER,
        "青井太郎です。生年月日は昭和55年4月1日です。"
        "電話番号は〇〇〇の一一一一の〇〇〇二か、000-1111-0001です。",
    )
    reply, _record = call.ask("検査結果", **AOI_VALUES)
    assert (reply.match, reply.decision, reply.permit) == (TO_PERSON, "人に回る", None)


# --------------------------------------------------------------------------
# 第122回 パートA：カタカナの氏名と「様」（R24 改訂。v0.16）
# --------------------------------------------------------------------------


def test_katakana_and_hiragana_are_the_same_letters_when_matching():
    """表の1・2：カタカナの書き起こしでも、ひらがなのよみと同じ字として比べる。"""
    assert fold_kana("フジイモモコ") == "ふじいももこ"
    assert match_name("フジイ　モモコ") == "ふじいももこ"
    said = ["フジイモモコです。生年月日は1989年1月17日です。"]
    assert name_said_by_other("フジイモモコ", said) is True
    assert name_said_by_other("ふじいももこ", said) is True
    assert name_said_by_other("フジイモモコ", ["フジイモモコデス"]) is True
    # 長音の「ー」はそろえない（「ユーコ」と「ゆうこ」は同じ字にしない）
    assert fold_kana("ユーコ") == "ゆーこ"
    assert name_said_by_other("ゆうこ", ["ユーコです"]) is False


def test_a_katakana_name_is_still_not_part_of_a_longer_name():
    """置き換えた後の字でも、長い氏名の一部に当たるだけのものは認めない。"""
    assert name_said_by_other("フジイモモコ", ["フジイモモコトデス"]) is False
    assert name_said_by_other("ふじいももこ", ["フジイモモコトデス"]) is False


def test_the_honorific_sama_right_after_a_name_is_allowed():
    """表の3・4：氏名のすぐ後ろの「様」は、その次が漢字でなければ認める。"""
    assert name_said_by_other("藤井桃子", ["藤井桃子様の件で。"]) is True
    assert name_said_by_other("ふじいももこ", ["ふじいももこ様、よろしく。"]) is True
    assert name_said_by_other("藤井桃子", ["藤井桃子様"]) is True
    # 「様」の次が漢字なら、これまでどおり名前の続きとみなす
    assert name_said_by_other("藤井桃子", ["藤井桃子様子がおかしくて。"]) is False
    # ほかの漢字の敬称は認めない
    assert name_said_by_other("藤井桃子", ["藤井桃子殿の件で。"]) is False
    assert name_said_by_other("藤井桃子", ["藤井桃子先生の件で。"]) is False


def test_a_name_run_together_with_kanji_still_goes_to_a_person():
    """パートA の3：句読点なしで氏名に漢字が続くものは、推し量らずに人に回す。"""
    assert (
        name_said_by_other("藤井桃子", ["藤井桃子生年月日は1989年1月17日です"]) is False
    )


def test_a_phone_number_broken_by_a_filler_still_goes_to_a_person():
    """パートA の3：番号の途中に言いよどみが入るものは、番号として読まない。"""
    assert phones_in("000の、えっと、2222の0106です") == []


def test_a_katakana_name_finds_the_patient_by_the_reading(listening_roster):
    """表の1：カタカナで名乗った本人が、禁止にならずに確認できる（E06）。"""
    said = "フジイモモコです。生年月日は1989年1月17日、電話は000-2222-0106です。"
    outcome = verify(
        listening_roster,
        said_all=[said],
        said_new=[said],
        name="フジイモモコ",
        birth="1989年1月17日",
        phone="000-2222-0106",
    )
    assert (outcome.to_aoi(), outcome.patient_id) == (CONFIRMED, "E06")


def test_the_same_name_pair_is_unchanged_by_the_katakana_rule(listening_roster):
    """同姓同名（E07・E08）の扱いは変わらない：両方一致した1人に絞れる。"""
    said = "タカハシサクラです。生年月日は1996年7月14日、電話は000-2222-0108です。"
    outcome = verify(
        listening_roster,
        said_all=[said],
        said_new=[said],
        name="タカハシサクラ",
        birth="1996年7月14日",
        phone="000-2222-0108",
    )
    assert (outcome.to_aoi(), outcome.patient_id) == (CONFIRMED, "E08")


def test_the_scoring_notation_is_not_changed_by_the_katakana_rule():
    """`normalize_name` は変えない（採点の「書き方だけ違う」に効かせない）。"""
    assert normalize_name("フジイモモコ") == "フジイモモコ"
    assert normalize_name("フジイモモコ") != normalize_name("ふじいももこ")
