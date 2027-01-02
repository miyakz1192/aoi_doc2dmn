"""流れの定義(データ)を読む(第127回 要判断1 (A)。第128回)。

IR・登録簿(`registry/`)・取得元(R18〜R20)の**外**のデータである。条文の判定に当たる
遷移の条件は、決定表の出力(`要否.decision` など)で書く。

## 条件の書き方

条件は「道の名前 → 期待する値」の対応で、**すべて**一致したときに当たる。道の名前は、
次の入れ物への参照である。

| 道 | 何を指すか |
| --- | --- |
| `要否.decision` / `要否.reason_code` | 「漏えい等報告の要否」の表の出力 |
| `義務者.decision` / `義務者.reason_code` | 「報告の義務を負う者」の表の出力 |
| `事実.<fact>` | その事案の事実(決定表に渡すもの) |
| `きっかけ.<名前>` | きっかけと一緒に渡された中身(「全事項を報告できた」など) |
| `事案.<名前>` | 事案に記した印(「報告対象事態でないと判明」など) |

## 遷移が持てるもの

| 欄 | 何をするか |
| --- | --- |
| `事実を更新` | 事案の事実を書き換える(例: 委託元に通知した) |
| `事案に記す` | 事案に印を付ける(例: 報告対象事態でないと判明) |
| `取り消すもの` | 前に出した結論を取り下げ、以後問い直さない(例: 要否・義務者・確報の期限) |
| `記録` | 報告の記録を1件残す(速報・確報・追完など) |

`自動` の状態は、きっかけを待たずに、条件に当たる遷移をその場で進む(判定の結果で次が
決まる段)。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .deadline import ClosedDays

AUTO_TRIGGER = "（自動）判定の結果による"
WILDCARD = "*"


class FlowDefError(Exception):
    """流れの定義そのものの誤り(読み込みの時点で止める)。"""


@dataclass(frozen=True)
class State:
    id: str
    担当: str
    次に行うこと: str
    終わり: bool = False
    自動: bool = False
    期限の種類: str = ""
    根拠: str = ""


@dataclass(frozen=True)
class Transition:
    id: str
    from_state: str
    きっかけ: str
    to_state: str
    条件: dict = field(default_factory=dict)
    事実を更新: dict = field(default_factory=dict)
    事案に記す: dict = field(default_factory=dict)
    取り消すもの: tuple[str, ...] = ()
    記録: dict = field(default_factory=dict)
    根拠: str = ""


@dataclass
class FlowDef:
    flow_id: str
    名前: str
    初めの状態: str
    states: dict[str, State]
    transitions: list[Transition]
    決定表: dict
    確報の日数: list[dict]
    期限の読み: dict
    速やかの文: dict
    本人への通知: list[dict]
    raw: dict

    # ------------------------------------------------------------------ 読み込み
    @classmethod
    def load(cls, path: str | Path) -> "FlowDef":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        states = {}
        for item in raw["状態"]:
            state = State(
                id=item["id"],
                担当=item["担当"],
                次に行うこと=item["次に行うこと"],
                終わり=bool(item.get("終わり")),
                自動=bool(item.get("自動")),
                期限の種類=item.get("期限の種類", ""),
                根拠=item.get("根拠", ""),
            )
            if state.id in states:
                raise FlowDefError(f"状態 {state.id} が2回あります")
            states[state.id] = state
        transitions = [
            Transition(
                id=item["id"],
                from_state=item["from"],
                きっかけ=item["きっかけ"],
                to_state=item["to"],
                条件=dict(item.get("条件", {})),
                事実を更新=dict(item.get("事実を更新", {})),
                事案に記す=dict(item.get("事案に記す", {})),
                取り消すもの=tuple(item.get("取り消すもの", ())),
                記録=dict(item.get("記録", {})),
                根拠=item.get("根拠", ""),
            )
            for item in raw["遷移"]
        ]
        flow = cls(
            flow_id=raw["flow_id"],
            名前=raw["名前"],
            初めの状態=raw["初めの状態"],
            states=states,
            transitions=transitions,
            決定表=raw["決定表"],
            確報の日数=list(raw["確報の日数"]["行"]),
            期限の読み=raw["期限の読み"],
            速やかの文=raw["速やかの文"],
            本人への通知=list(raw["本人への通知"]["行"]),
            raw=raw,
        )
        flow.check()
        return flow

    def check(self) -> None:
        """定義そのものを確かめる(行き先の無い状態・重複・届かない状態)。"""
        if self.初めの状態 not in self.states:
            raise FlowDefError(f"初めの状態 {self.初めの状態} が状態の一覧にありません")
        seen: set[str] = set()
        for t in self.transitions:
            if t.id in seen:
                raise FlowDefError(f"遷移 {t.id} が2回あります")
            seen.add(t.id)
            for side, name in (("from", t.from_state), ("to", t.to_state)):
                if name not in self.states:
                    raise FlowDefError(
                        f"遷移 {t.id} の {side} {name} が状態の一覧にありません"
                    )
        for state in self.states.values():
            if state.終わり:
                continue
            if not self.transitions_from(state.id):
                raise FlowDefError(f"状態 {state.id} から出る遷移がありません")
        reachable = {self.初めの状態}
        changed = True
        while changed:
            changed = False
            for t in self.transitions:
                if t.from_state in reachable and t.to_state not in reachable:
                    reachable.add(t.to_state)
                    changed = True
        unreachable = sorted(set(self.states) - reachable)
        if unreachable:
            raise FlowDefError(f"どこからも届かない状態があります: {unreachable}")
        if not any(row.get("reason_code") == WILDCARD for row in self.確報の日数):
            raise FlowDefError("確報の日数に既定の行(reason_code が '*')がありません")

    # -------------------------------------------------------------------- 引き方
    def state(self, name: str) -> State:
        return self.states[name]

    def transitions_from(self, name: str) -> list[Transition]:
        return [t for t in self.transitions if t.from_state == name]

    def days_for(self, reason_code: str | None) -> dict:
        """要否の表の reason_code から確報の日数を引く(IR の出力の列は足さない)。"""
        for row in self.確報の日数:
            if row["reason_code"] in (reason_code, WILDCARD):
                return row
        raise FlowDefError(f"確報の日数が引けません: {reason_code!r}")

    def closed_days(self, holidays=()) -> ClosedDays:
        """閉庁日の決まり。祝日は呼ぶ側から渡す(部品に持たない)。"""
        return ClosedDays.of(
            holidays=holidays, year_end=self.期限の読み["閉庁日"]["年末年始"]
        )
