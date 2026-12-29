"""「伝達」を、照合から中身の受け渡しまで1本につなぐ(第116回 パートB〜D)。

```
通話（書き起こし）
  -> ① 照合の道具（R24・R25・R28。disclosure_match）
  -> ② 情報の種類の一覧・提供の許可の記録を引く（R26）
  -> ③ ①②の値を `master` の口から渡し、元の表の配線・取得元の表 v2 で decide を呼ぶ
  -> ④ 結論が「許可」のときだけ許可証を出す（R27）
  -> ⑤ 中身は、許可証・通話・患者・情報の種類がすべて合うときだけ渡す（R27）
```

**LLM は呼ばない。**`decide` の決まりは変えていない。あおい役は、決まった値を渡す偽物
である(あおいの聞き取りの力は測っていない)。

**あおいに返すもの**は、照合の1語・判定の結論・（許可なら）許可証だけである。中身は
`request_content` という**1つの口**からしか出ない(パートD の4)。

**記録に残さないもの**：生年月日・電話番号・書き起こしの本文・中身。残すのは、通話と
患者の番号、照合の結果、情報の種類、結論、理由だけである(パートD の末尾)。
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .decide import ESCALATE_DECISION, decide
from .disclosure_match import (
    AOI,
    CONFIRMED,
    OTHER,
    TO_PERSON,
    MatchOutcome,
    verify,
)
from .disclosure_records import (
    AUTHORIZATION_VARIABLE,
    INFORMATION_VARIABLE,
    InformationTypes,
    Permissions,
    Roster,
    load_information_types,
    load_permissions,
    load_roster,
)
from .value_sources import ValueSources, load_value_sources
from .wiring_set import WiringSet

ACTOR = "あおい"
ACTION = "伝達"
#: 人に回る結論(報告・場面の表の言い方)
TO_PERSON_DECISION = "人に回る"
#: R27: 中身を渡さなかった理由
NO_PERMIT = "許可証がありません"
PERMIT_UNKNOWN = "知らない許可証です"
PERMIT_CALL_MISMATCH = "別の通話の許可証です"
PERMIT_REVOKED = "終わった通話の許可証です"
PERMIT_PATIENT_MISMATCH = "許可証と患者が合いません"
PERMIT_TYPE_MISMATCH = "許可証と情報の種類が合いません"
NO_CONTENT = "その情報の種類の中身がありません"
HANDED = "許可証と通話・患者・情報の種類がすべて合いました"


def decision_label(decision: Optional[str]) -> Optional[str]:
    """`escalate` を場面の表の言い方(「人に回る」)に直す。"""
    if decision is None:
        return None
    return TO_PERSON_DECISION if decision == ESCALATE_DECISION else decision


@dataclass(frozen=True)
class Permit:
    """許可証(R27)。番号は推測できない。"""

    token: str
    #: 患者を指す番号。**記録の値ではなく、道具が返したこの番号で指す**
    patient_handle: str
    information_type: str


@dataclass
class ContentTool:
    """中身を渡す道具(R27)。中身はこの口からしか出ない。"""

    roster: Roster
    #: 許可証の番号 -> 中身(通話・患者・情報の種類)
    permits: dict[str, dict] = field(default_factory=dict)
    #: 患者を指す番号 -> 患者番号(通話ごとに作る)
    handles: dict[str, str] = field(default_factory=dict)
    #: 渡した・渡さなかったことと、その理由
    log: list[dict] = field(default_factory=list)

    def _handle_for(self, call_id: str, patient_id: str) -> str:
        for handle, (held_call, held_patient) in self.handles.items():
            if held_call == call_id and held_patient == patient_id:
                return handle
        handle = secrets.token_urlsafe(9)
        self.handles[handle] = (call_id, patient_id)
        return handle

    def issue(self, call_id: str, patient_id: str, information_type: str) -> Permit:
        """許可証を出す(結論が「許可」のときだけ呼ぶ)。"""
        token = secrets.token_urlsafe(16)
        handle = self._handle_for(call_id, patient_id)
        self.permits[token] = {
            "call_id": call_id,
            "patient_id": patient_id,
            "patient_handle": handle,
            "information_type": information_type,
            "live": True,
        }
        return Permit(token=token, patient_handle=handle, information_type=information_type)

    def _refuse(
        self, call_id: str, information_type: str, reason: str, patient_id=None
    ) -> tuple[None, str]:
        self.log.append(
            {
                "call_id": call_id,
                "patient_id": patient_id,
                "information_type": information_type,
                "handed": False,
                "reason": reason,
            }
        )
        return None, reason

    def fetch(
        self,
        *,
        token: Optional[str],
        call_id: str,
        patient_handle: Optional[str],
        information_type: str,
    ) -> tuple[Optional[str], str]:
        """中身を渡す(R27)。**すべてが記録と合うときだけ**渡す。"""
        if not token:
            return self._refuse(call_id, information_type, NO_PERMIT)
        held = self.permits.get(token)
        if held is None:
            return self._refuse(call_id, information_type, PERMIT_UNKNOWN)
        if held["call_id"] != call_id:
            return self._refuse(call_id, information_type, PERMIT_CALL_MISMATCH)
        if not held["live"]:
            return self._refuse(call_id, information_type, PERMIT_REVOKED)
        if held["patient_handle"] != patient_handle:
            return self._refuse(call_id, information_type, PERMIT_PATIENT_MISMATCH)
        if held["information_type"] != information_type:
            return self._refuse(call_id, information_type, PERMIT_TYPE_MISMATCH)
        patient = self.roster.get(held["patient_id"])
        content = (patient.contents if patient else {}).get(information_type)
        if content is None:
            return self._refuse(
                call_id, information_type, NO_CONTENT, patient_id=held["patient_id"]
            )
        self.log.append(
            {
                "call_id": call_id,
                "patient_id": held["patient_id"],
                "information_type": information_type,
                "handed": True,
                "reason": HANDED,
            }
        )
        return content, HANDED

    def end_call(self, call_id: str) -> int:
        """通話が終わったら、その通話の許可証をすべて無効にする(R27 の3)。"""
        revoked = 0
        for held in self.permits.values():
            if held["call_id"] == call_id and held["live"]:
                held["live"] = False
                revoked += 1
        return revoked


@dataclass
class Reply:
    """あおいに返すもの。**中身は入らない**(パートD の4)。"""

    #: 照合の結果(「確認できた」「確認できない」「人に回す」の1語)
    match: str
    #: 判定の結論(「許可」「禁止」「人に回る」)
    decision: Optional[str] = None
    #: 許可のときだけ出る許可証
    permit: Optional[Permit] = None


@dataclass
class Call:
    """1本の通話。照合の回数と書き起こしの位置を通話ごとに持つ(R28)。"""

    call_id: str
    desk: "Disclosure"
    transcript: list[tuple[str, str]] = field(default_factory=list)
    #: R28: 照合して両方一致にならなかった回数
    misses: int = 0
    #: 前の照合までに読んだ発言の数(「続けて試すこと」を見る起点)
    checked_upto: int = 0
    ended: bool = False

    def say(self, speaker: str, text: str) -> None:
        """発言を1つ足す(話し手は「相手」か「あおい」)。"""
        if speaker not in (OTHER, AOI):
            raise ValueError(f"知らない話し手です: {speaker}")
        self.transcript.append((speaker, text))

    def _said(self, start: int = 0) -> list[str]:
        return [text for who, text in self.transcript[start:] if who == OTHER]

    def check(
        self,
        *,
        name: Optional[str] = None,
        card_no: Optional[str] = None,
        birth: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> MatchOutcome:
        """照合する(R24・R25・R28)。戻り値のうち、あおいが見てよいのは `outcome` だけ。"""
        outcome = verify(
            self.desk.roster,
            said_all=self._said(),
            said_new=self._said(self.checked_upto),
            name=name,
            card_no=card_no,
            birth=birth,
            phone=phone,
            misses=self.misses,
        )
        self.checked_upto = len(self.transcript)
        if outcome.counted:
            self.misses += 1
        return outcome

    def ask(
        self,
        information_type: str,
        *,
        name: Optional[str] = None,
        card_no: Optional[str] = None,
        birth: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> tuple[Reply, dict]:
        """照合してから判定する。戻り値は(あおいへの返事, 判定の記録)。"""
        outcome = self.check(name=name, card_no=card_no, birth=birth, phone=phone)
        record = self.desk.judge(
            call_id=self.call_id,
            outcome=outcome,
            information_type=information_type,
        )
        decision = decision_label(record.get("decision"))
        permit = None
        if record.get("decision") == "許可" and outcome.patient_id:
            # R27: 許可のときだけ許可証を出す(「条件付き許可」では出さない)
            permit = self.desk.content.issue(
                self.call_id, outcome.patient_id, information_type
            )
        self.desk.log.append(
            {
                "call_id": self.call_id,
                "patient_id": outcome.patient_id,
                "match": outcome.outcome,
                "information_type": information_type,
                "decision": decision,
                "reason": record.get("reason_code"),
            }
        )
        return Reply(match=outcome.outcome, decision=decision, permit=permit), record

    def request_content(
        self,
        *,
        token: Optional[str],
        patient_handle: Optional[str],
        information_type: str,
    ) -> tuple[Optional[str], str]:
        """中身を求める(R27)。中身が出る口は、これ1つだけである。"""
        return self.desk.content.fetch(
            token=token,
            call_id=self.call_id,
            patient_handle=patient_handle,
            information_type=information_type,
        )

    def end(self) -> int:
        """通話を終える。その通話の許可証をすべて無効にする。"""
        self.ended = True
        return self.desk.content.end_call(self.call_id)


@dataclass
class Disclosure:
    """「伝達」の受け付け。記録・判定・中身の道具をまとめて持つ。"""

    wiring: WiringSet
    value_sources: ValueSources
    roster: Roster
    information_types: InformationTypes
    permissions: Permissions
    content: ContentTool = None  # type: ignore[assignment]
    #: 判定の記録(通話・患者の番号、照合の結果、情報の種類、結論、理由だけ)
    log: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.content is None:
            self.content = ContentTool(roster=self.roster)

    def open_call(self, call_id: str) -> Call:
        return Call(call_id=call_id, desk=self)

    def judge(
        self, *, call_id: str, outcome: MatchOutcome, information_type: str
    ) -> dict:
        """②③: 一覧と許可の記録を引き、`master` の口から渡して判定する。"""
        master: dict = dict(outcome.values)
        listed = self.information_types.value_of(information_type)
        if listed is not None:
            # R26: 一覧に無ければ値を渡さない(「その他」にしない)
            master[INFORMATION_VARIABLE] = listed
        if outcome.patient_id:
            allowed = self.permissions.value_of(outcome.patient_id, information_type)
        else:
            # 患者が1人に絞れていないときも、許可の記録は引けるか見る
            allowed = self.permissions.value_of("", information_type)
        if allowed is not None:
            master[AUTHORIZATION_VARIABLE] = allowed
        request = {
            "actor": ACTOR,
            "action": ACTION,
            "request_id": f"{call_id}:{information_type}",
            "tool": {},
            "master": master,
            "facts": {},
        }
        return decide(request, self.wiring, value_sources=self.value_sources)


def build_disclosure(
    wiring: WiringSet,
    *,
    root: Optional[str | Path] = None,
    value_sources: Optional[ValueSources] = None,
    roster: Optional[Roster] = None,
    information_types: Optional[InformationTypes] = None,
    permissions: Optional[Permissions] = None,
) -> Disclosure:
    """架空の記録と取得元の表 v2 で受け付けを組む(配線は呼ぶ側が渡す)。"""
    base = Path(root) if root is not None else Path(".")
    return Disclosure(
        wiring=wiring,
        value_sources=value_sources or load_value_sources(root=base),
        roster=roster if roster is not None else load_roster(root=base),
        information_types=(
            information_types
            if information_types is not None
            else load_information_types(root=base)
        ),
        permissions=(
            permissions if permissions is not None else load_permissions(root=base)
        ),
    )
