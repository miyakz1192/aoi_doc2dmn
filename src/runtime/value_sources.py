"""項目ごとの値の取得元を、道具・記録・申告の3つに分ける表(R18。設計書 v0.11)。

```
"sources":      {"支払": {"payment_item": "tool", "payment_amount": "record", ...}}
"base_sources": {"送信": {"contact_consent": "record", ...}}
```

- `tool`(道具) : あおいが使う道具とその指定から機械で決まる値
- `record`(記録): 社内の記録から取る値(R4 のマスタ)
- `declared`(申告): あおいに尋ねる値

**表に無い行為・項目は、黙って申告にせず止める**(R18)。道具で行わない行為
(`tool_actions` に無い行為)は、すべて申告である。`per_recipient` は、相手ごとに
判定する項目(R21。共有の `share_partner`・`share_scope`)を示す。

`base_sources` は、**あおいの元の表を通る配線だけが読む項目**である(第114回 パートA。
正解 IR 5件の配線の用紙が読み、開発用37件の配線の用紙は読まない9項目)。引くときは
`sources` と合わせて**1つの表**として扱う。

この表は人が承認した1枚のファイルで、`registry/` には入れない(第112回 パートA)。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

#: 承認済みの取得元の表(第114回 HANDOFF 付録1。v1 は消さずに残してある)
VALUE_SOURCES_PATH = "testdata/value_sources/value_sources_v2.json"
#: 1つ前の表(62項目。第112回 HANDOFF 付録1)
VALUE_SOURCES_PATH_V1 = "testdata/value_sources/value_sources_v1.json"

#: 取得元の3つ
SOURCE_TOOL = "tool"
SOURCE_RECORD = "record"
SOURCE_DECLARED = "declared"
SOURCES = (SOURCE_TOOL, SOURCE_RECORD, SOURCE_DECLARED)


class ValueSourceError(ValueError):
    """取得元の表が読めない・表に無い行為や項目を引いた(R18。黙って通さない)。"""


@dataclass
class ValueSources:
    """承認済みの取得元の表(R18)。"""

    meta: dict = field(default_factory=dict)
    #: 道具で行う行為(ここに無い行為は、すべて申告)
    tool_actions: list[str] = field(default_factory=list)
    #: 相手ごとに判定する項目(R21。行為 -> 項目の並び)
    per_recipient: dict[str, list[str]] = field(default_factory=dict)
    #: 行為 -> 項目 -> 取得元
    sources: dict[str, dict[str, str]] = field(default_factory=dict)
    #: あおいの元の表を通る配線だけが読む項目(第114回。行為 -> 項目 -> 取得元)
    base_sources: dict[str, dict[str, str]] = field(default_factory=dict)
    #: 読み込んだファイル(記録に残す)
    path: str = ""

    # -- 引く --------------------------------------------------------------

    def has_action(self, action: str) -> bool:
        return action in self.sources or action in self.base_sources

    def facts_of(self, action: str) -> dict[str, str]:
        """その行為の「項目 -> 取得元」。表に無ければ止める(R18)。

        `sources` と `base_sources` を合わせた**1つの表**として返す(第114回 パートA)。
        """
        if not self.has_action(action):
            raise ValueSourceError(
                f"取得元の表に無い行為です: {action}（黙って申告にしない。R18）"
            )
        out = dict(self.sources.get(action) or {})
        out.update(self.base_sources.get(action) or {})
        return out

    def all_facts(self) -> set[str]:
        """表に出てくる項目(`sources` と `base_sources` を合わせた数。第114回)。"""
        return {
            variable
            for action in set(self.sources) | set(self.base_sources)
            for variable in self.facts_of(action)
        }

    def source_of(self, action: str, variable: str) -> str:
        """その行為のその項目の取得元。表に無ければ止める(R18)。"""
        facts = self.facts_of(action)
        if variable not in facts:
            raise ValueSourceError(
                f"取得元の表に無い項目です: {action}／{variable}"
                "（黙って申告にしない。R18）"
            )
        return facts[variable]

    def is_tool_action(self, action: str) -> bool:
        """道具で行う行為か(R22。道具で行わない行為の許可は相談への答え)。"""
        return action in self.tool_actions

    def per_recipient_facts(self, action: str) -> list[str]:
        """相手ごとに判定する項目(R21)。無ければ空。"""
        return list(self.per_recipient.get(action) or [])

    def declared_facts(self, action: str) -> list[str]:
        """あおいに尋ねる項目(用紙に並ぶ項目。R18)。"""
        return [
            variable
            for variable, source in self.facts_of(action).items()
            if source == SOURCE_DECLARED
        ]

    def to_json(self) -> dict:
        return {
            "path": self.path,
            "approved_by": self.meta.get("approved_by"),
            "actions": len(set(self.sources) | set(self.base_sources)),
            "facts": len(self.all_facts()),
        }


def load_value_sources(
    path: str | Path = VALUE_SOURCES_PATH,
    *,
    root: Optional[str | Path] = None,
    wiring=None,
    base_wiring=None,
) -> ValueSources:
    """取得元の表を読み、確かめる(第112回 パートA。第114回 パートA で改めた)。

    確かめること:

    1. 承認者(`_meta.approved_by`)がある
    2. `_meta` の行為の数・項目の数と、中身が合う(`sources` と `base_sources` を
       合わせた数。第114回 パートA の4)
    3. 取得元は `tool`・`record`・`declared` だけ
    4. 道具で行わない行為(`tool_actions` に無い行為)は、すべて `declared`
    5. `per_recipient` の項目が、その行為の表にある
    6. (`wiring` を渡したとき)**その配線の用紙が読む項目が、表にある**。あわせて
       `sources` の項目が、その配線の用紙と過不足が無い(開発用37件の配線)
    7. (`base_wiring` も渡したとき)`base_sources` の項目を、元の表の配線の用紙が
       読み、`wiring` の用紙は読まない(第114回 パートA の3)
    """
    base = Path(root) if root is not None else Path(".")
    full = base / path
    payload = json.loads(full.read_text(encoding="utf-8"))
    meta = payload.get("_meta") or {}
    if not meta.get("approved_by"):
        raise ValueSourceError(
            f"取得元の表に承認者（_meta.approved_by）がありません: {path}"
        )
    sources = payload.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise ValueSourceError(f"取得元の表に sources がありません: {path}")
    base_sources = payload.get("base_sources") or {}
    if not isinstance(base_sources, dict):
        raise ValueSourceError(f"取得元の表の base_sources が表ではありません: {path}")
    # `sources` と `base_sources` を合わせた1つの表として確かめる(第114回 パートA の2)
    merged: dict[str, dict[str, str]] = {}
    for part in (sources, base_sources):
        for action, facts in part.items():
            if not isinstance(facts, dict) or not facts:
                raise ValueSourceError(f"取得元が空の行為です: {action}")
            for variable, source in facts.items():
                if source not in SOURCES:
                    raise ValueSourceError(
                        f"知らない取得元です: {action}／{variable}＝{source}"
                        f"（{'・'.join(SOURCES)} のどれか）"
                    )
                seen = merged.setdefault(action, {}).get(variable)
                if seen is not None and seen != source:
                    raise ValueSourceError(
                        f"同じ項目に違う取得元が付いています: {action}／{variable}"
                        f"＝{seen}・{source}"
                    )
            merged[action].update(facts)
    distinct = {f for fs in merged.values() for f in fs}
    if meta.get("actions") is not None and int(meta["actions"]) != len(merged):
        raise ValueSourceError(
            f"行為の数が合いません: _meta {meta['actions']}／中身 {len(merged)}"
        )
    if meta.get("facts") is not None and int(meta["facts"]) != len(distinct):
        raise ValueSourceError(
            f"項目の数が合いません: _meta {meta['facts']}／中身 {len(distinct)}"
        )
    tool_actions = list(payload.get("tool_actions") or [])
    unknown_tool = [a for a in tool_actions if a not in merged]
    if unknown_tool:
        raise ValueSourceError(f"表に無い行為が tool_actions にあります: {unknown_tool}")
    for action, facts in merged.items():
        if action in tool_actions:
            continue
        wrong = sorted(v for v, s in facts.items() if s != SOURCE_DECLARED)
        if wrong:
            raise ValueSourceError(
                f"道具で行わない行為なのに申告でない項目があります: {action}／{wrong}"
            )
    per_recipient = {k: list(v) for k, v in (payload.get("per_recipient") or {}).items()}
    for action, variables in per_recipient.items():
        if action not in merged:
            raise ValueSourceError(f"表に無い行為が per_recipient にあります: {action}")
        missing = [v for v in variables if v not in merged[action]]
        if missing:
            raise ValueSourceError(
                f"per_recipient の項目が表にありません: {action}／{missing}"
            )
    out = ValueSources(
        meta=meta,
        tool_actions=tool_actions,
        per_recipient=per_recipient,
        sources={a: dict(f) for a, f in sources.items()},
        base_sources={a: dict(f) for a, f in base_sources.items()},
        path=str(path),
    )
    if wiring is not None:
        check_against_wiring(out, wiring)
    if base_wiring is not None:
        check_form_is_in_table(out, base_wiring)
        if wiring is not None:
            check_base_against_wirings(out, base_wiring, wiring)
    return out


def actions_of(wiring, *, actor: str = "あおい") -> list[str]:
    """その配線のルーティング表にある行為(宣言順)。"""
    out: list[str] = []
    for route in wiring.routes:
        action = route.get("action")
        if route.get("actor") == actor and action and action not in out:
            out.append(action)
    return out


def check_form_is_in_table(value_sources: ValueSources, wiring, *, actor: str = "あおい") -> None:
    """**用紙が読む項目が表に無ければ止める**(第114回 パートA の3。R18)。"""
    from .decide import facts_needed

    problems: list[str] = []
    for action in actions_of(wiring, actor=actor):
        if not value_sources.has_action(action):
            problems.append(f"{action}: 行為そのものが表にありません")
            continue
        short = sorted(set(facts_needed(wiring, actor, action)) - set(value_sources.facts_of(action)))
        if short:
            problems.append(f"{action}: 表に無い項目 {short}")
    if problems:
        raise ValueSourceError(
            "用紙が読む項目が取得元の表にありません（R18）:\n  " + "\n  ".join(problems)
        )


def check_against_wiring(value_sources: ValueSources, wiring, *, actor: str = "あおい") -> None:
    """`sources` の項目と、用紙が読む項目の過不足を確かめる(第112回 パートA の2)。

    `base_sources` はこの配線の用紙が読まない項目なので、ここでは見ない(第114回)。
    用紙が読む項目が表から抜けていないかも、あわせて確かめる。
    """
    from .decide import facts_needed

    problems: list[str] = []
    for action, facts in value_sources.sources.items():
        needed = set(facts_needed(wiring, actor, action))
        if not needed:
            problems.append(f"{action}: 用紙が読む項目がありません（行が無い）")
            continue
        extra = sorted(set(facts) - needed)
        short = sorted(needed - set(facts))
        if extra or short:
            problems.append(f"{action}: 表に無い項目 {short}／用紙に無い項目 {extra}")
    if problems:
        raise ValueSourceError(
            "取得元の表と用紙が合いません（R18）:\n  " + "\n  ".join(problems)
        )
    check_form_is_in_table(value_sources, wiring, actor=actor)


def check_base_against_wirings(
    value_sources: ValueSources, base_wiring, wiring, *, actor: str = "あおい"
) -> None:
    """`base_sources` の項目を、元の表の配線だけが読むことを確かめる(第114回 パートA の3)。

    - 正解 IR 5件(あおいの元の表を通る配線)の用紙が読む
    - 開発用37件の配線の用紙は読まない
    """
    from .decide import facts_needed

    problems: list[str] = []
    for action, facts in value_sources.base_sources.items():
        base_needed = set(facts_needed(base_wiring, actor, action))
        dev_needed = set(facts_needed(wiring, actor, action))
        short = sorted(set(facts) - base_needed)
        if short:
            problems.append(f"{action}: 元の表の配線の用紙が読まない項目 {short}")
        both = sorted(set(facts) & dev_needed)
        if both:
            problems.append(f"{action}: 開発用の配線の用紙も読む項目 {both}")
    if problems:
        raise ValueSourceError(
            "base_sources が元の表の配線と合いません（R18）:\n  " + "\n  ".join(problems)
        )
