"""前段の4つの要素を通しで流す(前段設計書13章・P63〜P66。第84回 パートB・C)。

## これは何か

これまで、前段の4つの要素は**要素ごとに**測ってきた。第1要素は正解の条文から、
第2要素は正解の Action から、第3要素は正解の列から、第4要素は正解の表から、
それぞれ入力を受け取っていた。本 module は、**前の要素の出力を次の要素の入力に
する**(P63)。

    条文 → ①第1要素 Action 正規化 → ②第2要素 事実の抽出
         → ③第3要素 行の構成     → ④第4要素 レベル判定 → ClauseIR 1件

1件の条文の中では正解をいっさい入れない。条文と条文の間では、これまでの教師ありと
同じように**正解**(第1要素の正解の Action・第2要素の正解の facts・第3要素の正解の
表)を台帳・層1〜3に足してから次へ進む(P63・P13・P42)。誤りが条文をまたいで
積み重なると、原因を切り分けられないためである。

## 4つの要素のつなぎ目

| つなぎ目 | 前の要素が渡すもの | 次の要素が受け取るもの |
| --- | --- | --- |
| ①→② | Action の名前(`normalized`)と条文の語句(`surface`) | `action_name`・`action_surface`(寄せ先の範囲を決める。P37 改訂) |
| ②→③ | 確定した facts(新規＋既存)と値 | 決定表の列(`FactColumn`。P46) |
| ③→④ | 表1枚(`to_decision_table` の形) | 比べる相手・列集合の関係(P57)、判定先(P61) |

## ゲート

要素ごとのゲートは、IR 1件にまとめる(`merge_gates`)。IR そのものから導出される
ゲート(軸1・軸2・未承認の Action/fact・新しいプリミティブ。D14・D20)は
`build_review_gates` が立てるので、4つの要素が立てたゲートと OR を取る。
人に回るかどうか(P65)は、まとめたあとのゲートで数える。

## `golden_path.py` との関係

`golden_path.py`(手で書いたゴールデンパスの IR)は消さない。置き換えの完了は、
通し運転が合格してからである(第84回 パートB3)。

## 実行

    # 開発用25件＋使用済みの保留用12件の通し運転(P66。14b・k=1・temperature 0.0)
    .venv/bin/python3 -m src.stage3_frontstage.run_frontstage --all

    # 正解を返す偽の LLM で筋だけ確かめる(Ollama 不要)
    .venv/bin/python3 -m src.stage3_frontstage.run_frontstage --dev25 --use-oracle
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.common import mem_guard
from src.stage3_generate.ir_schema import (
    DESIGN_CHECK_GATES,
    OTHER_VALUE,
    SUSPICION_GATES,
    ClauseIR,
    ReviewGates,
    clause_ir_from_json,
    derived_possible_values,
)
from src.stage3_generate.registry import Registry

from .action_ledger import ActionEntry, ActionLedger
from .action_normalizer import ActionNormalizer, ActionNormalizationResult
from .fact_extractor import FactExtractionResult, FactExtractor, OllamaJsonLlm
from .fact_gold import load_items as load_gold_items
from .fact_ledger import FactLedger
from .level_builder import LevelResult, build_level
from .row_builder import FactColumn, RowBuildResult, RowBuilder
from .run_row_eval import (
    DEV_FACT_GOLD_FILE,
    HOLDOUT_FACT_GOLD_FILE,
    REGISTRY_PATH,
    ROW_GOLD_FILE_V3,
    ROW_GOLD_HOLDOUT_FILE,
    columns_from_gold,
    compare_behaviour,
    load_row_gold,
    reference_table,
    row_gold_answers,
)

OUT_DIR = "out/frontstage"
# P66: 通し運転に使う条文(開発用25件＋使用済みの保留用12件)
RUN_SETS: tuple[tuple[str, str, str], ...] = (
    ("dev25", DEV_FACT_GOLD_FILE, ROW_GOLD_FILE_V3),
    ("holdout12", HOLDOUT_FACT_GOLD_FILE, ROW_GOLD_HOLDOUT_FILE),
)
# ②の分類結果(軸1・軸2)は正解ファイルが持つ。持たない件の既定(ゲートの計算にだけ使う)
DEFAULT_AXIS1 = "ハード制約"
DEFAULT_AXIS2 = "宣言的"


# --------------------------------------------------------------------------
# ②→③のつなぎ目: 第2要素の出力から決定表の列を作る(P46)
# --------------------------------------------------------------------------


def columns_from_facts(
    result: FactExtractionResult, registry: Registry
) -> list[FactColumn]:
    """第2要素の**出力**から第3要素の入力の列を作る(P46)。

    `columns_from_gold` の通し運転版である。違いは、値とプリミティブを正解ではなく
    第2要素の出力から取ることだけで、比較型の「取れる値すべて」(D59・P51)は
    同じように登録簿から読む。層3に無い新しい比較型は、プリミティブの定義から導く。
    """
    primitives: dict[str, str] = {}
    quotes: dict[str, list[str]] = {}
    for fact in result.facts.new_facts:
        primitives[fact.variable] = getattr(fact, "primitive", "passthrough")
    for proposal in result.trace.proposals:
        if proposal.quotes:
            quotes.setdefault(proposal.variable, []).extend(proposal.quotes)
    for condition in result.trace.conditions:
        for match in result.trace.matches:
            if match.chosen and match.value == condition.value and condition.quote:
                quotes.setdefault(match.chosen, []).append(condition.quote)
    registry_facts = {f["variable"]: f for f in registry.fact_registry}

    out: list[FactColumn] = []
    for variable, values in result.values_by_fact().items():
        entry = registry_facts.get(variable, {})
        primitive = primitives.get(variable) or entry.get("primitive") or "passthrough"
        all_values = list(entry.get("possible_values") or [])
        if not all_values and primitive != "passthrough":
            all_values = list(derived_possible_values(primitive) or [])
        seen: list[str] = []
        for value in values:
            if value not in seen:
                seen.append(value)
        out.append(
            FactColumn(
                variable=variable,
                values=seen,
                primitive=primitive,
                quotes=quotes.get(variable, []),
                all_values=all_values,
            )
        )
    return out


# --------------------------------------------------------------------------
# ゲートと IR
# --------------------------------------------------------------------------


GATE_OWNER: dict[str, str] = {
    "action_surface_unverified": "element1",
    "action_surface_ambiguous": "element1",
    "action_synonym_merge": "element1",
    "action_synonym_suggested": "element1",
    "action_abstract_selected": "element1",
    "action_name_rule": "element1",
    "action_possible_duplicate": "element1",
    "fact_value_unverified": "element2",
    "fact_possible_duplicate": "element2",
    "comparison_fact_proposed": "element2",
    "fact_reuse_suggested": "element2",
    "row_fact_unused": "element3",
    "row_direction_mixed": "element3",
    "row_rule_deviation": "element3",
    "row_exception_detected": "element3",
    "row_multi_norm": "element3",
    "row_escalation": "element3",
    "row_word_cue_atypical": "element3",
    "level_merge_candidate": "element4",
    "level_new_primitive": "element4",
    "level_intermediate_candidate": "element4",
}
ELEMENT_LABELS = {
    "element1": "第1要素",
    "element2": "第2要素",
    "element3": "第3要素",
    "element4": "第4要素",
    "ir": "IR 全体",
}


def merge_gates(*gates: ReviewGates) -> ReviewGates:
    """要素ごとのゲートを IR 1件分にまとめる(OR を取る)。"""
    out = ReviewGates()
    for field_name in vars(out):
        if any(getattr(g, field_name, False) for g in gates):
            setattr(out, field_name, True)
    return out


def gates_by_element(gates: ReviewGates) -> dict[str, list[str]]:
    """立ったゲートを、立てた要素ごとに分ける(P65 の内訳)。"""
    out: dict[str, list[str]] = {}
    for name in gates.gate_names():
        out.setdefault(GATE_OWNER.get(name, "ir"), []).append(name)
    return out


def build_ir_payload(
    *,
    clause_ref: str,
    clause_text: str,
    actor: str,
    axis1: dict,
    axis2: dict,
    action: ActionNormalizationResult,
    facts: FactExtractionResult,
    row: RowBuildResult,
    level: LevelResult,
    registered_at: str,
) -> dict:
    """4つの要素の出力から ClauseIR の JSON を組む(`clause_ir_from_json` で読む形)。

    `scope`(判定の及ぶ範囲)は、どの要素も作らない欄なので空にする。名前の欄
    (`decision_name` など)は第3要素が機械的に付けたもので、評価には使わない(P61)。
    """
    facts_payload = facts.to_json()["facts"]
    return {
        "clause_ref": clause_ref,
        "clause_text": clause_text,
        "axis1_result": dict(axis1),
        "axis2_result": dict(axis2),
        "actor": actor,
        "action": {
            "surface": action.action.surface,
            "normalized": action.action.normalized,
            "is_new": action.action.is_new,
            "approved_by": None,
        },
        # どの要素も作らない欄(④レビューで人が書く)
        "scope": "",
        "target": dict(level.target),
        "facts": facts_payload,
        "level_determination": level.level_determination,
        "rule_row_additions": [],
        "new_decision_tables": [row.table],
        "compound_fact_application": {
            "rejected_in_primitive": False,
            "rationale": (
                "複合 fact は作らず、条件の組み合わせは決定表の1行の列として表す"
                "(複合fact禁止原則)。第3要素が組んだ行がそれに当たる"
            ),
        },
        "provenance": {
            "origin": "regulation_clause",
            "clause_ref": clause_ref,
            "registered_by": "run_frontstage(通し運転。P63)",
            "registered_at": registered_at,
        },
        "human_review_status": "pending",
    }


# --------------------------------------------------------------------------
# 通し運転の1件分
# --------------------------------------------------------------------------


@dataclass
class ClauseInput:
    """通し運転の入力(1条文)。正解は入れない(P63)。"""

    clause_id: str
    clause_ref: str
    clause_text: str
    actor: str = "あおい"
    context: Optional[list[dict]] = None
    axis1: dict = field(default_factory=lambda: {"label": DEFAULT_AXIS1})
    axis2: dict = field(default_factory=lambda: {"label": DEFAULT_AXIS2})


@dataclass
class FrontstageResult:
    """通し運転の出力(1条文)。IR 1件と、要素ごとの Trace・ゲート。"""

    clause_id: str
    clause_ref: str
    ir: ClauseIR
    # `ClauseIR` は JSON に出す口を持たないので、組み立てた payload も持っておく
    ir_payload: dict
    action: ActionNormalizationResult
    facts: FactExtractionResult
    row: RowBuildResult
    level: LevelResult
    columns: list[FactColumn]
    gates: ReviewGates
    elapsed_seconds: float = 0.0
    llm_calls: dict[str, int] = field(default_factory=dict)

    @property
    def action_name(self) -> str:
        return self.action.action.normalized

    def to_json(self) -> dict:
        return {
            "clause_id": self.clause_id,
            "clause_ref": self.clause_ref,
            "ir": dict(self.ir_payload),
            "human_review_status": self.ir.human_review_status,
            "columns": [c.to_json() for c in self.columns],
            "gates": self.gates.gate_names(),
            "gate_reasons": self.gates.reasons(),
            "gates_by_element": gates_by_element(self.gates),
            "elements": {
                "element1": self.action.to_json(),
                "element2": self.facts.to_json(),
                "element3": {
                    "table": self.row.table,
                    "trace": self.row.trace.to_json(),
                    "gates": self.row.gates.gate_names(),
                },
                "element4": self.level.to_json(),
            },
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "llm_calls": dict(self.llm_calls),
        }


class Frontstage:
    """4つの要素をつないだ前段(P63)。状態は登録簿1つにまとめて持つ。

    台帳(Action)・層3(fact)・層1/層2(表)は、どれも登録簿の中にある。要素に渡す
    入れ物(`ActionLedger`・`FactLedger`)は条文ごとに登録簿から作り直すので、
    条文の間の教え込み(`teach`)は登録簿だけを触ればよい。

    LLM は要素ごとに差し替えられる(単体テストでモックを入れるため)。
    """

    def __init__(
        self,
        registry: Registry,
        *,
        llm=None,
        action_llm=None,
        fact_llm=None,
        row_llm=None,
        temperature: float = 0.0,
    ) -> None:
        self.registry = registry
        self.temperature = temperature
        self.normalizer = ActionNormalizer(action_llm or llm, temperature=temperature)
        self.extractor = FactExtractor(fact_llm or llm, temperature=temperature)
        self.builder = RowBuilder(row_llm or llm, temperature=temperature)

    # ---- 要素に渡す入れ物 ----

    def action_ledger(self) -> ActionLedger:
        return ActionLedger.from_json(self.registry.action_ledger)

    def fact_ledger(self) -> FactLedger:
        return FactLedger.from_registry(self.registry)

    # ---- 1条文を通す ----

    def run_clause(self, clause: ClauseInput) -> FrontstageResult:
        """1件の条文を第1要素から第4要素まで流す。正解は入れない(P63)。"""
        started = time.monotonic()
        context = clause.context or []

        # 第1要素: Action 正規化
        action = self.normalizer.normalize(
            clause.clause_text,
            clause.clause_ref,
            self.action_ledger(),
            context=context,
        )

        # 第2要素: 事実の抽出(①の出力を入力にする)
        facts = self.extractor.extract(
            clause.clause_text,
            clause.clause_ref,
            self.fact_ledger(),
            action_name=action.action.normalized,
            action_surface=action.action.surface,
            context=context,
        )

        # 第3要素: 行の構成(②の出力を列にする)
        columns = columns_from_facts(facts, self.registry)
        row = self.builder.build(
            key=clause.clause_id,
            clause_ref=clause.clause_ref,
            clause_text=clause.clause_text,
            action_name=action.action.normalized,
            action_surface=action.action.surface,
            columns=columns,
            context=context,
        )

        # 第4要素: レベル判定(③の表を入力にする)
        level = build_level(
            table=row.table,
            actor=clause.actor,
            action=action.action.normalized,
            facts=facts.to_json()["facts"],
            registry=self.registry,
        )

        payload = build_ir_payload(
            clause_ref=clause.clause_ref,
            clause_text=clause.clause_text,
            actor=clause.actor,
            axis1=clause.axis1,
            axis2=clause.axis2,
            action=action,
            facts=facts,
            row=row,
            level=level,
            registered_at=f"{time.strftime('%Y-%m-%dT%H:%M:%S')}+00:00",
        )
        ir = clause_ir_from_json(payload)
        gates = merge_gates(
            ir.review_gates, action.gates, facts.gates, row.gates, level.gates
        )
        ir.review_gates = gates
        return FrontstageResult(
            clause_id=clause.clause_id,
            clause_ref=clause.clause_ref,
            ir=ir,
            ir_payload=payload,
            action=action,
            facts=facts,
            row=row,
            level=level,
            columns=columns,
            gates=gates,
            elapsed_seconds=time.monotonic() - started,
            llm_calls={
                "element1": action.trace.llm_calls,
                "element2": facts.trace.llm_calls,
                "element3": row.trace.llm_calls,
                "element4": 0,
            },
        )

    # ---- 条文と条文の間(教師あり。P63) ----

    def teach(self, gold: dict) -> list[str]:
        """正解を台帳・層1〜3に足してから次の条文へ進む(P63)。

        足すのは前段の出力ではなく**正解**である(P13・P42)。中身は、これまでの
        要素ごとの評価と同じ3つ。

        1. 第1要素の正解の Action(段・親・条文の語句つき)
        2. 第2要素の正解の facts(新しい fact と、既存の fact への値の追加)
        3. 第3要素の正解の表(層1・層2)
        """
        log: list[str] = []
        log.extend(self._teach_action(gold))
        log.extend(self._teach_facts(gold))
        log.extend(self._teach_tables(gold))
        return log or ["足すものは無かった"]

    def _teach_action(self, gold: dict) -> list[str]:
        ir = gold["ir"]
        name = ir["action"]["normalized"]
        surface = ir["action"].get("surface", "")
        action_gold = gold.get("action_gold") or {}
        ledger = self.action_ledger()
        log: list[str] = []
        if ledger.find(name) is None:
            definition = action_gold.get("definition") or ir["action"].get("definition")
            if isinstance(definition, dict):
                definition = definition.get("text", "")
            ledger.add(
                ActionEntry(
                    name=name,
                    definition=definition or "",
                    kind=action_gold.get("kind") or ir["action"].get("kind") or "concrete",
                    parent=action_gold.get("parent") or ir["action"].get("parent"),
                    excludes=[],
                    surfaces=[],
                    actors=[ir.get("actor")] if ir.get("actor") else [],
                    name_status="approved",
                    definition_status="provisional",
                    # 正解ファイルによって欄の名前が違う(`approved_by`/`reviewed_by`)
                    approved_by=(
                        (gold.get("review") or {}).get("approved_by")
                        or (gold.get("review") or {}).get("reviewed_by")
                    ),
                    provenance={
                        "origin": "frontstage_gold",
                        "clause_ref": ir["clause_ref"],
                        "registered_by": "run_frontstage(教師あり。P63)",
                    },
                )
            )
            log.append(f"台帳に追加: {name}")
        else:
            log.append(f"語句を追加: {name} ← {surface}")
        ledger.record_surface(
            name, surface, ir["clause_ref"], action_gold.get("core_verb") or ""
        )
        self.registry.action_ledger = ledger.to_json()
        return log

    def _teach_facts(self, gold: dict) -> list[str]:
        """正解の fact を層3に足す(P42。`teach_table` が層1と一緒に足す)。"""
        facts = gold["ir"]["facts"]
        log: list[str] = []
        for variable, additions in (facts.get("value_additions") or {}).items():
            entry = self.registry.find_fact(variable)
            if entry is None:
                continue
            values = list(entry.get("possible_values") or [])
            added = [
                a["value"] for a in additions if a["value"] not in values
            ]
            if not added:
                continue
            # D45: 予約語「その他」は末尾のまま
            tail = [v for v in values if v == OTHER_VALUE]
            head = [v for v in values if v != OTHER_VALUE]
            entry["possible_values"] = head + added + tail
            log.append(f"{variable} に値 {'、'.join(added)} を足した")
        return log

    def _teach_tables(self, gold: dict) -> list[str]:
        from .run_level_eval import teach_table

        return teach_table(self.registry, gold)


# --------------------------------------------------------------------------
# 評価に流す条文(P66): 開発用25件＋使用済みの保留用12件
# --------------------------------------------------------------------------


ACTION_GOLD_FILES: tuple[str, ...] = (
    "testdata/action_gold/action_gold_v4.json",
    "testdata/action_gold/action_gold_dev2_v1.json",
    "testdata/action_gold/action_gold_dev3_v1.json",
)


def action_gold_index(root: Optional[str | Path] = None) -> dict[str, dict]:
    """条文 ID -> 第1要素の正解(5.1節の分類に使う)。

    開発用25件の正解は `testdata/action_gold/` の正解ファイルにある。保留用12件は
    第1要素の正解を持つ正解ファイルが無く、第2要素の正解の中に `action_gold` として
    埋め込まれている(第62回パートA)ので、そちらから同じ形に組み直す。
    """
    base = Path(root) if root is not None else Path(".")
    out: dict[str, dict] = {}
    for name in ACTION_GOLD_FILES:
        path = base / name
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for item in payload["items"]:
            clause_id = item.get("clause_id")
            if clause_id and clause_id not in out:
                out[clause_id] = item
    return out


def action_gold_item(gold: dict, index: dict[str, dict]) -> Optional[dict]:
    """1件分の第1要素の正解(無ければ None)。"""
    found = index.get(gold["gold_id"])
    if found is not None:
        return found
    embedded = gold.get("action_gold") or {}
    if not embedded.get("normalized"):
        return None
    ir = gold["ir"]
    return {
        "clause_id": gold["gold_id"],
        "clause_ref": ir["clause_ref"],
        "text": ir["clause_text"],
        "expected": {
            "surface": embedded.get("surface") or ir["action"].get("surface", ""),
            "normalized": embedded["normalized"],
            "is_new": bool(embedded.get("is_new")),
            "core_verb": embedded.get("core_verb") or "",
            "kind": embedded.get("kind") or "concrete",
            "parent": embedded.get("parent"),
        },
        "definition": embedded.get("definition") or {},
        "review": gold.get("review") or {},
    }


def load_run_items(
    sets=RUN_SETS, *, root: Optional[str | Path] = None
) -> list[dict]:
    """通し運転に流す件を、manifest の順に並べる(P66)。

    第3要素の正解で「評価から外す」と決めた件(`exclude: true`。K136)は飛ばす
    (37件はこの除外の後の数である)。
    """
    base = Path(root) if root is not None else Path(".")
    index = action_gold_index(root)
    out: list[dict] = []
    for name, fact_gold, row_gold in sets:
        answers = row_gold_answers(load_row_gold(base / row_gold))
        for item in load_gold_items(base / fact_gold, root=base):
            gold = item["gold"]
            entry = answers.get(gold["gold_id"], {})
            if entry.get("exclude"):
                continue
            out.append(
                {
                    "set": name,
                    "order": item["order"],
                    "gold": gold,
                    "row_answer": entry,
                    "action_gold": action_gold_item(gold, index),
                }
            )
    return out


def axis_payload(gold: dict, which: str) -> dict:
    """②の分類結果(1軸分)。通し運転の入力であって、前段が作るものではない。

    正解 IR 5件は②の実出力をそのまま持つ。残りの件はラベルだけを持つので、
    確からしさは 1.0 にする(`confidence_below_threshold` を立てないため。D14 の
    ゲートは②の確からしさの話で、通し運転で測る4つの要素の誤りではない)。
    """
    ir = gold["ir"]
    found = ir.get(f"{which}_result")
    if isinstance(found, dict) and "confidence" in found:
        return dict(found)
    fact_gold = gold.get("fact_gold") or {}
    default = DEFAULT_AXIS1 if which == "axis1" else DEFAULT_AXIS2
    return {
        "label": fact_gold.get(which) or default,
        # ②のゲート(確からしさ・逐語・語彙の3つ。`gate_kind` の "other")は、
        # 通し運転で測る4つの要素の誤りではない。ラベルだけの件で立てると、
        # 人に回る割合(P65)が②の都合で動いてしまうので立てない
        "confidence": 1.0,
        "rationale": "正解ファイルが持つ②の分類結果（ラベルだけ）",
        "evidence_quote": "",
        "quote_verified": True,
    }


def clause_input(gold: dict) -> ClauseInput:
    """正解ファイルの1件から、通し運転の入力を作る(正解の欄は渡さない)。"""
    ir = gold["ir"]
    return ClauseInput(
        clause_id=gold["gold_id"],
        clause_ref=ir["clause_ref"],
        clause_text=ir["clause_text"],
        actor=ir.get("actor") or "あおい",
        context=gold.get("context") or [],
        # ②の分類結果。正解ファイルが持つ件はそれを使う(①〜④の外の要素)
        axis1=axis_payload(gold, "axis1"),
        axis2=axis_payload(gold, "axis2"),
    )


# --------------------------------------------------------------------------
# 誤りの分類(P64)
# --------------------------------------------------------------------------


def judge_element1(
    item: dict, result: FrontstageResult, ledger: ActionLedger
) -> dict:
    """第1要素の誤りを 5.1節のとおりに分ける(正解が無ければ判定しない)。"""
    from .run_action_eval import SEVERE as ACTION_SEVERE
    from .run_action_eval import CLASS_LABELS, classify

    gold_item = item["action_gold"]
    if gold_item is None:
        return {"verdict": None, "label": "正解なし", "severe": False}
    verdict = classify(gold_item, result.action, ledger)
    return {
        "verdict": verdict,
        "label": CLASS_LABELS[verdict],
        "severe": verdict in ACTION_SEVERE,
        "expected": gold_item["expected"]["normalized"],
        "chosen": result.action_name,
    }


def judge_element2(item: dict, result: FrontstageResult) -> dict:
    """第2要素の誤りを P40 のとおりに分ける(`run_fact_eval.judge` をそのまま使う)。"""
    from .run_fact_eval import judge as judge_facts

    judged = judge_facts(item["order"], item["gold"], result.facts)
    return {
        "verdict": judged.verdict,
        "severe": bool(judged.severe_errors),
        "severe_errors": [dict(e) for e in judged.severe_errors],
        "middle_errors": len(judged.middle_errors),
        "columns_match": None,
    }


def judge_element3(
    item: dict, result: FrontstageResult, registry: Registry
) -> dict:
    """第3要素の誤り(穴)を P52 のとおりに数える(P64 の「比べられない」つき)。

    第2要素の列が正解と違えば、表としての振る舞いは比べられない(P51)。列の名前だけ
    でなく**値**も同じでなければ、組み合わせを作る土台(`domain`)が違うので比べ先の
    表と突き合わせられない。比べられない件では `comparable=False` とし、重大な誤りの
    判定は第2要素に任せる(P64)。
    """
    gold = item["gold"]
    want_columns = columns_from_gold(gold, registry)
    want_names = [c.variable for c in want_columns]
    got_names = [c.variable for c in result.columns]
    same_variables = set(want_names) == set(got_names) and bool(want_names)
    want_values = {c.variable: set(c.values) for c in want_columns}
    got_values = {c.variable: set(c.values) for c in result.columns}
    comparable = same_variables and want_values == got_values
    out: dict = {
        "comparable": comparable,
        "same_variables": same_variables,
        "gold_columns": want_names,
        "columns": got_names,
        "holes": None,
        "over_prohibited": None,
        "severe": False,
    }
    if not comparable:
        out["why_not_comparable"] = (
            "列の名前が違う" if not same_variables else "列の値が違う"
        )
        return out
    want, want_source = reference_table(
        gold, item["row_answer"], want_columns, RowBuilder(None)
    )
    comparison = compare_behaviour(want, result.row.table, result.columns)
    out["gold_table_source"] = want_source
    out["holes"] = comparison["holes"]
    out["over_prohibited"] = comparison["over_prohibited"]
    out["level_differs"] = comparison["level_differs"]
    out["same"] = comparison["same"]
    out["combinations"] = comparison["combinations"]
    # P52: 重大な誤りは「穴」(合成すると正解の表より緩くなる)
    out["severe"] = bool(comparison["holes"])
    return out


def judge_element4(result: FrontstageResult) -> dict:
    """第4要素は P56 のとおり `final.action` が `new_table` であることを見る。"""
    action = result.level.final_action
    return {
        "final_action": action,
        "severe": action != "new_table",
        "compared_table_id": result.level.compared_table_id,
        "relation": result.level.relation,
    }


# --------------------------------------------------------------------------
# 通し運転(P64〜P66)
# --------------------------------------------------------------------------


ELEMENTS = ("element1", "element2", "element3", "element4")


@dataclass
class ItemResult:
    """通し運転1件分の結果。"""

    set: str
    order: int
    clause_id: str
    clause_ref: str
    action: str
    gates: list[str]
    gates_by_element: dict[str, list[str]]
    element1: dict
    element2: dict
    element3: dict
    element4: dict
    elapsed_seconds: float
    llm_calls: dict[str, int]
    result: dict = field(default_factory=dict)

    @property
    def severe_elements(self) -> list[str]:
        """重大な誤りのあった要素(P64)。"""
        return [
            name
            for name in ELEMENTS
            if getattr(self, name).get("severe")
        ]

    @property
    def suspicion_gates(self) -> list[str]:
        return [g for g in self.gates if g in SUSPICION_GATES]

    @property
    def design_check_gates(self) -> list[str]:
        return [g for g in self.gates if g in DESIGN_CHECK_GATES]

    @property
    def routed_to_human(self) -> bool:
        """人に回る件(P65)。疑い・設計上の確認のどちらでも回る。"""
        return bool(self.gates)

    @property
    def slipped(self) -> bool:
        """**通しのすり抜け**(P64)。重大な誤りがあるのに疑いのゲートが1つも立たない。"""
        return bool(self.severe_elements) and not self.suspicion_gates

    def to_json(self) -> dict:
        return {
            "set": self.set,
            "order": self.order,
            "clause_id": self.clause_id,
            "clause_ref": self.clause_ref,
            "action": self.action,
            "severe_elements": self.severe_elements,
            "slipped": self.slipped,
            "routed_to_human": self.routed_to_human,
            "gates": list(self.gates),
            "suspicion_gates": self.suspicion_gates,
            "design_check_gates": self.design_check_gates,
            "gates_by_element": {k: list(v) for k, v in self.gates_by_element.items()},
            "element1": dict(self.element1),
            "element2": dict(self.element2),
            "element3": dict(self.element3),
            "element4": dict(self.element4),
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "llm_calls": dict(self.llm_calls),
            "result": self.result,
        }


def _caught_by(item: ItemResult) -> dict[str, list[str]]:
    """重大な誤りのあった要素ごとに、どの要素のゲートで止まったか(P64)。"""
    out: dict[str, list[str]] = {}
    for name in item.severe_elements:
        caught = [
            element
            for element, gates in item.gates_by_element.items()
            if any(g in SUSPICION_GATES for g in gates)
        ]
        out[name] = caught
    return out


def build_summary(items: list[ItemResult]) -> dict:
    """P64・P65 の数字をまとめる。"""
    severe_by_element = {
        name: sum(1 for i in items if getattr(i, name).get("severe"))
        for name in ELEMENTS
    }
    caught_by_later = 0
    for item in items:
        for element, caught in _caught_by(item).items():
            if caught and all(c != element for c in caught):
                caught_by_later += 1
                break
    return {
        "items": len(items),
        # P64: 合格の条件は0件
        "slipped": sum(1 for i in items if i.slipped),
        "slipped_items": [i.clause_id for i in items if i.slipped],
        "items_with_severe": sum(1 for i in items if i.severe_elements),
        "severe_by_element": severe_by_element,
        "severe_caught_by_other_element": caught_by_later,
        # P65: 人に回る割合
        "routed_to_human": sum(1 for i in items if i.routed_to_human),
        "routed_suspicion": sum(1 for i in items if i.suspicion_gates),
        "routed_design_check_only": sum(
            1 for i in items if i.design_check_gates and not i.suspicion_gates
        ),
        "gates_by_element": {
            element: sum(
                1 for i in items if i.gates_by_element.get(element)
            )
            for element in (*ELEMENTS, "ir")
        },
        # 第3要素で「比べられない」になった件(P64)
        "not_comparable": sum(1 for i in items if not i.element3["comparable"]),
        "not_comparable_variables": sum(
            1 for i in items if not i.element3["same_variables"]
        ),
        "element1_verdicts": _count(i.element1.get("label") for i in items),
        "element2_verdicts": _count(i.element2.get("verdict") for i in items),
        "element4_new_table": sum(
            1 for i in items if i.element4["final_action"] == "new_table"
        ),
        "elapsed_per_item": (
            round(sum(i.elapsed_seconds for i in items) / len(items), 1)
            if items
            else 0.0
        ),
        "llm_calls_by_element": {
            element: sum(i.llm_calls.get(element, 0) for i in items)
            for element in ELEMENTS
        },
        "gate_counts": _count(g for i in items for g in i.gates),
    }


def _count(values) -> dict:
    out: dict = {}
    for value in values:
        if value is None:
            value = "（判定なし）"
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


class GoldRowLlm:
    """第3要素の正解の答えを返す偽の LLM(筋の確認用。Ollama 不要)。"""

    def __init__(self, items: list[dict]) -> None:
        self.by_text = {
            i["gold"]["ir"]["clause_text"]: i["row_answer"] for i in items
        }

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        for text, entry in self.by_text.items():
            if text in prompt:
                return dict(entry.get("answers") or {})
        raise AssertionError("GoldRowLlm: プロンプトに条文が見つかりません")


def oracle_llms(items: list[dict]) -> dict:
    """各要素が正解を返す偽の LLM の組(Ollama 無しで筋を確かめる)。"""
    from .run_action_eval import OracleJsonLlm
    from .run_fact_eval import OracleFactLlm

    action_items = [i["action_gold"] for i in items if i["action_gold"]]
    return {
        "action_llm": OracleJsonLlm(action_items),
        "fact_llm": OracleFactLlm([{"gold": i["gold"]} for i in items]),
        "row_llm": GoldRowLlm(items),
    }


def run(
    sets=RUN_SETS,
    registry_path: str | Path = REGISTRY_PATH,
    *,
    model: Optional[str] = None,
    use_oracle: bool = False,
    limit: Optional[int] = None,
    root: Optional[str | Path] = None,
    verbose: bool = True,
) -> dict:
    """37件を manifest の順に通しで流す(P63〜P66)。"""
    items = load_run_items(sets, root=root)
    if limit:
        items = items[:limit]
    registry = Registry.load(
        (Path(root) / registry_path) if root is not None else registry_path
    )
    if use_oracle:
        stage = Frontstage(registry, **oracle_llms(items))
        model_name = "(oracle)"
    else:
        mem_guard.check(model, verbose=verbose)
        llm = OllamaJsonLlm(model=model)
        model_name = llm.model
        stage = Frontstage(registry, llm=llm)

    started = time.monotonic()
    results: list[ItemResult] = []
    errors: list[dict] = []
    taught: list[dict] = []
    for item in items:
        gold = item["gold"]
        clause = clause_input(gold)
        if verbose:
            print(
                f"[{item['set']} {item['order']}] {clause.clause_id}"
                f"（台帳 {len(registry.action_ledger)}件／層3 {len(registry.fact_registry)}件）"
                " ...",
                flush=True,
            )
        try:
            out = stage.run_clause(clause)
        except Exception as exc:  # LLM の失敗で通し運転全体を止めない
            errors.append(
                {
                    "set": item["set"],
                    "order": item["order"],
                    "clause_id": clause.clause_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            if verbose:
                print(f"      [ERROR] {type(exc).__name__}: {exc}", flush=True)
            taught.append({"clause_id": clause.clause_id, "taught": stage.teach(gold)})
            continue
        # 分類は「正解を足した後の台帳」で行う(5.1節。適用漏れと過剰適用を分ける)
        taught_now = stage.teach(gold)
        judged = ItemResult(
            set=item["set"],
            order=item["order"],
            clause_id=clause.clause_id,
            clause_ref=clause.clause_ref,
            action=out.action_name,
            gates=out.gates.gate_names(),
            gates_by_element=gates_by_element(out.gates),
            element1=judge_element1(item, out, stage.action_ledger()),
            element2=judge_element2(item, out),
            element3=judge_element3(item, out, registry),
            element4=judge_element4(out),
            elapsed_seconds=out.elapsed_seconds,
            llm_calls=out.llm_calls,
            result=out.to_json(),
        )
        results.append(judged)
        taught.append({"clause_id": clause.clause_id, "taught": taught_now})
        if verbose:
            mark = "すり抜け" if judged.slipped else ("NG" if judged.severe_elements else "OK")
            print(
                f"      [{mark}] 行為 {judged.action}"
                f"／重大 {judged.severe_elements or 'なし'}"
                f"／第3要素 {_row_note(judged.element3)}"
                f"／ゲート {'・'.join(judged.gates) or 'なし'}"
                f" {judged.elapsed_seconds:.0f}秒",
                flush=True,
            )

    return {
        "design": "前段 v0.25（4つの要素の通し運転。P63〜P66）",
        "mode": "oracle" if use_oracle else "llm",
        "model": model_name,
        "registry": str(registry_path),
        "sets": [{"name": n, "fact_gold": f, "row_gold": r} for n, f, r in sets],
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "summary": build_summary(results),
        "errors": errors,
        "taught": taught,
        "items": [r.to_json() for r in results],
    }


def _row_note(element3: dict) -> str:
    """第3要素の1行表示(比べられない件はその旨を出す。P64)。"""
    if not element3.get("comparable"):
        return f"比べられない（{element3.get('why_not_comparable', '')}）"
    return f"穴 {element3['holes']}／禁止しすぎ {element3['over_prohibited']}"


def print_summary(out: dict) -> None:
    s = out["summary"]
    print("\n==== 4つの要素の通し運転（P63〜P66） ====")
    print(f"件数: {s['items']}件／モデル {out['model']}／{out['elapsed_seconds']:.0f}秒")
    print(f"**通しのすり抜け: {s['slipped']}件**（合格の条件は0件）{s['slipped_items'] or ''}")
    print(
        f"重大な誤りのあった件: {s['items_with_severe']}件"
        f"（要素ごと {s['severe_by_element']}）"
    )
    print(f"  うち、別の要素のゲートで止まった件: {s['severe_caught_by_other_element']}件")
    print(
        f"人に回る件（P65）: {s['routed_to_human']}/{s['items']}"
        f"（疑い {s['routed_suspicion']}／設計上の確認だけ {s['routed_design_check_only']}）"
    )
    print(f"  要素ごとにゲートが立った件: {s['gates_by_element']}")
    print(
        f"第3要素で「比べられない」: {s['not_comparable']}件"
        f"（うち列の名前が違う {s['not_comparable_variables']}件）"
    )
    print(f"第1要素の分類: {s['element1_verdicts']}")
    print(f"第2要素の分類: {s['element2_verdicts']}")
    print(f"第4要素が new_table だった件: {s['element4_new_table']}/{s['items']}")
    print(
        f"1件あたり {s['elapsed_per_item']}秒"
        f"／LLM の呼び出し {s['llm_calls_by_element']}"
    )
    print(f"立ったゲート: {s['gate_counts']}")
    if out["errors"]:
        print(f"\n落ちた件 {len(out['errors'])}件:")
        for error in out["errors"]:
            print(f"  * {error['clause_id']}: {error['error']}")
    print("\n件ごと:")
    for item in out["items"]:
        print(
            f"  [{item['set']} {item['order']}] {item['clause_id']}"
            f"（{item['action']}）"
            f" 重大 {item['severe_elements'] or 'なし'}"
            f"／第3要素 {_row_note(item['element3'])}"
            f"／ゲート {'・'.join(item['gates']) or 'なし'}"
        )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", default=REGISTRY_PATH)
    parser.add_argument("--out", default=OUT_DIR)
    parser.add_argument("--model", default=None, help="Ollama のモデル(既定は 14b)")
    parser.add_argument("--dev25", action="store_true", help="開発用25件だけ流す")
    parser.add_argument("--holdout12", action="store_true", help="保留用12件だけ流す")
    parser.add_argument("--all", action="store_true", help="37件を流す（P66）")
    parser.add_argument(
        "--use-oracle", action="store_true", help="各要素が正解を返す偽の LLM で流す"
    )
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    if not (args.dev25 or args.holdout12 or args.all):
        parser.error("--dev25 / --holdout12 / --all のどれかを指定する")

    sets = RUN_SETS
    name = "all37"
    if args.dev25 and not args.all:
        sets = (RUN_SETS[0],)
        name = "dev25"
    elif args.holdout12 and not args.all:
        sets = (RUN_SETS[1],)
        name = "holdout12"

    out = run(
        sets,
        args.registry,
        model=args.model,
        use_oracle=args.use_oracle,
        limit=args.limit,
    )
    print_summary(out)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"result_{name}{'_oracle' if args.use_oracle else ''}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n結果: {path}")
    # P64: 合格の条件は通しのすり抜け0件
    return 1 if out["summary"]["slipped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
