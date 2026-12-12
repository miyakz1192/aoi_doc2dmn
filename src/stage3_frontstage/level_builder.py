"""レベル判定(前段設計書12章 v0.24)。③a 前段の第4要素。

第3要素が作った「最終判定の新しい表1枚」について、IR の `target`
(dmn_model・entry_decision_id)と `level_determination`(atomic_fact・
intermediate・final)を**規則だけで**埋める(P55〜P61)。

## LLM は呼ばない

第1〜第3要素で、LLM に既定の答えを決めさせる作りは不安定で、提案に下げると安定した
(P33・P53)。第4要素は列集合と登録簿の照合だけで決まるので、LLM を使わない(12.2節)。
同じ入力なら必ず同じ出力になる。

## 手順(12.3節)と、この実装での対応

| 決定 | 中身 | 実装 |
| --- | --- | --- |
| P56 | `final.action` は常に `new_table` | `build_level` |
| P57 | 比べる相手は**同じ actor × action** の既存の最終判定のうち列の重なりが最も大きいもの(同点は登録順)。関係は列集合から求める(D58) | `find_compared_table`・`column_set_relation` |
| P58 | 関係が `exact_match` なら `level_merge_candidate`(設計上の確認)と統合の提案 | `build_level` |
| P59 | `atomic_fact.covered` は比較型のプリミティブが全部登録済みか。未登録があれば `level_new_primitive`(疑い) | `unregistered_primitives` |
| P60 | `intermediate` は常に空。既存の中間判定の入力に使われている fact を含むなら `level_intermediate_candidate`(設計上の確認) | `intermediate_input_facts` |
| P61 | `target` は第3要素の表の ID(K114)から機械的に作る。抽象的な Action は子孫に広げる印だけ残す(D76) | `level_target`・`routing_note` |

## 自動の範囲から外したもの(P55)

- 中間判定の新設・変更(`intermediate` の `add_row`・`add_column`)
- 既存の表への行の挿入(`final` の `add_rows`)

どちらも既存の判定を変え、別の条文の振る舞いに波及する(D49)。候補を見つけたら
ゲートで人に回すだけにする。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..stage3_generate.ir_schema import (
    PRIMITIVE_ARGS,
    ColumnSetRelationKind,
    ReviewGates,
)
from ..stage3_generate.registry import Registry

#: 登録済みの一致プリミティブ(設計書3.5節)。P59 の照合はこの一覧と行う。
#: `passthrough` は比較型ではないので、P59 の対象にしない。
REGISTERED_PRIMITIVES: frozenset[str] = frozenset(PRIMITIVE_ARGS) - {"passthrough"}

#: P56: 第4要素が出す最終判定の action は常にこれ(D81)。
FINAL_ACTION_NEW_TABLE = "new_table"


# --------------------------------------------------------------------------
# P57: 列集合の関係(D58)
# --------------------------------------------------------------------------


def column_set_relation(
    new_columns: list[str], existing_columns: list[str]
) -> ColumnSetRelationKind:
    """この条文の列集合と、既存の表の列集合の関係(D58)。

    - `exact_match`: 同じ列集合(既存の表の列だけでこの条文の条件が書ける)
    - `proper_subset`: 既存の列の**一部だけ**を使う(使わない列を「-」にすれば足せる)
    - `intersecting_non_subset`: 重なるが、既存の表に無い列も要る
    - `disjoint`: 1つも重ならない(「比べる相手がない」(None)とは区別する。D58)
    """
    new = set(new_columns)
    existing = set(existing_columns)
    if new == existing:
        return "exact_match"
    if not (new & existing):
        return "disjoint"
    if new < existing:
        return "proper_subset"
    return "intersecting_non_subset"


def final_tables_of(registry: Registry, actor: str, action: str) -> list[dict]:
    """その actor × action の既存の**最終判定**の表を、登録順に集める(P57)。

    最終判定かどうかは層1の `entry_points`(D16)で決まる。中間判定は `entry_points`
    が空なので入らない。1つの actor × action に表が複数付いてよい(D81)。
    """
    out: list[dict] = []
    for table in registry.decision_tables:
        for point in table.get("entry_points") or []:
            if point.get("actor") == actor and point.get("action") == action:
                out.append(table)
                break
    return out


def find_compared_table(
    registry: Registry,
    *,
    actor: str,
    action: str,
    columns: list[str],
    exclude_table_id: Optional[str] = None,
) -> tuple[Optional[dict], Optional[ColumnSetRelationKind], list[dict]]:
    """比べる相手と関係を**プログラムが**求める(P57)。

    相手は同じ actor × action の既存の最終判定のうち、**列の重なりが最も大きい**もの
    (同じなら登録順で先)。相手が1つも無ければ `(None, None, [])` を返す。
    決め手は列の重なりで、名前の近さではない。
    """
    candidates: list[dict] = []
    for table in final_tables_of(registry, actor, action):
        table_id = table.get("decision_table_id")
        if exclude_table_id is not None and table_id == exclude_table_id:
            continue
        existing = list(table.get("input_columns") or [])
        candidates.append(
            {
                "decision_table_id": table_id,
                "input_columns": existing,
                "overlap": len(set(columns) & set(existing)),
                "relation": column_set_relation(columns, existing),
            }
        )
    if not candidates:
        return None, None, []
    # 同点は登録順で先(max は最初の最大値を返す)
    best = max(candidates, key=lambda c: c["overlap"])
    table = next(
        t
        for t in registry.decision_tables
        if t.get("decision_table_id") == best["decision_table_id"]
    )
    return table, best["relation"], candidates


# --------------------------------------------------------------------------
# P59: 事実の層
# --------------------------------------------------------------------------


def fact_primitives(facts: dict, registry: Registry) -> dict[str, str]:
    """この条文が使う fact の名前 -> プリミティブ(新しい fact と既存の fact の両方)。

    新しい fact は IR の `facts.new_facts` が持つ宣言、既存の fact は層3から読む
    (`referenced_facts`)。層3に無い既存の fact は、プリミティブが分からないので
    `""`(空)にする(P59 の照合では未登録として扱う)。
    """
    out: dict[str, str] = {}
    for payload in facts.get("new_facts") or []:
        out[payload["variable"]] = payload.get("primitive") or "passthrough"
    for variable in facts.get("referenced_facts") or []:
        entry = registry.find_fact(variable)
        out[variable] = (entry or {}).get("primitive") or ""
    return out


def unregistered_primitives(facts: dict, registry: Registry) -> list[str]:
    """未登録の比較型のプリミティブを宣言順に並べる(P59)。

    `passthrough` は比較型ではないので対象にしない。登録済みの一覧は設計書3.5節の
    `PRIMITIVE_ARGS`(実装は③aの範囲外で、ここでは名前の照合にだけ使う)。
    """
    out: list[str] = []
    for variable, primitive in fact_primitives(facts, registry).items():
        if primitive == "passthrough":
            continue
        if primitive in REGISTERED_PRIMITIVES:
            continue
        name = primitive or f"（{variable} のプリミティブが層3に無い）"
        if name not in out:
            out.append(name)
    return out


# --------------------------------------------------------------------------
# P60: 中間判定の層
# --------------------------------------------------------------------------


def intermediate_tables(registry: Registry) -> list[dict]:
    """既存の中間判定の表(層1で `entry_points` が空のもの。D16)。"""
    return [t for t in registry.decision_tables if not (t.get("entry_points") or [])]


def intermediate_input_facts(registry: Registry) -> dict[str, list[str]]:
    """中間判定の入力に使われている fact -> その中間判定の表の id(P60)。"""
    out: dict[str, list[str]] = {}
    for table in intermediate_tables(registry):
        for column in table.get("input_columns") or []:
            if "." in column:
                # 「本人確認判定.identity_level」は別の判定の出力で、fact ではない
                continue
            out.setdefault(column, []).append(table.get("decision_table_id") or "")
    return out


def intermediate_candidates(facts: dict, registry: Registry) -> list[dict]:
    """この条文の facts のうち、既存の中間判定の入力に使われているもの(P60)。"""
    used = intermediate_input_facts(registry)
    out: list[dict] = []
    for variable in fact_primitives(facts, registry):
        if variable in used:
            out.append({"variable": variable, "tables": list(used[variable])})
    return out


# --------------------------------------------------------------------------
# P61: 判定先
# --------------------------------------------------------------------------


def level_target(table: dict) -> dict:
    """target を第3要素の表の ID(K114)から機械的に作る(P61)。

    `decision_id` は `decision_<slug>`(K114)なので、DMN モデルの名前はその `<slug>`
    にする。**名前は評価に使わない**(正解 IR の名前は人が付けた意味のある名前で、
    ここでは一致しない。12.4節と同じ扱い)。
    """
    decision_id = table.get("decision_id") or ""
    model = decision_id[len("decision_") :] if decision_id.startswith("decision_") else decision_id
    return {"dmn_model": model, "entry_decision_id": decision_id}


def routing_note(registry: Registry, action: str) -> dict:
    """抽象的な Action の印(D76。ルーティング表の行は後半の仕事)。

    抽象的な段の Action は、ルーティング表に自分の行を作らず、子孫の具体的な行為の
    行に継承される。③a では**印だけ**を残す。
    """
    kind = registry.action_kind(action) if action else "concrete"
    abstract = kind == "abstract"
    return {
        "action": action,
        "kind": kind,
        "abstract": abstract,
        "expands_to": registry.action_descendants(action) if abstract else [],
        "note": (
            "抽象的な Action なので、ルーティング表に自分の行は作らず子孫に広げる（D76）"
            if abstract
            else "具体的な Action なので、ルーティング表に自分の行を作る"
        ),
    }


# --------------------------------------------------------------------------
# 結果
# --------------------------------------------------------------------------


@dataclass
class LevelResult:
    """第4要素の出力。IR の `target`・`level_determination` と、ゲート・記録。"""

    target: dict
    level_determination: dict
    gates: ReviewGates
    compared_candidates: list[dict] = field(default_factory=list)
    merge_suggestion: Optional[str] = None
    routing: dict = field(default_factory=dict)
    gate_reasons: list[str] = field(default_factory=list)

    @property
    def final_action(self) -> str:
        return self.level_determination["final"]["action"]

    @property
    def compared_table_id(self) -> Optional[str]:
        return self.level_determination["final"]["compared_table_id"]

    @property
    def relation(self) -> Optional[str]:
        return self.level_determination["final"]["relation"]

    def to_json(self) -> dict:
        return {
            "target": dict(self.target),
            "level_determination": {
                "atomic_fact": dict(self.level_determination["atomic_fact"]),
                "intermediate": list(self.level_determination["intermediate"]),
                "final": dict(self.level_determination["final"]),
            },
            "gates": self.gates.gate_names(),
            "gate_reasons": list(self.gate_reasons),
            "compared_candidates": [dict(c) for c in self.compared_candidates],
            "merge_suggestion": self.merge_suggestion,
            "routing": dict(self.routing),
        }


def build_level(
    *,
    table: dict,
    actor: str,
    action: str,
    facts: dict,
    registry: Registry,
) -> LevelResult:
    """第3要素の表1枚について target と level_determination を埋める(P55〜P61)。

    LLM は呼ばない。`table` は第3要素の出力(`to_decision_table` の形)、`facts` は
    IR の `facts` 欄(確定した facts)、`registry` はその条文を入れる直前の登録簿。
    """
    columns = list(table.get("input_columns") or [])
    gates = ReviewGates()
    why: list[str] = []

    # P57: 比べる相手と関係
    compared, relation, candidates = find_compared_table(
        registry,
        actor=actor,
        action=action,
        columns=columns,
        exclude_table_id=table.get("decision_table_id"),
    )
    compared_id = None if compared is None else compared.get("decision_table_id")

    # P58: 統合の提案(出力は new_table のまま)
    merge_suggestion = None
    if relation == "exact_match":
        gates.level_merge_candidate = True
        merge_suggestion = f"既存の表 {compared_id} に行として足せる（列集合が完全一致）"
        why.append(merge_suggestion)

    # P59: 事実の層
    new_primitives = unregistered_primitives(facts, registry)
    if new_primitives:
        gates.level_new_primitive = True
        why.append(f"未登録の一致プリミティブ: {'・'.join(new_primitives)}")

    # P60: 中間判定の層(常に空)
    candidates_intermediate = intermediate_candidates(facts, registry)
    if candidates_intermediate:
        gates.level_intermediate_candidate = True
        shown = "・".join(
            f"{c['variable']}（{'・'.join(c['tables'])}）" for c in candidates_intermediate
        )
        why.append(f"既存の中間判定の入力に使われている fact: {shown}")

    level = {
        "atomic_fact": {
            "covered": not new_primitives,
            "new_primitives": list(new_primitives),
        },
        # P60: 中間判定は自動では変えない(D49)
        "intermediate": [],
        "final": {
            "compared_table_id": compared_id,
            "relation": relation,
            # P56: 常に新しい表
            "action": FINAL_ACTION_NEW_TABLE,
        },
    }
    return LevelResult(
        target=level_target(table),
        level_determination=level,
        gates=gates,
        compared_candidates=candidates,
        merge_suggestion=merge_suggestion,
        routing=routing_note(registry, action),
        gate_reasons=why,
    )
