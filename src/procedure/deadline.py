"""確報の期限の日付を出す(通則編 3-5 の S106・S109・S113・S114)。

決定表の側には、数のしきい値を比べるプリミティブも日付を足すプリミティブも無い
(第127回 要判断2 (B'))。日数の計算と休みの繰り下げは、この流れの側に置く。

| 何を | どこから | 文 |
| --- | --- | --- |
| 起算点 | 知った日を**1日目**とする | S109 |
| 日数 | 30日(規則第7条第3号の事態は60日) | S106・S107 |
| 数え方 | 土日・祝日も数に**含める** | S113 |
| 繰り下げ | 30日目・60日目が土日・祝日・年末年始閉庁日(12月29日〜1月3日)なら繰り下げる | S114 |

S114 の「その翌日」が**また休み**だった場合の扱いは、2027-01-02 の Kazuhiro さんの判断で
「休みの明けた日まで延ばす」とした。**これは私たちの解釈で、連休の扱いを明記した資料は
見つかっていない**(行政機関の休日に関する法律第2条の趣旨に合わせた)。文字どおり1日だけ
繰り下げる読みもある。

**祝日の一覧は呼ぶ側から渡す**(部品に持たない)。年ごとに変わるものを部品に埋めると、
年が変われば黙って間違えるため。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable

# 繰り下げを無限に続けないための上限(連休がこれを超えることはない)
MAX_SHIFT_DAYS = 30


def parse_month_day(text: str) -> tuple[int, int]:
    """流れの定義の "12-29" を (12, 29) にする。"""
    month, day = text.split("-")
    return int(month), int(day)


@dataclass(frozen=True)
class ClosedDays:
    """役所が閉まっている日の決まり(S114)。"""

    holidays: frozenset[date] = frozenset()
    year_end: frozenset[tuple[int, int]] = frozenset()

    @classmethod
    def of(
        cls,
        holidays: Iterable[date] = (),
        year_end: Iterable[str | tuple[int, int]] = (),
    ) -> "ClosedDays":
        parsed = {
            parse_month_day(x) if isinstance(x, str) else tuple(x) for x in year_end
        }
        return cls(frozenset(holidays), frozenset(parsed))  # type: ignore[arg-type]

    def why_closed(self, day: date) -> str:
        """その日が閉庁日なら理由を返す。開いていれば空文字。"""
        if day in self.holidays:
            return "祝日"
        if (day.month, day.day) in self.year_end:
            return "年末年始閉庁日"
        if day.weekday() == 5:
            return "土曜"
        if day.weekday() == 6:
            return "日曜"
        return ""

    def is_closed(self, day: date) -> bool:
        return bool(self.why_closed(day))


@dataclass
class Deadline:
    """期限の日付と、その出どころ。"""

    日数: int
    起算日: date
    n日目: date
    期限: date
    繰り下げた日数: int = 0
    繰り下げの理由: list[str] = field(default_factory=list)
    根拠: str = ""

    def to_json(self) -> dict:
        return {
            "日数": self.日数,
            "起算日": self.起算日.isoformat(),
            "n日目": self.n日目.isoformat(),
            "期限": self.期限.isoformat(),
            "繰り下げた日数": self.繰り下げた日数,
            "繰り下げの理由": list(self.繰り下げの理由),
            "根拠": self.根拠,
        }


def report_deadline(
    known_at: date, days: int, closed: ClosedDays, *, 根拠: str = ""
) -> Deadline:
    """知った日を1日目として days 日目を出し、閉庁日なら繰り下げる。"""
    if days < 1:
        raise ValueError(f"日数は1以上でなければなりません: {days}")
    nth = known_at + timedelta(days=days - 1)
    day = nth
    reasons: list[str] = []
    for _ in range(MAX_SHIFT_DAYS):
        why = closed.why_closed(day)
        if not why:
            break
        reasons.append(f"{day.isoformat()} は{why}")
        day += timedelta(days=1)
    else:  # pragma: no cover - 連休が30日続くことはない
        raise ValueError(f"繰り下げが {MAX_SHIFT_DAYS} 日を超えました: {nth}")
    return Deadline(
        日数=days,
        起算日=known_at,
        n日目=nth,
        期限=day,
        繰り下げた日数=(day - nth).days,
        繰り下げの理由=reasons,
        根拠=根拠,
    )
