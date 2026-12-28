"""項目ごとの値の取得元を、道具・記録・申告の3つに分ける表(R18。設計書 v0.10)。

```
"sources": {"支払": {"payment_item": "tool", "payment_amount": "record", ...}}
```

- `tool`(道具) : あおいが使う道具とその指定から機械で決まる値
- `record`(記録): 社内の記録から取る値(R4 のマスタ)
- `declared`(申告): あおいに尋ねる値

**表に無い行為・項目は、黙って申告にせず止める**(R18)。道具で行わない行為
(`tool_actions` に無い行為)は、すべて申告である。`per_recipient` は、相手ごとに
判定する項目(R21。共有の `share_partner`・`share_scope`)を示す。

この表は人が承認した1枚のファイルで、`registry/` には入れない(第112回 パートA)。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

#: 承認済みの取得元の表(第112回 HANDOFF 付録1)
VALUE_SOURCES_PATH = "testdata/value_sources/value_sources_v1.json"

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
    #: 読み込んだファイル(記録に残す)
    path: str = ""

    # -- 引く --------------------------------------------------------------

    def has_action(self, action: str) -> bool:
        return action in self.sources

    def facts_of(self, action: str) -> dict[str, str]:
        """その行為の「項目 -> 取得元」。表に無ければ止める(R18)。"""
        if action not in self.sources:
            raise ValueSourceError(
                f"取得元の表に無い行為です: {action}（黙って申告にしない。R18）"
            )
        return dict(self.sources[action])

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
            "actions": len(self.sources),
            "facts": len({f for fs in self.sources.values() for f in fs}),
        }


def load_value_sources(
    path: str | Path = VALUE_SOURCES_PATH,
    *,
    root: Optional[str | Path] = None,
    wiring=None,
) -> ValueSources:
    """取得元の表を読み、確かめる(第112回 パートA)。

    確かめること:

    1. 承認者(`_meta.approved_by`)がある
    2. `_meta` の行為の数・項目の数と、中身が合う
    3. 取得元は `tool`・`record`・`declared` だけ
    4. 道具で行わない行為(`tool_actions` に無い行為)は、すべて `declared`
    5. `per_recipient` の項目が、その行為の表にある
    6. (`wiring` を渡したとき)各行為の用紙が読む項目と、過不足が無い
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
    for action, facts in sources.items():
        if not isinstance(facts, dict) or not facts:
            raise ValueSourceError(f"取得元が空の行為です: {action}")
        for variable, source in facts.items():
            if source not in SOURCES:
                raise ValueSourceError(
                    f"知らない取得元です: {action}／{variable}＝{source}"
                    f"（{'・'.join(SOURCES)} のどれか）"
                )
    distinct = {f for fs in sources.values() for f in fs}
    if meta.get("actions") is not None and int(meta["actions"]) != len(sources):
        raise ValueSourceError(
            f"行為の数が合いません: _meta {meta['actions']}／中身 {len(sources)}"
        )
    if meta.get("facts") is not None and int(meta["facts"]) != len(distinct):
        raise ValueSourceError(
            f"項目の数が合いません: _meta {meta['facts']}／中身 {len(distinct)}"
        )
    tool_actions = list(payload.get("tool_actions") or [])
    unknown_tool = [a for a in tool_actions if a not in sources]
    if unknown_tool:
        raise ValueSourceError(f"表に無い行為が tool_actions にあります: {unknown_tool}")
    for action, facts in sources.items():
        if action in tool_actions:
            continue
        wrong = sorted(v for v, s in facts.items() if s != SOURCE_DECLARED)
        if wrong:
            raise ValueSourceError(
                f"道具で行わない行為なのに申告でない項目があります: {action}／{wrong}"
            )
    per_recipient = {k: list(v) for k, v in (payload.get("per_recipient") or {}).items()}
    for action, variables in per_recipient.items():
        if action not in sources:
            raise ValueSourceError(f"表に無い行為が per_recipient にあります: {action}")
        missing = [v for v in variables if v not in sources[action]]
        if missing:
            raise ValueSourceError(
                f"per_recipient の項目が表にありません: {action}／{missing}"
            )
    out = ValueSources(
        meta=meta,
        tool_actions=tool_actions,
        per_recipient=per_recipient,
        sources={a: dict(f) for a, f in sources.items()},
        path=str(path),
    )
    if wiring is not None:
        check_against_wiring(out, wiring)
    return out


def check_against_wiring(value_sources: ValueSources, wiring, *, actor: str = "あおい") -> None:
    """用紙が読む項目と、表の項目の過不足を確かめる(第112回 パートA の2)。"""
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
