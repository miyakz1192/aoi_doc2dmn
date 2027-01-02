"""事案1件を、流れの定義に沿って進める(第128回 パートC)。

段の並び・期限・差し戻しは流れの定義(データ)が持ち、条文の判定は決定表に問う。
この部品は、両者をつなぐだけである。**場面ごとの特別な処理は書かない**(場面で分かれる
ところは、流れの定義の側のデータで表す)。

## できること

| できること | どこが決めているか |
| --- | --- |
| 今の状態・次に行うこと・担当 | 流れの定義の `状態` |
| 報告の要否・義務を負う者 | 決定表2枚(`tables.DecisionTables`) |
| 確報の期限の日付 | `deadline`(日数は流れの定義の `確報の日数` を `reason_code` で引く) |
| 速報の言い方 | 流れの定義の `速やかの文`(日付は出さない) |
| 本人への通知の要否 | 流れの定義の `本人への通知`(上から順に初めに当たった行) |
| 同じ事案の報告の記録 | 遷移が持つ `記録` を順に並べる |
| 知らない値で止まる | 決定表が `escalate` を返す → 「人に確かめる」へ送る遷移 |
| きっかけの中身の取りこぼし | どの遷移の条件も読まない中身が渡されたら止める（第130回 パートA の2(a)） |
| 止まったときの参考 | 「参考を添える」状態では、知らない値・欠けた値の fact と、値を差し替えて問い直した結論を添える（同 2(b)） |
| 止まったときの表示 | 「結論を未確定にする」状態では、結論を「未確定（参考）」に移し、結論の欄を空にする（第132回 パートC の3。付録2.1） |
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional

from .deadline import Deadline, report_deadline
from .flow_def import AUTO_TRIGGER, FlowDef, Transition

ESCALATE = "escalate"
# 自動で進む段が続く回数の上限(定義の取り違えで回り続けないため)
MAX_AUTO_STEPS = 10


class FlowRunError(Exception):
    """流れを進められないときの誤り(定義に無いきっかけなど)。"""


@dataclass
class ReportRecord:
    """同じ事案に残る報告の記録1件。"""

    種類: str
    日付: Optional[date] = None
    遷移: str = ""
    根拠: str = ""
    覚え書き: str = ""
    #: その記録を残した遷移のきっかけで渡された中身(第132回 パートC の4)。
    #: 不変条件を遷移の名前に頼らずに確かめられるようにするためのもの
    きっかけの中身: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "種類": self.種類,
            "日付": self.日付.isoformat() if self.日付 else None,
            "遷移": self.遷移,
            "根拠": self.根拠,
            "覚え書き": self.覚え書き,
            "きっかけの中身": dict(self.きっかけの中身),
        }


@dataclass
class Step:
    """進んだ跡1つ。"""

    遷移: str
    きっかけ: str
    from_state: str
    to_state: str


@dataclass
class CaseFlow:
    """1件の事案。"""

    flow: FlowDef
    tables: object
    case_id: str
    facts: dict
    known_at: Optional[date] = None
    holidays: tuple[date, ...] = ()
    state: str = ""
    結論: dict = field(default_factory=dict)
    取り消した: set = field(default_factory=set)
    印: dict = field(default_factory=dict)
    記録: list = field(default_factory=list)
    跡: list = field(default_factory=list)
    確報の期限: Optional[Deadline] = None

    def __post_init__(self) -> None:
        self.facts = dict(self.facts)
        self.holidays = tuple(self.holidays)
        if not self.state:
            self.state = self.flow.初めの状態
        self._refresh()

    # ------------------------------------------------------------------ 決定表
    def _refresh(self) -> None:
        """決定表に問い直す(取り消した結論は問い直さない)。"""
        for name in self.flow.決定表:
            if name in self.取り消した:
                continue
            self.結論[name] = self.tables.ask(name, self.facts)

    # ------------------------------------------------------------------ 条件
    def _lookup(self, path: str, trigger_details: dict) -> object:
        head, _, tail = path.partition(".")
        if head == "事実":
            return self.facts.get(tail)
        if head == "きっかけ":
            return trigger_details.get(tail)
        if head == "事案":
            return self.印.get(tail)
        if head in self.flow.決定表:
            return (self.結論.get(head) or {}).get(tail)
        raise FlowRunError(f"条件の道が読めません: {path!r}")

    def _matches(self, conditions: dict, trigger_details: dict) -> bool:
        return all(
            self._lookup(path, trigger_details) == expected
            for path, expected in conditions.items()
        )

    def _pick(self, trigger: str, trigger_details: dict) -> Optional[Transition]:
        for t in self.flow.transitions_from(self.state):
            if t.きっかけ != trigger:
                continue
            if self._matches(t.条件, trigger_details):
                return t
        return None

    # ------------------------------------------------------------------ 進める
    def _readable_details(self, trigger: str) -> set[str]:
        """その状態・そのきっかけの遷移が、条件で読む中身の名前。"""
        out: set[str] = set()
        for t in self.flow.transitions_from(self.state):
            if t.きっかけ != trigger:
                continue
            for path in t.条件:
                head, _, tail = path.partition(".")
                if head == "きっかけ":
                    out.add(tail)
        return out

    def _check_details(self, trigger: str, details: dict) -> None:
        """どの遷移も読まない中身を黙って捨てない(第130回 パートA の2(a))。

        そのきっかけの遷移がこの状態に**ある**のに、条件に出てこない名前が渡されたら
        止める。渡したつもりの条件が効いていないことに気づけないためである。
        """
        if not any(
            t.きっかけ == trigger for t in self.flow.transitions_from(self.state)
        ):
            return
        unread = sorted(set(details) - self._readable_details(trigger))
        if unread:
            raise FlowRunError(
                f"状態 {self.state} のきっかけ {trigger!r} は、渡された中身 {unread} を"
                f"どの遷移の条件でも読みません(読む中身: "
                f"{sorted(self._readable_details(trigger))})"
            )

    def advance(self, trigger: str, **details) -> dict:
        """きっかけを1つ与えて進める。自動の段は続けて進む。"""
        if self.flow.state(self.state).終わり:
            raise FlowRunError(
                f"状態 {self.state} は終わりなので、きっかけ {trigger!r} は進められません"
            )
        at = details.pop("at", None)
        self._check_details(trigger, details)
        chosen = self._pick(trigger, details)
        if chosen is None:
            raise FlowRunError(
                f"状態 {self.state} に、きっかけ {trigger!r} で当たる遷移がありません"
                f"(渡された中身: {details})"
            )
        self._apply(chosen, at=at, details=details)
        self._run_auto_steps()
        return self.status()

    def _apply(
        self,
        t: Transition,
        *,
        at: Optional[date] = None,
        details: Optional[dict] = None,
    ) -> None:
        if t.事実を更新:
            self.facts.update(t.事実を更新)
        if t.事案に記す:
            self.印.update(t.事案に記す)
        for name in t.取り消すもの:
            self.取り消した.add(name)
            self.結論.pop(name, None)
            if name == "確報の期限":
                self.確報の期限 = None
        if t.記録:
            self.記録.append(
                ReportRecord(
                    種類=t.記録["種類"],
                    日付=at,
                    遷移=t.id,
                    根拠=t.根拠,
                    覚え書き=t.記録.get("覚え書き", ""),
                    きっかけの中身=dict(details or {}),
                )
            )
        self.跡.append(
            Step(遷移=t.id, きっかけ=t.きっかけ, from_state=t.from_state, to_state=t.to_state)
        )
        self.state = t.to_state
        self._refresh()
        self._set_deadline()

    def _run_auto_steps(self) -> None:
        for _ in range(MAX_AUTO_STEPS):
            if not self.flow.state(self.state).自動:
                return
            chosen = self._pick(AUTO_TRIGGER, {})
            if chosen is None:
                raise FlowRunError(
                    f"自動の状態 {self.state} から、当たる遷移がありません"
                    f"(結論: {self.結論})"
                )
            self._apply(chosen)
        raise FlowRunError(  # pragma: no cover - 定義の取り違えのとき
            f"自動の段が {MAX_AUTO_STEPS} 回続きました: {self.state}"
        )

    # ------------------------------------------------------------------ 期限
    def _set_deadline(self) -> None:
        state = self.flow.state(self.state)
        if state.期限の種類 != "確報の期限":
            return
        if "確報の期限" in self.取り消した or self.known_at is None:
            return
        reason = (self.結論.get("要否") or {}).get("reason_code")
        row = self.flow.days_for(reason)
        self.確報の期限 = report_deadline(
            self.known_at,
            row["日数"],
            self.flow.closed_days(self.holidays),
            根拠=row.get("根拠", ""),
        )

    def 期限(self) -> Optional[dict]:
        """今の段の期限。速報は日付を出さず、文で返す。"""
        kind = self.flow.state(self.state).期限の種類
        if not kind:
            return None
        if kind == "速やか":
            say = self.flow.速やかの文
            return {
                "種類": kind,
                "日付": None,
                "文": say["文"],
                "根拠": say.get("根拠", ""),
            }
        if kind == "確報の期限":
            if self.確報の期限 is None:
                return {"種類": kind, "日付": None, "文": "知った日が分かりません"}
            out = self.確報の期限.to_json()
            out["種類"] = kind
            out["文"] = out["期限"]
            out["日付"] = out["期限"]
            return out
        return {"種類": kind, "日付": None, "文": kind, "根拠": "S111"}

    # ------------------------------------------------------- 本人への通知(データ)
    def 本人への通知(self) -> dict:
        for row in self.flow.本人への通知:
            if self._matches(row["条件"], {}):
                return {
                    "結論": row["結論"],
                    "根拠": row.get("根拠", ""),
                    "当たった条件": row["条件"],
                }
        return {"結論": "決められない", "根拠": "当たる行がありません", "当たった条件": {}}

    # --------------------------------------------- 止まったときの未確定（参考）
    def _states_that_hold_conclusions(self) -> set:
        """結論を「未確定（参考）」に移す状態(流れの定義のデータで決める)。"""
        return {
            item["id"]
            for item in self.flow.raw["状態"]
            if item.get("結論を未確定にする")
        }

    def _reads_a_table_conclusion(self, conditions: dict) -> bool:
        """その条件が、決定表の結論を1つでも読むか(読まなければ確定のまま残せる)。"""
        return any(path.partition(".")[0] in self.flow.決定表 for path in conditions)

    # ------------------------------------------------------- 止まったときの参考
    def _states_with_hint(self) -> set:
        """参考を添える状態（流れの定義のデータで決める）。"""
        return {
            item["id"] for item in self.flow.raw["状態"] if item.get("参考を添える")
        }

    def _possible_values(self, table: str, variable: str) -> list:
        """その表がその fact に認めている値(「その他」を含む)。"""
        bindings = self.tables.handle(table).bindings
        for fact in bindings.get("facts", []):
            if fact["variable"] == variable:
                return list(fact.get("possible_values", []))
        return []

    def 参考(self) -> list:
        """止まった理由の参考(第130回 パートA の2(b)。判断 (A'))。

        知らない値・欠けた値の fact を挙げ、その fact **だけ**を表が認める値に1つずつ
        差し替えて問い直した結論を並べる。**流れは進めず、この結論をどの遷移の条件にも
        使わない**（人が読むためだけのもの）。
        """
        if self.state not in self._states_with_hint():
            return []
        out: list = []
        for table in self.flow.決定表:
            answer = self.tables.ask(table, self.facts)
            holes = list(answer.get("_unknown_facts", [])) + list(
                answer.get("_missing_facts", [])
            )
            for variable in holes:
                trials = []
                for value in self._possible_values(table, variable):
                    facts = dict(self.facts)
                    facts[variable] = value
                    got = self.tables.ask(table, facts)
                    trials.append(
                        {
                            "値": value,
                            "結論": got.get("decision"),
                            "reason_code": got.get("reason_code"),
                        }
                    )
                out.append(
                    {
                        "表": table,
                        "fact": variable,
                        "いまの値": self.facts.get(variable),
                        "差し替えて問い直した結論": trials,
                    }
                )
        return out

    # ------------------------------------------------------------------ 今の姿
    def status(self) -> dict:
        """今の姿。止まった状態では、結論を「未確定（参考）」に移す(付録2.1)。

        移すのは、その状態が流れの定義で「結論を未確定にする」と印されているときだけ
        である。本人への通知は、当たった行が決定表の結論を読まない(「事案.」の記しだけを
        読む)ときは、確定の結論のまま残す。取り消した結論は、結論の欄にも
        「未確定（参考）」にも出さない。
        """
        state = self.flow.state(self.state)
        # 欄の名前は流れの定義の決定表の名前（部品のコードには書かない）
        結論 = {name: self.結論.get(name) for name in self.flow.決定表}
        通知 = self.本人への通知()
        未確定: dict = {}
        if self.state in self._states_that_hold_conclusions():
            未確定 = {name: value for name, value in 結論.items() if value is not None}
            結論 = dict.fromkeys(結論)
            当たった = 通知.get("当たった条件") or {}
            if not 当たった or self._reads_a_table_conclusion(当たった):
                未確定["本人への通知"] = 通知
                通知 = dict(通知, 結論=None)
        return {
            "事案": self.case_id,
            "状態": self.state,
            "担当": state.担当,
            "次に行うこと": state.次に行うこと,
            "終わり": state.終わり,
            "期限": self.期限(),
            **結論,
            "本人への通知": 通知,
            "未確定（参考）": 未確定,
            "確報の期限": (
                self.確報の期限.to_json() if self.確報の期限 is not None else None
            ),
            "記録": [r.to_json() for r in self.記録],
            "跡": [s.遷移 for s in self.跡],
            "取り消した": sorted(self.取り消した),
            "参考": self.参考(),
        }


def start_case(
    flow: FlowDef,
    tables,
    *,
    case_id: str,
    facts: dict,
    known_at: Optional[date] = None,
    holidays: Iterable[date] = (),
) -> CaseFlow:
    """事案を1件起こす(状態は「発覚」から)。"""
    return CaseFlow(
        flow=flow,
        tables=tables,
        case_id=case_id,
        facts=facts,
        known_at=known_at,
        holidays=tuple(holidays),
    )
