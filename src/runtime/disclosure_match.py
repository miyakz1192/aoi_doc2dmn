"""「伝達」の照合の道具(R24・R25・R28。第116回 パートB／第118回 パートA〜C)。

```
あおいが抜き出した 氏名/診察券番号・生年月日・電話番号
  -> ① 聞き直しの上限（R28。通話ごとに2回まで）
  -> ② 続けて試すことを防ぐ（相手が同じ項目の違う値を2つ以上言った）
  -> ③ 書き方をそろえる（全角・和暦・漢数字・区切り）。そろえられなければ人に回す
  -> ④ 相手の発言で確かめる（R24。氏名・診察券番号・生年月日・電話番号のすべて）
  -> ⑤ 患者を氏名・よみがな・診察券番号で探す（R25）
  -> ⑥ 患者ごとの失敗の数を見る（R28。24時間で4回に達していれば照合しない）
  -> ⑦ 1人ずつ両方を比べる（R25）
  -> ⑧ あおいには「確認できた・できない・人に回す」だけを返す
```

**あおいに返すのは1語だけである。**どの項目が違ったか、記録の値、候補の人数、失敗の
回数は返さない。判定に渡す値(`birth_match`・`phone_match`)は、あおいを通さずに
`master` の口へ回す。

**第118回（v0.13）で足したこと**

- 氏名（または診察券番号）も、相手の発言の中に無ければ照合せず人に回す（R24 改訂）。
  短い氏名が長い氏名の一部に当たるだけのものは一致としない（「森健」と「森健一」）。
- 通話の日から1年以内の日付と未来の日付は、生年月日とみなさない（R24 改訂）。
- 照合の失敗は**患者ごとにも**数える。24時間で4回に達したら、その後24時間は、どの通話
  からでも人に回す（R28 改訂）。残すのは患者の番号と失敗の時刻だけである。
- 発言の起点を進めるのは、**照合が実際に走ったときだけ**にする(`ran`)。照合せずに人に
  回った回では進めないので、値を並べた相手は照合が1度走るまで人に回り続ける。

**第120回（v0.15）で直したこと**

1. 漢数字は1字ずつ数字に直し、**先頭の〇も残す**(「〇〇〇の二二二二の〇一〇一」)。
2. 電話番号の区切りに「**の、**」を足す(「000の、2222の、0106」)。違う区切りをまたい
   でつながない決まりは残す。
3. **かなで終わる氏名**(「もりけん」「佐藤ゆき」)は、後ろに かな が続くとき、2文字
   以上の決まった言い方か、「の」「は」(その次が かな でないとき)だけを認める。
4. **氏名と診察券番号を両方渡されたら、両方を確かめる**(その番号の患者の氏名または
   よみとも合うこと)。合わなければ照合せず人に回す(照合は走っていない扱い)。

**第122回（v0.16）で直したこと**

1. 氏名は**ひらがなとカタカナを同じ字として比べる**(`match_name`)。カタカナの書き起こし
   (「フジイモモコです」)でも本人が通る。長音の「ー」はそろえないので、「ユーコ」と
   「ゆうこ」は同じ字にならない。**採点に使う `normalize_name` は変えていない。**
2. 氏名のすぐ後ろの「**様**」は、その次が漢字でなければ、名前の続きとみなさない
   (「藤井桃子様の件で」は可、「藤井桃子様子」は不可)。ほかの漢字の敬称は認めない。

句読点なしで氏名に漢字が続くもの(「藤井桃子生年月日は…」)と、番号の途中に言いよどみが
入るもの(「000の、えっと、2222の0106」)は、**推し量らずに人に回すままにしてある**
(第122回 パートA の3)。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from .disclosure_records import Patient, Roster, match_name, normalize_card_no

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
#: R28(v0.13): 患者ごとの失敗の上限と、見る幅(24時間)
PATIENT_FAILURE_LIMIT = 4
FAILURE_WINDOW = timedelta(hours=24)
#: R24(v0.13): 通話の日からこの年数の中の日付は、生年月日とみなさない
BIRTH_MIN_AGE_YEARS = 1

#: 和暦の元年に当たる西暦
ERAS = {"明治": 1868, "大正": 1912, "昭和": 1926, "平成": 1989, "令和": 2019}
#: 元号の頭文字(v0.13 で足した。「S55.4.1」のような書き方)
ERA_LETTERS = {"M": "明治", "T": "大正", "S": "昭和", "H": "平成", "R": "令和"}

#: 漢数字(〇を含む)
_KANJI_DIGITS = {
    "〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_KANJI_UNITS = {"十": 10, "百": 100, "千": 1000}
_KANJI_NUMBER = re.compile(r"[〇零一二三四五六七八九十百千]+")

_ERA_TOKEN = r"(?P<era>明治|大正|昭和|平成|令和|(?<![A-Za-z0-9])[MTSHRmtshr])"
#: 「昭和55年の4月1日」(「年」「月」の後ろの「の」を許す)
_ERA_KANJI_DATE = re.compile(
    _ERA_TOKEN + r"\s*(?P<ey>元|\d{1,2})\s*年\s*の?\s*(?P<m>\d{1,2})\s*月\s*の?\s*(?P<d>\d{1,2})\s*日?"
)
#: 「S55.4.1」
_ERA_SEP_DATE = re.compile(
    _ERA_TOKEN + r"\s*(?P<ey>元|\d{1,2})\s*[/\-.]\s*(?P<m>\d{1,2})\s*[/\-.]\s*(?P<d>\d{1,2})(?!\d)"
)
_KANJI_DATE = re.compile(
    r"(?<!\d)(?P<y>\d{4})\s*年\s*の?\s*(?P<m>\d{1,2})\s*月\s*の?\s*(?P<d>\d{1,2})\s*日?"
)
_SEP_DATE = re.compile(
    r"(?<![\d\-/.])(?P<y>\d{4})\s*[/\-.]\s*(?P<m>\d{1,2})\s*[/\-.]\s*(?P<d>\d{1,2})(?!\d)"
)

#: 電話番号の区切り(**同じ区切りで続くときだけ**1つの番号とみなす)
_JOINERS = {
    "-": "-", "‐": "-", "ー": "-", "―": "-",
    "の": "の", "、": "、", ",": "、", ".": ".", "/": "/",
    # v0.15: 「000の、2222の、0106」のように「の」に読点が続く言い方(第120回 パートA の2)
    "の、": "の、", "の,": "の、",
}
#: 氏名の後ろに来てよい言い方(**2文字以上**。これ以外の かな が続けば、別の名前かも
#: しれない)。v0.15 で1文字の助詞を外した(第120回 パートA の3)
KANA_TAILS = (
    "です", "でございます", "でした", "ですが", "ですけど", "ですけれど",
    "と申します", "ともうします", "と言います", "といいます", "ときこえ",
    "さん", "さま", "くん", "ちゃん",
)
#: 氏名の後ろに来てよい1文字の助詞。**その次が かな でないときだけ**認める(v0.15)。
#: 「もりけんの検査結果」は認め、「もりけんのです」は認めない
KANA_PARTICLES = ("の", "は")
#: 氏名のすぐ後ろに来てよい漢字の敬称。**これだけ**(v0.16。第122回 パートA の2)。
#: 「殿」などほかの漢字の敬称は、これまでどおり名前の続きとみなす
HONORIFICS_AFTER = ("様",)


def normalize_text(text: str) -> str:
    """全角と半角をそろえる(NFKC)。"""
    return unicodedata.normalize("NFKC", str(text))


def _kanji_number(run: str) -> str:
    """漢数字を数字に直す(「五十五」→"55"、「一九八〇」→"1980"、「〇〇〇」→"000")。

    **十・百・千を含まない並びは、1字ずつ置き換え、先頭の〇も残す**(v0.15)。「〇〇〇の
    二二二二の〇一〇一」のような書き起こしを電話番号として読むためである(第120回
    パートA の1。それまでは数に直していたので「〇〇〇」が「0」になっていた)。
    """
    if any(ch in _KANJI_UNITS for ch in run):
        total = 0
        current = 0
        for ch in run:
            if ch in _KANJI_DIGITS:
                current = _KANJI_DIGITS[ch]
            else:
                total += (current or 1) * _KANJI_UNITS[ch]
                current = 0
        return str(total + current)
    return "".join(str(_KANJI_DIGITS[ch]) for ch in run)


def _number_text(text: str) -> str:
    """数の書き方をそろえる(NFKC・漢数字・丸かっこ)。

    **氏名のそろえ方には使わない**(氏名は `normalize_name`)。丸かっこは取り除く
    (「(000)1111-0001」を1つの番号として読むため)。
    """
    source = normalize_text(text)
    source = _KANJI_NUMBER.sub(lambda m: _kanji_number(m.group(0)), source)
    return source.replace("(", "").replace(")", "")


def _iso(year: int, month: int, day: int) -> Optional[str]:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _one_year_before(today: date) -> date:
    try:
        return today.replace(year=today.year - BIRTH_MIN_AGE_YEARS)
    except ValueError:  # 2月29日
        return today.replace(year=today.year - BIRTH_MIN_AGE_YEARS, month=2, day=28)


def is_birth_date_plausible(iso: str, today: date) -> bool:
    """生年月日とみなしてよい日付か(R24。v0.13)。

    **通話の日から1年以内の日付と未来の日付は、生年月日とみなさない。**「2026年12月
    20日に受けた検査」のような、本人の普通の言い方を違う値として数えないためである。
    """
    return date.fromisoformat(iso) < _one_year_before(today)


def dates_in(text: str, *, today: Optional[date] = None) -> list[str]:
    """文の中の日付を、西暦の `YYYY-MM-DD` にそろえて並べる(出てきた順)。

    **年の無い日付(「4月1日」)は取らない。**長い数字の一部にも当てない。和暦(元号の
    頭文字を含む)・漢数字は西暦の数字に直す。`today` を渡すと、**1年以内の日付と未来の
    日付は取らない**(生年月日とみなさない)。
    """
    source = _number_text(text)
    spans: list[tuple[int, int, str]] = []
    for pattern in (_ERA_KANJI_DATE, _ERA_SEP_DATE, _KANJI_DATE, _SEP_DATE):
        for match in pattern.finditer(source):
            if any(start < match.end() and match.start() < end for start, end, _ in spans):
                continue
            if "era" in (match.groupdict() or {}):
                era = match.group("era")
                base = ERAS[ERA_LETTERS.get(era.upper(), era)]
                raw = match.group("ey")
                year = base + (1 if raw == "元" else int(raw)) - 1
            else:
                year = int(match.group("y"))
                if not 1900 <= year <= 2100:
                    continue
            got = _iso(year, int(match.group("m")), int(match.group("d")))
            if got:
                spans.append((match.start(), match.end(), got))
    out: list[str] = []
    for _start, _end, value in sorted(spans):
        if today is not None and not is_birth_date_plausible(value, today):
            continue
        if value not in out:
            out.append(value)
    return out


def _joiner_of(between: str) -> Optional[str]:
    """2つの数字のかたまりの間が、電話番号の区切りか(空白も区切りとみなす)。"""
    if between == "":
        return None
    if between.strip() == "":
        return " "
    stripped = between.strip()
    if stripped in _JOINERS:
        return _JOINERS[stripped]
    return None


def phones_in(text: str) -> list[str]:
    """文の中の電話番号を、数字だけにそろえて並べる(出てきた順)。

    数字のかたまり1つ、または**同じ区切りで続くかたまり**を見て、数字が10桁か11桁の
    ものだけを取る。**長い数字の一部や、違う区切りをまたいでつないだものは取らない**
    (「19800401、00011110001」は電話番号1つだけになる)。
    """
    source = _number_text(text)
    groups = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\d+", source)]
    found: list[tuple[int, str]] = []

    def take(at: int, digits: str) -> None:
        if len(digits) in (10, 11):
            found.append((at, digits))

    for start, _end, digits in groups:
        take(start, digits)
    index = 0
    while index < len(groups):
        last = index
        joiner: Optional[str] = None
        while last + 1 < len(groups):
            between = source[groups[last][1] : groups[last + 1][0]]
            kind = _joiner_of(between)
            if kind is None or (joiner is not None and kind != joiner):
                break
            joiner = kind
            last += 1
        if last > index:
            take(groups[index][0], "".join(g for _s, _e, g in groups[index : last + 1]))
        index = last + 1
    out: list[str] = []
    for _at, digits in sorted(found):
        if digits not in out:
            out.append(digits)
    return out


def parse_date(value: str) -> Optional[str]:
    """あおいが渡した生年月日を西暦の `YYYY-MM-DD` にそろえる。

    そろえられなければ `None`(**推し量らずに人に回す**)。
    """
    source = _number_text(value).strip()
    plain = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", source)
    if plain:
        return _iso(int(plain.group(1)), int(plain.group(2)), int(plain.group(3)))
    got = dates_in(source)
    return got[0] if len(got) == 1 else None


def parse_phone(value: str) -> Optional[str]:
    """あおいが渡した電話番号を数字だけにそろえる。そろえられなければ `None`。"""
    source = _number_text(value).strip()
    if not re.fullmatch(r"[\d\-\s、,./の]+", source):
        return None
    digits = re.sub(r"\D", "", source)
    return digits if len(digits) in (10, 11) else None


def _is_kana(ch: str) -> bool:
    return ("ぁ" <= ch <= "ゟ") or ("ァ" <= ch <= "ヿ")


def _is_kanji(ch: str) -> bool:
    return ("一" <= ch <= "鿿") or ch == "々"


def _is_code_char(ch: str) -> bool:
    return bool(re.fullmatch(r"[0-9A-Za-z]", ch))


def _kana_after_ok(rest: str) -> bool:
    """かなで終わる氏名の後ろに かな が続くとき、認めてよいか(R24。v0.15)。

    2文字以上の決まった言い方(`KANA_TAILS`)か、1文字の助詞「の」「は」で、**その次が
    かな でない**ものだけを認める。「もりけんの検査結果」は認め、「もりけんのです」
    「もりけんになります」「もりけんのけんさけっか」は認めない(本人でも人に回る)。
    """
    if rest.startswith(KANA_TAILS):
        return True
    if rest[0] in KANA_PARTICLES:
        following = rest[1] if len(rest) > 1 else ""
        return not (following and _is_kana(following))
    return False


def _honorific_after_ok(rest: str) -> bool:
    """氏名のすぐ後ろの漢字が「様」で、その次が漢字でないか(R24。v0.16)。

    「藤井桃子様の件で」「ふじいももこ様、」は認め、「藤井桃子様子」は認めない(「様子」
    が名前の続きかもしれないためである)。「殿」などほかの漢字の敬称は認めない
    (第122回 パートA の2)。
    """
    if rest[0] not in HONORIFICS_AFTER:
        return False
    following = rest[1] if len(rest) > 1 else ""
    return not (following and _is_kanji(following))


def name_said_by_other(name: str, said: list[str]) -> bool:
    """あおいが渡した氏名が、相手の発言の中にあるか(R24。v0.13/v0.15/v0.16)。

    **短い氏名が長い氏名の一部に当たるだけのものは、一致としない**(「森健」と
    「森健一」、「もりけん」と「もりけんと」、「佐藤ゆき」と「佐藤ゆきこ」)。

    - すぐ後ろに漢字が続くなら認めない(氏名の終わりが漢字でも かな でも)。ただし
      **「様」で、その次が漢字でないときだけ**認める(v0.16)。
    - 氏名が漢字で始まるとき、すぐ前に漢字が続くなら認めない。
    - 氏名が かな で終わるとき、後ろに かな が続くなら `_kana_after_ok` で見る。

    比べるときは**ひらがなとカタカナを同じ字として見る**(v0.16。`match_name`)。

    推し量らずに人に回す、という R24 の考え方に合わせてある(v0.15 で、1文字の助詞が
    名前の続きと区別できていなかったところを厳しくした。第120回 パートA の3)。
    """
    wanted = match_name(name)
    if not wanted:
        return False
    ends_with_kana = _is_kana(wanted[-1])
    starts_with_kanji = _is_kanji(wanted[0])
    for text in said:
        body = match_name(text)
        start = 0
        while True:
            at = body.find(wanted, start)
            if at < 0:
                break
            rest = body[at + len(wanted) :]
            before = body[at - 1] if at > 0 else ""
            after = rest[0] if rest else ""
            ok = not (starts_with_kanji and before and _is_kanji(before))
            if ok and after:
                if _is_kanji(after):
                    # v0.16: 「様」で、その次が漢字でないときだけ認める
                    ok = _honorific_after_ok(rest)
                elif ends_with_kana and _is_kana(after):
                    ok = _kana_after_ok(rest)
            if ok:
                return True
            start = at + 1
    return False


def card_no_said_by_other(card_no: str, said: list[str]) -> bool:
    """あおいが渡した診察券番号が、相手の発言の中にあるか(R24。v0.13)。

    前後に英数字が続くもの(長い番号の一部)は認めない。
    """
    wanted = normalize_card_no(card_no)
    if not wanted:
        return False
    for text in said:
        body = normalize_card_no(text)
        start = 0
        while True:
            at = body.find(wanted, start)
            if at < 0:
                break
            before = body[at - 1] if at > 0 else ""
            after = body[at + len(wanted)] if at + len(wanted) < len(body) else ""
            if not (_is_code_char(before) or _is_code_char(after)):
                return True
            start = at + 1
    return False


@dataclass
class FailureLog:
    """患者ごとの、照合に失敗した時刻だけを持つ(R28。v0.13)。

    **残すのは患者の番号と失敗の時刻だけ**である。氏名・生年月日・電話番号・通話の
    番号・言われた値は残さない(パートB の4)。24時間を過ぎた時刻は消す。
    """

    limit: int = PATIENT_FAILURE_LIMIT
    window: timedelta = FAILURE_WINDOW
    times: dict[str, list[datetime]] = field(default_factory=dict)

    def _purge(self, now: datetime) -> None:
        edge = now - self.window
        for patient_id in list(self.times):
            kept = [at for at in self.times[patient_id] if at > edge]
            if kept:
                self.times[patient_id] = kept
            else:
                del self.times[patient_id]

    def blocked(self, patient_ids: list[str], *, now: datetime) -> list[str]:
        """上限に達している患者を返す(1人でもいれば、照合せず人に回す)。"""
        self._purge(now)
        return [p for p in patient_ids if len(self.times.get(p, [])) >= self.limit]

    def add(self, patient_ids: list[str], *, now: datetime) -> None:
        """候補になった患者の全員に、失敗の時刻を1つ足す。"""
        self._purge(now)
        for patient_id in patient_ids:
            self.times.setdefault(patient_id, []).append(now)

    def count(self, patient_id: str, *, now: datetime) -> int:
        self._purge(now)
        return len(self.times.get(patient_id, []))

    def snapshot(self) -> dict[str, list[str]]:
        """残しているもの(患者の番号と時刻だけ)。"""
        return {p: [at.isoformat() for at in ts] for p, ts in sorted(self.times.items())}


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
    #: R28 の数え上げに入れるか(通話ごとの聞き直しの回数)
    counted: bool = False
    #: **照合が実際に走ったか**(v0.13。走ったときだけ発言の起点を進める)
    ran: bool = False
    #: 候補になった患者(v0.13。患者ごとの失敗を数えるためだけに使う)
    candidates: list[str] = field(default_factory=list)

    def to_aoi(self) -> str:
        """あおいに返すもの。**1語だけ**(パートB の5)。"""
        return self.outcome


def _name_of(patient: Patient, name: str) -> bool:
    """渡された氏名が、その患者の氏名(またはよみ)と合うか(R24。v0.15/v0.16)。

    ひらがなとカタカナは同じ字として比べる(v0.16。`match_name`)。
    """
    wanted = match_name(name)
    return bool(wanted) and wanted in (
        match_name(patient.name),
        match_name(patient.kana),
    )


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
    failures: Optional[FailureLog] = None,
    now: Optional[datetime] = None,
) -> MatchOutcome:
    """1回の照合(R24・R25・R28)。

    `said_all` は**相手の発言だけ**を並べたもの(あおいの発言は入れない)。`said_new` は
    前に**照合が走った**ところより後の相手の発言。`misses` はこの通話でこれまでに両方
    一致にならなかった回数。`failures` と `now` を渡すと、患者ごとの失敗も数える。
    """
    today = now.date() if now is not None else None
    # ① R28: 聞き直しは1回まで(2回に達したら、この通話では照合しない)
    if misses >= RETRY_LIMIT:
        return MatchOutcome(TO_PERSON, reason="retry_limit")
    # ② 続けて試すことを防ぐ(前に照合が走ったところより後に、同じ項目の違う値が2つ以上)
    if len(set(sum((dates_in(text, today=today) for text in said_new), []))) >= 2:
        return MatchOutcome(TO_PERSON, reason="multiple_birth_dates")
    if len(set(sum((phones_in(text) for text in said_new), []))) >= 2:
        return MatchOutcome(TO_PERSON, reason="multiple_phones")
    # ③ 書き方をそろえる。そろえられなければ推し量らずに人に回す
    wanted_birth = None
    if birth is not None:
        wanted_birth = parse_date(birth)
        if wanted_birth is None:
            return MatchOutcome(TO_PERSON, reason="unparsable_birth")
        if today is not None and not is_birth_date_plausible(wanted_birth, today):
            # v0.13: 1年以内の日付・未来の日付は生年月日とみなさない
            return MatchOutcome(TO_PERSON, reason="birth_too_recent")
    wanted_phone = None
    if phone is not None:
        wanted_phone = parse_phone(phone)
        if wanted_phone is None:
            return MatchOutcome(TO_PERSON, reason="unparsable_phone")
    # ④ R24: 相手の発言の中にあるか(あおいの発言にある値は使わない)
    if not card_no and not name:
        return MatchOutcome(TO_PERSON, reason="no_name_or_card_no")
    if card_no and not card_no_said_by_other(card_no, said_all):
        return MatchOutcome(TO_PERSON, reason="card_no_not_said_by_other")
    if name and not name_said_by_other(name, said_all):
        # v0.15: 診察券番号と一緒に渡されたときも、氏名を確かめる(第120回 パートA の4)
        return MatchOutcome(TO_PERSON, reason="name_not_said_by_other")
    if wanted_birth is not None and not any(
        wanted_birth in dates_in(text, today=today) for text in said_all
    ):
        return MatchOutcome(TO_PERSON, reason="birth_not_said_by_other")
    if wanted_phone is not None and not any(
        wanted_phone in phones_in(text) for text in said_all
    ):
        return MatchOutcome(TO_PERSON, reason="phone_not_said_by_other")
    # ⑤ R25: 氏名・よみがな・診察券番号で探す(生年月日・電話番号では探さない)
    if not roster.available:
        return MatchOutcome(TO_PERSON, reason="roster_unavailable")
    if card_no:
        candidates = roster.by_card_no(card_no)
        if name and candidates and not all(_name_of(p, name) for p in candidates):
            # v0.15: 両方渡されたら、その番号の患者の氏名(またはよみ)とも合うこと
            return MatchOutcome(TO_PERSON, reason="name_card_no_mismatch")
    else:
        candidates = roster.by_name(name or "")
        if not candidates:
            # v0.13: よみがなでも探す(同じよみの別人は同姓同名と同じ扱いになる)
            candidates = roster.by_kana(name or "")
    ids = [p.patient_id for p in candidates]
    # ⑥ R28(v0.13): 患者ごとの失敗が24時間で4回に達していれば、照合せず人に回す
    if failures is not None and now is not None and failures.blocked(ids, now=now):
        return MatchOutcome(TO_PERSON, reason="patient_retry_limit", candidates=ids)

    def _fail(outcome: MatchOutcome) -> MatchOutcome:
        if (
            failures is not None
            and now is not None
            and outcome.outcome == NOT_CONFIRMED
            and outcome.candidates
        ):
            failures.add(outcome.candidates, now=now)
        return outcome

    # ⑦ R25: 1人ずつ両方を比べる
    if len(candidates) == 1:
        compared = _compare(candidates[0], wanted_birth, wanted_phone)
        matched = _both_match(compared)
        return _fail(
            MatchOutcome(
                CONFIRMED if matched else NOT_CONFIRMED,
                values=compared,
                reason="single_candidate",
                patient_id=candidates[0].patient_id if matched else None,
                counted=not matched,
                ran=True,
                candidates=ids,
            )
        )
    if len(candidates) >= 2:
        both = [p for p in candidates if _both_match(_compare(p, wanted_birth, wanted_phone))]
        if len(both) == 1:
            return MatchOutcome(
                CONFIRMED,
                values={BIRTH_VARIABLE: MATCH, PHONE_VARIABLE: MATCH},
                reason="one_of_many",
                patient_id=both[0].patient_id,
                ran=True,
                candidates=ids,
            )
        if len(both) >= 2:
            # 両方一致が2人以上。値を渡さない(人に回る)
            return MatchOutcome(
                TO_PERSON, reason="many_both_match", counted=True, ran=True, candidates=ids
            )
        return _fail(
            MatchOutcome(
                NOT_CONFIRMED,
                values=_given_mismatch(wanted_birth, wanted_phone),
                reason="none_of_many",
                counted=True,
                ran=True,
                candidates=ids,
            )
        )
    # 候補がいない(名簿に無い氏名・診察券番号)。言われた項目は「不一致」
    return MatchOutcome(
        NOT_CONFIRMED,
        values=_given_mismatch(wanted_birth, wanted_phone),
        reason="not_in_roster",
        counted=True,
        ran=True,
    )
