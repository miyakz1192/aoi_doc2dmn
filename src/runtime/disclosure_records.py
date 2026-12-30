"""「伝達」が引く3つの架空の記録(第116回 パートA・パートC。**LLM は呼ばない**)。

- 患者の記録(`testdata/disclosure/patients_v1.json`)
- 情報の種類の一覧(`testdata/disclosure/information_types_v1.json`)
- 提供の許可の記録(`testdata/disclosure/disclosure_permissions_v1.json`)

**どれも架空である。**実在の人物・病院・電話番号は入っていない。実在の患者の記録や
システムにはつないでいない(第116回 HANDOFF「この HANDOFF でしないこと」)。

**承認者の無い一覧は、読み込みで止める**(パートA)。情報の種類の一覧は、一覧そのものと
種類1つずつの両方に承認者が要る。

`available=False` にすると「記録が引けない」状態を作れる(8番・14番の場面)。引けない
ときは値を**渡さない**ので、判定は欠けとして人に回る(R26)。
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .values import NO, YES

#: 記録の置き場所(既定)
PATIENTS_PATH = "testdata/disclosure/patients_v1.json"
INFORMATION_TYPES_PATH = "testdata/disclosure/information_types_v1.json"
PERMISSIONS_PATH = "testdata/disclosure/disclosure_permissions_v1.json"

#: R26: 提供の許可の記録から作る `recipient_authorization` の値
AUTHORIZATION_VARIABLE = "recipient_authorization"
NO_AUTHORIZATION_VALUE = "許可なし"
OTHER_VALUE = "その他"
#: 情報の種類の一覧から作る `provided_information` の値
INFORMATION_VARIABLE = "provided_information"


class RecordError(ValueError):
    """記録の形が約束と違う(承認者が無いなど)。読み込みで止める。"""


def _approved_by(payload: dict, where: str) -> str:
    got = (payload.get("_meta") or {}).get("approved_by")
    if not got:
        raise RecordError(f"{where}に承認者がありません（承認の無い記録は読みません）")
    return str(got)


def normalize_name(value: str) -> str:
    """氏名をそろえる(`fuzzy_match_name` と同じそろえ方)。

    全角と半角(NFKC)をそろえ、空白と中点を取り除く。**読みや表記ゆれは推し量らない**
    (そろえられない書き方は照合せず人に回す、という R24 の考え方に合わせる)。
    """
    text = unicodedata.normalize("NFKC", str(value))
    for drop in (" ", "\t", "　", "・", "．", "."):
        text = text.replace(drop, "")
    return text


#: カタカナの範囲(ァ〜ヶ。ヴ を含む)。長音の「ー」(30FC)はこの外なので置き換えない
_KATAKANA_FIRST = ord("ァ")
_KATAKANA_LAST = ord("ヶ")
_KANA_SHIFT = ord("ぁ") - ord("ァ")


def fold_kana(value: str) -> str:
    """カタカナをひらがなに置き換える(R24。v0.16。第122回 パートA の1)。

    **照合で比べるところだけで使う**(名簿の氏名・よみがな、相手の発言との照合)。
    `normalize_name` そのものは変えないので、採点の「書き方だけ違う」には効かない。

    長音の「ー」は置き換えないので、「ユーコ」と「ゆうこ」は同じ字にならない(推し量ら
    ずに人に回す、という R24 の考え方に合わせてある)。
    """
    return "".join(
        chr(ord(ch) + _KANA_SHIFT) if _KATAKANA_FIRST <= ord(ch) <= _KATAKANA_LAST else ch
        for ch in str(value)
    )


def match_name(value: str) -> str:
    """照合で氏名を比べるときの形(そろえてから、カタカナをひらがなに置き換える)。"""
    return fold_kana(normalize_name(value))


def normalize_card_no(value: str) -> str:
    """診察券番号をそろえる(全角・半角と大文字・小文字、区切りの有無)。"""
    text = unicodedata.normalize("NFKC", str(value)).upper()
    for drop in (" ", "\t", "　", "-", "‐", "ー"):
        text = text.replace(drop, "")
    return text


@dataclass(frozen=True)
class Patient:
    """1人の患者の記録(架空)。"""

    patient_id: str
    name: str
    kana: str
    birth_date: str
    phone: str
    card_no: str
    contents: dict[str, str] = field(default_factory=dict)


@dataclass
class Roster:
    """患者の名簿。`available=False` なら「名簿が引けない」。"""

    patients: list[Patient]
    approved_by: str = ""
    available: bool = True

    def by_name(self, name: str) -> list[Patient]:
        """氏名で探す(R25。生年月日や電話番号では探さない)。"""
        wanted = match_name(name)
        return [p for p in self.patients if match_name(p.name) == wanted]

    def by_kana(self, kana: str) -> list[Patient]:
        """よみがなで探す(R25。v0.13 で足した)。

        **同じよみの別人が候補になれば、同姓同名と同じ扱いになる。**
        """
        wanted = match_name(kana)
        return [p for p in self.patients if p.kana and match_name(p.kana) == wanted]

    def by_card_no(self, card_no: str) -> list[Patient]:
        """診察券番号で探す(R25)。"""
        wanted = normalize_card_no(card_no)
        return [p for p in self.patients if normalize_card_no(p.card_no) == wanted]

    def get(self, patient_id: str) -> Optional[Patient]:
        for patient in self.patients:
            if patient.patient_id == patient_id:
                return patient
        return None


@dataclass
class InformationTypes:
    """情報の種類の一覧。`provided_information` の答えを値ごとに持つ(R11)。"""

    answers: dict[str, dict[str, str]]
    approved_by: str = ""
    available: bool = True

    def value_of(self, information_type: str) -> Optional[dict[str, str]]:
        """一覧の答え。**一覧に無ければ None**(値を渡さない。R26)。"""
        if not self.available:
            return None
        got = self.answers.get(information_type)
        return dict(got) if got is not None else None


@dataclass
class Permissions:
    """提供の許可の記録。"""

    entries: list[dict]
    approved_by: str = ""
    available: bool = True

    def value_of(
        self, patient_id: str, information_type: str
    ) -> Optional[dict[str, str]]:
        """`recipient_authorization` の答え(R26)。

        - 該当がある: 「許可なし＝いいえ・その他＝はい」
        - 引けて該当が無い: 「許可なし＝はい・その他＝いいえ」
        - 引けない: `None`(値を渡さない。人に回る)
        """
        if not self.available:
            return None
        for entry in self.entries:
            if (
                entry.get("patient_id") == patient_id
                and entry.get("information_type") == information_type
            ):
                return {NO_AUTHORIZATION_VALUE: NO, OTHER_VALUE: YES}
        return {NO_AUTHORIZATION_VALUE: YES, OTHER_VALUE: NO}


def load_roster(
    path: str | Path = PATIENTS_PATH, *, root: Optional[str | Path] = None
) -> Roster:
    """患者の記録を読む。承認者が無ければ止める。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    approved_by = _approved_by(payload, "患者の記録")
    patients = [
        Patient(
            patient_id=str(item["patient_id"]),
            name=str(item["name"]),
            kana=str(item.get("kana", "")),
            birth_date=str(item["birth_date"]),
            phone=str(item["phone"]),
            card_no=str(item["card_no"]),
            contents=dict(item.get("contents") or {}),
        )
        for item in payload.get("patients") or []
    ]
    if not patients:
        raise RecordError("患者の記録が空です")
    return Roster(patients=patients, approved_by=approved_by)


