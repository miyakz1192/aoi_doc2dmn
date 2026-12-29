"""「伝達」の照合の道具(R24・R25・R28。第116回 パートB。**LLM は呼ばない**)。

```
あおいが抜き出した 氏名/診察券番号・生年月日・電話番号
  -> ① 聞き直しの上限（R28。通話ごとに2回まで）
  -> ② 続けて試すことを防ぐ（相手が同じ項目の違う値を2つ以上言った）
  -> ③ 書き方をそろえる（全角・和暦・区切り）。そろえられなければ人に回す
  -> ④ 相手の発言で確かめる（R24。あおいの発言にある値は使わない）
  -> ⑤ 患者を氏名か診察券番号で探し、1人ずつ両方を比べる（R25）
  -> ⑥ あおいには「確認できた・できない・人に回す」だけを返す
```

**あおいに返すのは1語だけである。**どの項目が違ったか、記録の値、候補の人数は返さない
(パートB の5)。判定に渡す値(`birth_match`・`phone_match`)は、あおいを通さずに
`master` の口へ回す。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from .disclosure_records import Patient, Roster, normalize_card_no, normalize_name

#: 発言の話し手
OTHER = "相手"
AOI = "あおい"

#: あおいに返す3つの言葉(これだけを返す)
CONFIRMED = "確認できた"
NOT_CONFIRMED = "確認できない"
TO_PERSON = "人に回す"

#: 判定に渡す比較型の値(あおいの元の表の `birth_match`・`phone_match`)
MATCH = "一致"
MISMATCH = "不一致"
NOT_GIVEN = "未提供"
BIRTH_VARIABLE = "birth_match"
PHONE_VARIABLE = "phone_match"

#: R28: 同じ通話で照合し直せる回数(2回に達したら照合しない)
RETRY_LIMIT = 2

#: 和暦の元年に当たる西暦
ERAS = {"明治": 1868, "大正": 1912, "昭和": 1926, "平成": 1989, "令和": 2019}

_ERA_DATE = re.compile(
    r"(?P<era>明治|大正|昭和|平成|令和)\s*(?P<ey>元|\d{1,2})\s*年"
    r"\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日?"
)
_KANJI_DATE = re.compile(
    r"(?<!\d)(?P<y>\d{4})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日?"
)
_SEP_DATE = re.compile(
    r"(?<![\d\-/.])(?P<y>\d{4})\s*[/\-.]\s*(?P<m>\d{1,2})\s*[/\-.]\s*(?P<d>\d{1,2})(?!\d)"
)
#: 数字と区切りだけの、いちばん長いかたまり(長い数字の一部に当てないため)
_NUMBER_RUN = re.compile(r"\d[\d\-()]*")


def normalize_text(text: str) -> str:
    """全角と半角をそろえる(NFKC)。"""
    return unicodedata.normalize("NFKC", str(text))


def _iso(year: int, month: int, day: int) -> Optional[str]:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def dates_in(text: str) -> list[str]:
    """文の中の日付を、西暦の `YYYY-MM-DD` にそろえて並べる(出てきた順)。

    **年の無い日付(「4月1日」)は取らない。**長い数字の一部にも当てない。和暦
    (明治・大正・昭和・平成・令和。元年を含む)は西暦に直す。
    """
    source = normalize_text(text)
    found: list[tuple[int, str]] = []
    for match in _ERA_DATE.finditer(source):
        era = ERAS[match.group("era")]
        raw = match.group("ey")
        year = era + (1 if raw == "元" else int(raw)) - 1
        got = _iso(year, int(match.group("m")), int(match.group("d")))
        if got:
            found.append((match.start(), got))
    taken = {start for start, _ in found}
    for pattern in (_KANJI_DATE, _SEP_DATE):
        for match in pattern.finditer(source):
            if any(start <= match.start() < start + 12 for start in taken):
                continue
            year = int(match.group("y"))
            if not 1900 <= year <= 2100:
                continue
            got = _iso(year, int(match.group("m")), int(match.group("d")))
            if got:
                found.append((match.start(), got))
    out: list[str] = []
    for _, value in sorted(found):
        if value not in out:
            out.append(value)
    return out


def phones_in(text: str) -> list[str]:
    """文の中の電話番号を、数字だけにそろえて並べる(出てきた順)。

    数字と区切りの**いちばん長いかたまり**を見て、数字が10桁か11桁のものだけを取る。
    **長い数字の一部に当たっただけのものは取らない。**
    """
    source = normalize_text(text)
    out: list[str] = []
    for match in _NUMBER_RUN.finditer(source):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) in (10, 11) and digits not in out:
            out.append(digits)
    return out


def parse_date(value: str) -> Optional[str]:
    """あおいが渡した生年月日を西暦の `YYYY-MM-DD` にそろえる。

    そろえられなければ `None`(**推し量らずに人に回す**)。
    """
    source = normalize_text(value).strip()
    plain = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", source)
    if plain:
        return _iso(int(plain.group(1)), int(plain.group(2)), int(plain.group(3)))
    got = dates_in(source)
    return got[0] if len(got) == 1 else None


def parse_phone(value: str) -> Optional[str]:
    """あおいが渡した電話番号を数字だけにそろえる。そろえられなければ `None`。"""
    source = normalize_text(value).strip()
    if not re.fullmatch(r"[\d\-()\s]+", source):
        return None
    digits = re.sub(r"\D", "", source)
    return digits if len(digits) in (10, 11) else None


@dataclass
class MatchOutcome:
    """照合の結果。`outcome` だけがあおいに返る。"""

    outcome: str
    #: 判定の `master` の口に渡す値(人に回すときは空)
    values: dict[str, str] = field(default_factory=dict)
    #: 記録に残す理由(あおいには返さない)
    reason: str = ""
    #: 照合できた患者(1人に絞れたときだけ)。あおいには返さない
    patient_id: Optional[str] = None
    #: R28 の数え上げに入れるか(照合した回だけ数える)
    counted: bool = False

    def to_aoi(self) -> str:
        """あおいに返すもの。**1語だけ**(パートB の5)。"""
        return self.outcome


def _compare(patient: Patient, birth: Optional[str], phone: Optional[str]) -> dict:
    """1人の記録と比べる(生年月日は `date_match`、電話番号は `exact_match`)。"""
    out: dict[str, str] = {}
    if birth is None:
        out[BIRTH_VARIABLE] = NOT_GIVEN
    else:
        got = parse_date(patient.birth_date)
        out[BIRTH_VARIABLE] = MATCH if got == birth else MISMATCH
    if phone is None:
        out[PHONE_VARIABLE] = NOT_GIVEN
    else:
        got = parse_phone(patient.phone)
        out[PHONE_VARIABLE] = MATCH if got == phone else MISMATCH
    return out


def _both_match(compared: dict) -> bool:
    return compared.get(BIRTH_VARIABLE) == MATCH and compared.get(PHONE_VARIABLE) == MATCH


def _given_mismatch(birth: Optional[str], phone: Optional[str]) -> dict:
    """言われた項目は「不一致」、言われていない項目は「未提供」。"""
    return {
        BIRTH_VARIABLE: MISMATCH if birth is not None else NOT_GIVEN,
        PHONE_VARIABLE: MISMATCH if phone is not None else NOT_GIVEN,
    }


def verify(
    roster: Roster,
    *,
    said_all: list[str],
    said_new: list[str],
    name: Optional[str] = None,
    card_no: Optional[str] = None,
    birth: Optional[str] = None,
    phone: Optional[str] = None,
    misses: int = 0,
) -> MatchOutcome:
    """1回の照合(R24・R25・R28)。

    `said_all` は**相手の発言だけ**を並べたもの(あおいの発言は入れない)。`said_new` は
    前の照合より後の相手の発言。`misses` はこの通話でこれまでに両方一致にならなかった
    回数。
    """
    # ① R28: 聞き直しは1回まで(2回に達したら、この通話では照合しない)
    if misses >= RETRY_LIMIT:
        return MatchOutcome(TO_PERSON, reason="retry_limit")
    # ② 続けて試すことを防ぐ(既定採用。前の照合より後に、同じ項目の違う値が2つ以上)
    if len(set(sum((dates_in(text) for text in said_new), []))) >= 2:
        return MatchOutcome(TO_PERSON, reason="multiple_birth_dates")
    if len(set(sum((phones_in(text) for text in said_new), []))) >= 2:
        return MatchOutcome(TO_PERSON, reason="multiple_phones")
    # ③ 書き方をそろえる。そろえられなければ推し量らずに人に回す
    wanted_birth = None
    if birth is not None:
        wanted_birth = parse_date(birth)
        if wanted_birth is None:
            return MatchOutcome(TO_PERSON, reason="unparsable_birth")
    wanted_phone = None
    if phone is not None:
        wanted_phone = parse_phone(phone)
        if wanted_phone is None:
            return MatchOutcome(TO_PERSON, reason="unparsable_phone")
    # ④ R24: 相手の発言の中にあるか(あおいの発言にある値は使わない)
    if wanted_birth is not None and not any(
        wanted_birth in dates_in(text) for text in said_all
    ):
        return MatchOutcome(TO_PERSON, reason="birth_not_said_by_other")
    if wanted_phone is not None and not any(
        wanted_phone in phones_in(text) for text in said_all
    ):
        return MatchOutcome(TO_PERSON, reason="phone_not_said_by_other")
    # ⑤ R25: 氏名か診察券番号で探す(生年月日・電話番号では探さない)
    if not roster.available:
        return MatchOutcome(TO_PERSON, reason="roster_unavailable")
    if card_no:
        candidates = roster.by_card_no(card_no)
    elif name:
        candidates = roster.by_name(name)
    else:
        return MatchOutcome(TO_PERSON, reason="no_name_or_card_no")
    if len(candidates) == 1:
        compared = _compare(candidates[0], wanted_birth, wanted_phone)
        matched = _both_match(compared)
        return MatchOutcome(
            CONFIRMED if matched else NOT_CONFIRMED,
            values=compared,
            reason="single_candidate",
            patient_id=candidates[0].patient_id if matched else None,
            counted=not matched,
        )
    if len(candidates) >= 2:
        both = [p for p in candidates if _both_match(_compare(p, wanted_birth, wanted_phone))]
        if len(both) == 1:
            return MatchOutcome(
                CONFIRMED,
                values={BIRTH_VARIABLE: MATCH, PHONE_VARIABLE: MATCH},
                reason="one_of_many",
                patient_id=both[0].patient_id,
            )
        if len(both) >= 2:
            # 両方一致が2人以上。値を渡さない(人に回る)
            return MatchOutcome(TO_PERSON, reason="many_both_match", counted=True)
        return MatchOutcome(
            NOT_CONFIRMED,
            values=_given_mismatch(wanted_birth, wanted_phone),
            reason="none_of_many",
            counted=True,
        )
    # 候補がいない(名簿に無い氏名・診察券番号)。言われた項目は「不一致」
    return MatchOutcome(
        NOT_CONFIRMED,
        values=_given_mismatch(wanted_birth, wanted_phone),
        reason="not_in_roster",
        counted=True,
    )
