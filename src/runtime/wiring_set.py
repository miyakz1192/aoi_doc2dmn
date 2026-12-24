"""配線の束を読み込む(R1・R9・R10)。

前段の配線ジェネレータは、条文(IR)ごとに4点セット(DMN・バインディング設定・
ルーティング表・登録簿)を書き出す(`WiringBundle.write_all`)。実行時はそれらを
**まとめて1つの配線**として使うので、ここで読み合わせる。

- ルーティング表: すべての束の `routes` をつなぐ(actor × action で引く)
- バインディング設定: fact ごとに1つ。同じ fact が複数の束に出たら
  **和集合**にする(D16)。値・同義語・関係に食い違いがあれば止める
- DMN: `dmn_model` ごとに1つのモデル
- 登録簿(層1): 表ごとの値の一覧(`column_values`。R9)と、レビューの状態
  (`human_review_status`。R10)を読む

**R10**: 承認済みでない表がある配線は、読み込みの時点で止める。評価で承認前の
配線を見るときだけ `allow_unapproved` で外せる。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Union

from src.stage3_generate.dmn_engine import DmnModel
from src.stage3_generate.ir_schema import OTHER_VALUE

#: R10: 承認済みとみなすレビューの状態
APPROVED = "approved"


class WiringConflictError(Exception):
    """同じ fact について、束の間で食い違う内容があった(A4)。"""


class UnapprovedTableError(Exception):
    """承認済みでない表が配線に入っていた(R10)。"""


def _merge_values(first: list[str], second: list[str]) -> list[str]:
    """値の和集合(宣言順。予約語「その他」は必ず末尾。D45)。"""
    out = [v for v in first if v != OTHER_VALUE]
    for value in second:
        if value != OTHER_VALUE and value not in out:
            out.append(value)
    if OTHER_VALUE in first or OTHER_VALUE in second:
        out.append(OTHER_VALUE)
    return out


def _merge_fact(into: dict, other: dict) -> dict:
    """同じ fact の定義を和集合にする(A4)。食い違いがあれば止める。"""
    variable = into.get("variable")
    if into.get("primitive") != other.get("primitive"):
        raise WiringConflictError(
            f"fact {variable!r} のプリミティブが束の間で食い違っています: "
            f"{into.get('primitive')!r} と {other.get('primitive')!r}"
        )
    merged = dict(into)
    merged["possible_values"] = _merge_values(
        list(into.get("possible_values") or []),
        list(other.get("possible_values") or []),
    )
    # R3: 同義語。同じ語が違う値を指していたら止める
    aliases = {a["alias"]: a for a in into.get("value_aliases") or []}
    for alias in other.get("value_aliases") or []:
        seen = aliases.get(alias["alias"])
        if seen is None:
            aliases[alias["alias"]] = alias
            continue
        if seen.get("value") != alias.get("value"):
            raise WiringConflictError(
                f"fact {variable!r} の同義語 {alias['alias']!r} が束の間で違う値を"
                f"指しています: {seen.get('value')!r} と {alias.get('value')!r}"
            )
    if aliases:
        merged["value_aliases"] = list(aliases.values())
    # R9: 値の関係。同じ組に違う関係が付いていたら止める
    relations: dict[frozenset, dict] = {
        frozenset(r["values"]): r for r in into.get("value_relations") or []
    }
    for relation in other.get("value_relations") or []:
        key = frozenset(relation["values"])
        seen = relations.get(key)
        if seen is None:
            relations[key] = relation
            continue
        if seen.get("relation") != relation.get("relation"):
            raise WiringConflictError(
                f"fact {variable!r} の値の組 {sorted(key)} に違う関係が付いています: "
                f"{seen.get('relation')!r} と {relation.get('relation')!r}"
            )
    if relations:
        merged["value_relations"] = list(relations.values())
    return merged


@dataclass
class WiringSet:
    """配線の束(ルーティング表・バインディング設定・DMN モデル・層1)。"""

    routes: list[dict] = field(default_factory=list)
    facts: dict[str, dict] = field(default_factory=dict)
    models: dict[str, object] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    #: R9: 判定 ID -> 列 -> その条文が挙げた値(層1の `column_values`)
    column_values: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    #: R10: 判定 ID -> レビューの状態(読めない表は None)
    review_status: dict[str, Optional[str]] = field(default_factory=dict)
    #: R10: 承認済みでない表(読み込みで止めるときに並べる)
    unapproved: list[dict] = field(default_factory=list)

    # ---- 引き当て ----

    def routes_for(self, actor: str, action: str) -> list[dict]:
        """actor × action の行をすべて返す(D81。1つの要求に判定が複数付く)。"""
        return [
            r
            for r in self.routes
            if r.get("actor") == actor and r.get("action") == action
        ]

    def bindings_for(self, variables: list[str]) -> dict:
        """入口に渡すバインディング設定(宣言順)。"""
        return {
            "facts": [self.facts[v] for v in variables if v in self.facts],
        }

    def model_of(self, dmn_model: Optional[str]):
        model = self.models.get(dmn_model or "")
        if model is None:
            raise KeyError(f"DMN モデル {dmn_model!r} が配線にありません")
        return model

    def all_bindings(self) -> dict:
        return {"facts": list(self.facts.values())}

    def values_of(self, decision_id: str, variable: str) -> Optional[list[str]]:
        """その判定の表が、その列について挙げた値(R9)。無ければ None。

        None は「一覧が無い表」で、実行時は層3の値で見る(いまの動き)。
        """
        values = (self.column_values.get(decision_id) or {}).get(variable)
        return list(values) if values else None


def _merge_registry(wiring: WiringSet, payload: dict) -> None:
    """束の登録簿(層1・層3)から、値の一覧とレビューの状態を取り込む。"""
    for table in payload.get("decision_tables") or []:
        decision_id = table.get("decision_id")
        if not decision_id:
            continue
        values = table.get("column_values") or {}
        if values:
            into = wiring.column_values.setdefault(decision_id, {})
            for column, listed in values.items():
                into[column] = _merge_values(into.get(column, []), list(listed))
        status = table.get("human_review_status")
        known = wiring.review_status.get(decision_id)
        if status is None:
            # 状態の欄が無い写し(教え込みで足した層1など)は「記録が無い」だけなので、
            # すでに読めている状態を消さない
            wiring.review_status.setdefault(decision_id, None)
        elif known is None or known == APPROVED:
            # 同じ表に違う状態が付いていたら、厳しい側(承認されていない)を採る
            wiring.review_status[decision_id] = (
                status if known != APPROVED or status != APPROVED else APPROVED
            )
    for fact in payload.get("fact_registry") or []:
        variable = fact.get("variable")
        if not variable:
            continue
        if variable in wiring.facts:
            wiring.facts[variable] = _merge_fact(wiring.facts[variable], fact)
        else:
            wiring.facts[variable] = dict(fact)


def load_wiring_set(
    directory: str | Path,
    *,
    model_factory=DmnModel,
    allow_unapproved: Union[bool, Iterable[str]] = False,
) -> WiringSet:
    """ディレクトリの中の4点セットをすべて読み込む(ファイル名は書き出しのまま)。

    `<名前>.dmn` / `<名前>_bindings.json` / `<名前>_routing.json` /
    `<名前>_registry.json` の組を探す。`model_factory` を差し替えると、DMN の
    代わりに別のエンジンを使える(シナリオ評価で表そのものを引くときに使う)。

    `allow_unapproved` は R10 の例外で、`True`(すべて許す)か、許す判定 ID・
    決定表 ID の集まりを渡す。既定は `False`(承認済みでない表があれば止める)。
    """
    base = Path(directory)
    wiring = WiringSet()
    # DMN は、ルーティング表の無いモデル(初期登録のモデルなど)も読む。継承する判定が
    # そこにあることがある(D75)
    for dmn_path in sorted(base.glob("*.dmn")):
        wiring.models[dmn_path.stem] = model_factory(str(dmn_path))
    for registry_path in sorted(base.glob("*_registry.json")):
        _merge_registry(
            wiring, json.loads(registry_path.read_text(encoding="utf-8"))
        )
    for routing_path in sorted(base.glob("*_routing.json")):
        name = routing_path.name[: -len("_routing.json")]
        payload = json.loads(routing_path.read_text(encoding="utf-8"))
        for route in payload.get("routes", []):
            wiring.routes.append(route)
        bindings_path = base / f"{name}_bindings.json"
        if bindings_path.exists():
            bindings = json.loads(bindings_path.read_text(encoding="utf-8"))
            for fact in bindings.get("facts", []):
                variable = fact["variable"]
                if variable in wiring.facts:
                    # D16: 同じ fact が複数の束に出たら和集合にする
                    wiring.facts[variable] = _merge_fact(wiring.facts[variable], fact)
                else:
                    wiring.facts[variable] = dict(fact)
        wiring.sources.append(name)
    # ルーティング表が名前で指す dmn_model が、読み込んだモデルの名前と合うことを
    # 確かめる(合わないと実行時に引けない)
    missing = sorted(
        {
            r.get("dmn_model")
            for r in wiring.routes
            if r.get("dmn_model") not in wiring.models
        }
        | {
            d.get("dmn_model")
            for r in wiring.routes
            for d in r.get("inherited_decisions", [])
            if d.get("dmn_model") not in wiring.models
        }
    )
    if missing:
        raise FileNotFoundError(
            f"ルーティング表が指す DMN モデル {missing} が {base} にありません。"
        )
    _check_approved(wiring, base, allow_unapproved)
    return wiring


def _check_approved(
    wiring: WiringSet, base: Path, allow_unapproved: Union[bool, Iterable[str]]
) -> None:
    """R10: 承認済みでない表が配線に入っていないかを確かめる。

    配線の中で**実際に評価されうる判定**(ルーティング表の行・継承する判定と、
    それらがたどる中間判定)だけを見る。登録簿に載っているだけで DMN に無い表は
    配線に入っていないので見ない。レビューの状態が読めない表(初期登録など)は、
    記録が無いので**承認済みとみなさない**。
    """
    wanted: list[tuple[str, str]] = []
    for route in wiring.routes:
        targets = [route] + list(route.get("inherited_decisions") or [])
        for target in targets:
            model_name = target.get("dmn_model")
            decision_id = target.get("decision_id")
            if not decision_id or model_name not in wiring.models:
                continue
            model = wiring.models[model_name]
            for sub in _decisions_under(model, decision_id):
                if (model_name, sub) not in wanted:
                    wanted.append((model_name, sub))
    allowed: set[str] = set()
    if allow_unapproved is not True and allow_unapproved:
        allowed = {str(x) for x in allow_unapproved}  # type: ignore[arg-type]
    unapproved = [
        {
            "dmn_model": model_name,
            "decision_id": decision_id,
            "human_review_status": wiring.review_status.get(decision_id),
            # 明示で許した表かどうか(記録に残す。報告で並べるため)
            "allowed": allow_unapproved is True or decision_id in allowed,
        }
        for model_name, decision_id in wanted
        if wiring.review_status.get(decision_id) != APPROVED
    ]
    wiring.unapproved = unapproved
    blocking = [u for u in unapproved if not u["allowed"]]
    if blocking:
        listed = "、".join(
            f"{u['decision_id']}（{u['human_review_status'] or '記録なし'}）"
            for u in blocking
        )
        raise UnapprovedTableError(
            f"承認済みでない表が配線に入っています(R10): {listed}。"
            f"（{base}）評価で承認前の配線を見るときは allow_unapproved を指定する。"
        )


def _decisions_under(model, decision_id: str) -> list[str]:
    """その判定と、たどる先の中間判定の ID(宣言順・重複なし)。"""
    decisions = getattr(model, "decisions", None) or {}
    out: list[str] = []

    def walk(current: str) -> None:
        if current in out or current not in decisions:
            return
        out.append(current)
        for sub in getattr(decisions[current], "required_decision_ids", []) or []:
            walk(sub)

    walk(decision_id)
    return out