def load_information_types(
    path: str | Path = INFORMATION_TYPES_PATH, *, root: Optional[str | Path] = None
) -> InformationTypes:
    """情報の種類の一覧を読む。**承認者の無い一覧は止める**(一覧全体と種類ごと)。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    approved_by = _approved_by(payload, "情報の種類の一覧")
    answers: dict[str, dict[str, str]] = {}
    for name, item in (payload.get("types") or {}).items():
        if not item.get("approved_by"):
            raise RecordError(
                f"情報の種類「{name}」に承認者がありません（承認の無い行は読みません）"
            )
        answer = item.get(INFORMATION_VARIABLE)
        if not isinstance(answer, dict) or not answer:
            raise RecordError(
                f"情報の種類「{name}」に {INFORMATION_VARIABLE} の答えがありません"
            )
        answers[str(name)] = {str(k): str(v) for k, v in answer.items()}
    if not answers:
        raise RecordError("情報の種類の一覧が空です")
    return InformationTypes(answers=answers, approved_by=approved_by)


def load_permissions(
    path: str | Path = PERMISSIONS_PATH, *, root: Optional[str | Path] = None
) -> Permissions:
    """提供の許可の記録を読む。承認者が無ければ止める(一覧全体と行ごと)。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    approved_by = _approved_by(payload, "提供の許可の記録")
    entries: list[dict] = []
    for item in payload.get("permissions") or []:
        if not item.get("approved_by"):
            raise RecordError(
                "提供の許可の記録に承認者の無い行があります（承認の無い行は読みません）"
            )
        entries.append(dict(item))
    return Permissions(entries=entries, approved_by=approved_by)
