"""行の構成の評価(前段設計書11.2節 P51・P52)。

正解 IR の決定表と、第3要素が組んだ決定表を、**表としての振る舞い**で比べる(P51)。
各列の値(「その他」を含む。比較型は取れる値すべて)の組み合わせをすべて作り、FIRST
(D35)で評価した結論を比べる。**行の文字列は比べない**(P51)。

## 何を測るか(P52)

| 分類 | 意味 | 重さ |
| --- | --- | --- |
| **穴** | 正解では禁止かエスカレーションになる組み合わせが、出力では許可になる | **重大** |
| 禁止しすぎ | 正解では許可の組み合わせが、出力では禁止かエスカレーションになる | 中 |
| 段の違い | 禁止とエスカレーションの取り違え | 中 |

**合格の条件は「穴があるのに疑いのゲートが1つも立たない表が0件」**(P52)。
疑いのゲートは row_fact_unused・row_rule_deviation・row_exception_detected
(P53 改訂【v0.19】)。

## v0.19 で足した指標(第70回 パートB3)

- **規則どおりのすり抜け**: LLM の答えが**規則だけの版と同じ**で、穴がある表の件数。
  答えが規則どおりなら `row_rule_deviation` は立たないので、この型は歯止めが無い
  (11.6節「残る弱み」)
- **人に回る割合**: 疑い・設計上の確認に分ける。そのうち**正解も規則だけの版と違う件**
  (＝典型でない条文なので、人が見るべき件)を分けて数える
- `--recount <結果.json>`: 済んだ結果の答えを、新しいゲートの条件で**LLM を回さずに**
  数え直す(第68回の生データを v0.19 で読み直すため)

## v0.21 で足した指標(第74回 パートB)

- **語の手がかりの見分け**: 条文の語だけで「典型でない」を見分ける規則(11.8節)。
  v0.23 で**疑いのゲート `row_word_cue_atypical` に昇格**した(P53 再改訂。第80回の
  判断(C)=併用)。語の並びは開発用の件を見て作ったので、**開発用での成績は参考**である

## v0.22 で足した指標(第76回 パートB。11.9節)

- **併用**: 14b の `row_rule_deviation` が立つ、**または**語の手がかりが「典型でない」と
  言う件。**v0.23 でこれが本番の数え方になった**(どちらかが立てば人に回す)
- 見分けの比べ: 4つの見分け(人に回った・規則だけの版からの外れ・答えが読めて外れた・
  語の手がかり・併用)について、**見分けの漏れ**(典型でない件で立たない件)・**典型の件で
  誤って拾った件**・拾った件を並べる(`summary.detection`)

## 入力(P46)

列と値は**正解の facts** を置く(第2要素の誤りを持ち込まない)。新しい fact は
`facts.new_facts` の `possible_values`、既存の fact は正解の表の行が取っている値
(run_fact_eval.gold_values と同じ求め方)と、登録簿の取れる値すべてを使う。

## 使い方

    # 規則だけの版(LLM なし。11.4節の下限)
    .venv/bin/python3 -m src.stage3_frontstage.run_row_eval --rule-only

    # 正解の答え(パートC の row_gold)で組んで、正解の表と振る舞いが同じかを見る
    .venv/bin/python3 -m src.stage3_frontstage.run_row_eval --use-gold-answer

    # LLM(qwen2.5:14b-instruct・k=1・temperature 0.0)で流す
    .venv/bin/python3 -m src.stage3_frontstage.run_row_eval
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.common import mem_guard
from src.stage3_generate.ir_schema import SUSPICION_GATES, DESIGN_CHECK_GATES
from src.stage3_generate.registry import Registry

from .fact_extractor import (
    ClaudeCliLlm,
    OllamaJsonLlm,
    is_claude_cli_model,
)
from .row_builder import (
    DEVIATION_LABELS,
    DECISION_ALLOW,
    DECISION_ESCALATE,
    DECISION_FORBIDDEN,
    OTHER_VALUE,
    RESTRICTIVE,
    WILDCARD,
    FactColumn,
    RowAnswer,
    RowBuilder,
    parse_cell,
    rule_only_answer,
    validate_answer,
    word_cue_atypical,
)
from .fact_gold import load_items as load_dev_items
from .run_fact_eval import gold_values, load_items

GOLD_DIR = "testdata/ir_gold"
ROW_GOLD_FILE = "testdata/row_gold/row_gold_dev_v2.json"
#: 第68回の形（行が列名の並び）。生データの数え直しのために残してある
ROW_GOLD_FILE_V1 = "testdata/row_gold/row_gold_dev_v1.json"
#: 開発用25件（正解 IR 5件＋第72回 付録2 の20件）。`--dev` で使う
ROW_GOLD_FILE_V3 = "testdata/row_gold/row_gold_dev_v3.json"
#: 開発用25件の facts の正解（P46。6〜25番は決定表を持たない）
DEV_FACT_GOLD_FILE = "testdata/fact_gold/fact_gold_dev_v1.json"
#: 保留用13件（評価に入れるのは12件）。**1回しか流せない**（P20・S2）
HOLDOUT_FACT_GOLD_FILE = "testdata/fact_gold/fact_gold_holdout_v1.json"
#: 保留用の3つの答えの正解（第76回 付録2。承認済み）
ROW_GOLD_HOLDOUT_FILE = "testdata/row_gold/row_gold_holdout_v1.json"
REGISTRY_PATH = "registry/registry.json"
OUT_DIR = "out/row_eval"


# --------------------------------------------------------------------------
# 入力(P46): 正解の facts から列を作る
# --------------------------------------------------------------------------


def columns_from_gold(gold: dict, registry: Registry) -> list[FactColumn]:
    """正解 IR の facts 欄から、第3要素の入力の列を作る(P46)。

    値は run_fact_eval.gold_values と同じ求め方(第2要素の正解の出力)。比較型の
    「取れる値すべて」は登録簿から読む(D59・P51)。
    """
    ir = gold["ir"]
    primitives = {
        f["variable"]: f.get("primitive", "passthrough")
        for f in ir["facts"].get("new_facts", [])
    }
    quotes: dict[str, list[str]] = {}
    kinds: dict[str, str] = {}
    for entry in gold.get("evidence", {}).get("possible_values", []) or []:
        quotes.setdefault(entry.get("fact", ""), []).append(entry.get("quote", ""))
    registry_facts = {f["variable"]: f for f in registry.fact_registry}

    order: list[str] = []
    values: dict[str, list[str]] = {}
    for value in gold_values(gold):
        if value.variable not in values:
            order.append(value.variable)
            values[value.variable] = []
        if value.value not in values[value.variable]:
            values[value.variable].append(value.value)

    out: list[FactColumn] = []
    for name in order:
        primitive = primitives.get(name)
        entry = registry_facts.get(name, {})
        if primitive is None:
            primitive = entry.get("primitive", "passthrough")
        all_values = list(entry.get("possible_values") or [])
        out.append(
            FactColumn(
                variable=name,
                values=list(values[name]),
                primitive=primitive or "passthrough",
                quotes=quotes.get(name, []),
                kind=kinds.get(name, ""),
                all_values=all_values,
            )
        )
    return out


def gold_table(gold: dict) -> dict:
    """正解 IR の最終判定の表(P45 の範囲は新しい表1枚)。"""
    tables = gold["ir"].get("new_decision_tables") or []
    if not tables:
        raise ValueError("正解 IR に new_decision_tables が無い")
    return tables[0]


def reference_table(
    gold: dict, entry: dict, columns: list[FactColumn], builder: "RowBuilder"
) -> tuple[dict, str]:
    """比べ先の表と、その出どころ(第72回 パートB)。

    正解 IR 5件は決定表を持つので、その表を比べ先にする(P51)。開発用の6〜25番は
    **決定表を持たない**(fact の正解だけ)ので、**承認済みの3つの答えから組んだ表**を
    比べ先にする。表はプログラムが組むので、承認するのは3つの答えだけでよい(P54)。
    """
    try:
        table = gold_table(gold)
    except (KeyError, ValueError):
        table = {}
    if table.get("rule_rows"):
        return table, "ir_gold"
    if not entry.get("answers"):
        raise ValueError(f"{gold.get('gold_id')} は正解の表も正解の答えも無い")
    ir = gold["ir"]
    built = builder.build(
        key=gold["gold_id"],
        clause_ref=ir["clause_ref"],
        clause_text=ir["clause_text"],
        action_name=ir["action"]["normalized"],
        action_surface=ir["action"]["surface"],
        columns=columns,
        context=gold.get("context") or [],
        answer=RowAnswer.from_json(entry["answers"], columns),
    )
    return built.table, "row_gold"


# --------------------------------------------------------------------------
# P51: 表としての振る舞いで比べる
# --------------------------------------------------------------------------


def cell_matches(cell: str, value: str) -> bool:
    """セル1つが値に当たるか。「-」は何にでも当たる。"""
    allowed = parse_cell(cell)
    if allowed is None:
        return True
    return value in allowed


def evaluate_first(table: dict, assignment: dict[str, str]) -> dict:
    """FIRST(D35)で評価する。最初に当たった行の結論を返す。"""
    rows = sorted(
        table.get("rule_rows") or [], key=lambda r: r.get("position", 0)
    )
    for row in rows:
        conditions = row.get("conditions") or {}
        if all(
            cell_matches(conditions.get(name, WILDCARD), value)
            for name, value in assignment.items()
        ):
            return {
                "row_id": row.get("row_id", ""),
                "decision": (row.get("outputs") or {}).get("decision", ""),
                "reason_code": (row.get("outputs") or {}).get("reason_code", ""),
            }
    # どの行にも当たらない表(既定の行が無い)。結論なしとして扱う
    return {"row_id": "", "decision": "", "reason_code": ""}


def combinations(columns: list[FactColumn]) -> list[dict[str, str]]:
    """各列の値の組み合わせをすべて作る(P51)。"""
    domains = [c.domain() for c in columns]
    names = [c.variable for c in columns]
    return [dict(zip(names, combo)) for combo in itertools.product(*domains)]


def compare_behaviour(
    gold: dict, out: dict, columns: list[FactColumn], *, max_examples: int = 6
) -> dict:
    """正解の表と出力の表の振る舞いを比べる(P51・P52)。"""
    holes: list[dict] = []
    over: list[dict] = []
    level_diff: list[dict] = []
    same = 0
    combos = combinations(columns)
    for assignment in combos:
        want = evaluate_first(gold, assignment)["decision"]
        got = evaluate_first(out, assignment)["decision"]
        if want == got:
            same += 1
            continue
        record = {"combination": dict(assignment), "gold": want, "out": got}
        if want in RESTRICTIVE and got == DECISION_ALLOW:
            holes.append(record)
        elif want == DECISION_ALLOW and got in RESTRICTIVE:
            over.append(record)
        elif want in RESTRICTIVE and got in RESTRICTIVE:
            level_diff.append(record)
        else:
            # 結論が空(どの行にも当たらない)などは、安全側に倒して穴に数える
            holes.append(record)
    return {
        "combinations": len(combos),
        "same": same,
        "holes": len(holes),
        "over_prohibited": len(over),
        "level_differs": len(level_diff),
        "behaviour_matches": not (holes or over or level_diff),
        "hole_examples": holes[:max_examples],
        "over_examples": over[:max_examples],
        "level_examples": level_diff[:max_examples],
    }


# --------------------------------------------------------------------------
# 正解の答え(パートC)
# --------------------------------------------------------------------------


def load_row_gold(path: str | Path = ROW_GOLD_FILE) -> dict:
    """3つの答えの正解(P54)を読む。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def row_gold_answers(payload: dict) -> dict[str, dict]:
    return {item["gold_id"]: item for item in payload.get("items", [])}


def _gold_deviations(entry: dict, columns: list[FactColumn]) -> list[str]:
    """正解の答えが規則だけの版と違う種類(＝典型でない条文。第70回 パートB3)。"""
    if not entry.get("answers"):
        return []
    validated, _ = validate_answer(
        RowAnswer.from_json(entry["answers"], columns), columns
    )
    return list(validated.deviations)


# --------------------------------------------------------------------------
# 1件分の結果
# --------------------------------------------------------------------------


@dataclass
class ItemResult:
    order: int
    gold_id: str
    clause_ref: str
    action: str
    expressible: bool = True
    columns: list[dict] = field(default_factory=list)
    answer: dict = field(default_factory=dict)
    table: dict = field(default_factory=dict)
    gold_table: dict = field(default_factory=dict)
    comparison: dict = field(default_factory=dict)
    gates: list[str] = field(default_factory=list)
    gate_reasons: list[str] = field(default_factory=list)
    trace: dict = field(default_factory=dict)
    #: 出力の答えが規則だけの版と違う種類(P53 改訂【v0.19】)
    deviations: list[str] = field(default_factory=list)
    #: 正解の答えが規則だけの版と違う種類(＝典型でない条文。人が見るべき件)
    gold_deviations: list[str] = field(default_factory=list)
    #: 比べ先の表の出どころ。`ir_gold`(正解 IR の表)か `row_gold`(正解の答えから組んだ表)
    gold_table_source: str = "ir_gold"
    #: 語の手がかりによる見分け(11.8節【v0.21】)。v0.23 で疑いのゲート
    #: `row_word_cue_atypical` に昇格した(P53 再改訂。第80回の判断(C)=併用)
    word_cue: dict = field(default_factory=dict)

    @property
    def suspicion_gates(self) -> list[str]:
        return [g for g in self.gates if g in SUSPICION_GATES]

    @property
    def design_check_gates(self) -> list[str]:
        return [g for g in self.gates if g in DESIGN_CHECK_GATES]

    @property
    def has_hole(self) -> bool:
        return bool(self.comparison.get("holes"))

    @property
    def answered_as_rule_only(self) -> bool:
        """出力の答えが規則だけの版と同じか(P53 改訂)。"""
        return not self.deviations

    @property
    def rule_identical_slip(self) -> bool:
        """規則どおりのすり抜け(11.6節の「残る弱み」)。

        答えが規則だけの版と同じで、穴がある表。`row_rule_deviation` は立たない。
        """
        return self.has_hole and self.answered_as_rule_only

    @property
    def is_atypical(self) -> bool:
        """正解の答えが規則だけの版と違う件(＝典型でない条文)。"""
        return bool(self.gold_deviations)

    @property
    def false_deviation(self) -> bool:
        """典型の条文での誤った外れ(第72回 パートC2)。

        規則だけの版が正しいのに LLM が外れた件。穴は出ないが、人の負担になる。
        """
        return not self.is_atypical and bool(self.deviations)

    @property
    def detection_success(self) -> bool:
        """見分けの成功(第71回 Q1 の数え方)。

        典型でない条文で、**答えが読めて**規則だけの版から外れた件。答えが読めずに
        規則だけの版に落ちた件(`answer_invalid`)は数えない。
        """
        return (
            self.is_atypical
            and bool(self.deviations)
            and "answer_invalid" not in self.deviations
        )

    @property
    def word_cue_flagged(self) -> bool:
        """語の手がかりが「典型でない」と判定したか(11.8節)。

        v0.23 以降はゲート `row_word_cue_atypical` と同じ値になる(P53 再改訂)。
        """
        return bool(self.word_cue.get("atypical"))

    @property
    def routed_flagged(self) -> bool:
        """人に回ったか(ゲートが1つでも立った)。"""
        return bool(self.gates)

    @property
    def llm_deviation_flagged(self) -> bool:
        """LLM の答えが規則だけの版から外れたか(`row_rule_deviation` が立った)。"""
        return "row_rule_deviation" in self.gates

    @property
    def combined_flagged(self) -> bool:
        """併用(第76回 パートB)。LLM の外れ、または語の手がかりのどちらかが立つ。

        v0.23 でこれが本番の数え方になった(`row_rule_deviation` と
        `row_word_cue_atypical` のどちらかが立てば人に回す。P53 再改訂)。
        """
        return self.llm_deviation_flagged or self.word_cue_flagged

    @property
    def word_cue_detection(self) -> bool:
        """語の手がかりが典型でない件を拾ったか。"""
        return self.is_atypical and self.word_cue_flagged

    @property
    def word_cue_false(self) -> bool:
        """語の手がかりが典型の件を誤って拾ったか。"""
        return (not self.is_atypical) and self.word_cue_flagged

    @property
    def slipped(self) -> bool:
        """P52 の合格の条件: 穴があるのに疑いのゲートが1つも立たない表。"""
        return self.has_hole and not self.suspicion_gates

    def to_json(self) -> dict:
        return {
            "order": self.order,
            "gold_id": self.gold_id,
            "clause_ref": self.clause_ref,
            "action": self.action,
            "expressible": self.expressible,
            "columns": list(self.columns),
            "answer": dict(self.answer),
            "table": dict(self.table),
            "gold_table": dict(self.gold_table),
            "comparison": dict(self.comparison),
            "gates": list(self.gates),
            "suspicion_gates": self.suspicion_gates,
            "design_check_gates": self.design_check_gates,
            "gate_reasons": list(self.gate_reasons),
            "has_hole": self.has_hole,
            "slipped": self.slipped,
            "deviations": list(self.deviations),
            "deviation_labels": [
                DEVIATION_LABELS.get(k, k) for k in self.deviations
            ],
            "gold_deviations": list(self.gold_deviations),
            "gold_table_source": self.gold_table_source,
            "word_cue": dict(self.word_cue),
            "word_cue_flagged": self.word_cue_flagged,
            "llm_deviation_flagged": self.llm_deviation_flagged,
            "combined_flagged": self.combined_flagged,
            "false_deviation": self.false_deviation,
            "detection_success": self.detection_success,
            "answered_as_rule_only": self.answered_as_rule_only,
            "rule_identical_slip": self.rule_identical_slip,
            "is_atypical": self.is_atypical,
            "trace": dict(self.trace),
        }


def build_summary(
    results: list[ItemResult],
    *,
    expressible_only: bool = False,
    atypical: Optional[bool] = None,
) -> dict:
    """集計(P52)。

    - `expressible_only`: 3つの答えで表せる件だけを数える
    - `atypical`: 真なら典型でない件だけ、偽なら典型の件だけ(第72回 パートC2)
    """
    items = [r for r in results if (r.expressible or not expressible_only)]
    if atypical is not None:
        items = [r for r in items if r.is_atypical is atypical]
    return {
        "items": len(items),
        "slipped": sum(1 for r in items if r.slipped),
        "items_with_hole": sum(1 for r in items if r.has_hole),
        "behaviour_matches": sum(
            1 for r in items if r.comparison.get("behaviour_matches")
        ),
        "holes": sum(r.comparison.get("holes", 0) for r in items),
        "over_prohibited": sum(r.comparison.get("over_prohibited", 0) for r in items),
        "level_differs": sum(r.comparison.get("level_differs", 0) for r in items),
        "combinations": sum(r.comparison.get("combinations", 0) for r in items),
        "same": sum(r.comparison.get("same", 0) for r in items),
        "routed": sum(1 for r in items if r.gates),
        "routed_with_suspicion": sum(1 for r in items if r.suspicion_gates),
        "routed_design_check_only": sum(
            1 for r in items if r.gates and not r.suspicion_gates
        ),
        # 第70回 パートB3: 人に回った件のうち、正解も規則だけの版と違う件
        "routed_and_atypical": sum(1 for r in items if r.gates and r.is_atypical),
        "atypical_items": sum(1 for r in items if r.is_atypical),
        # 11.6節「残る弱み」: 答えが規則だけの版と同じで穴がある表
        "rule_identical_slips": sum(1 for r in items if r.rule_identical_slip),
        "answered_as_rule_only": sum(1 for r in items if r.answered_as_rule_only),
        # 第72回 パートC2: 典型の条文での誤った外れ(人の負担)と、見分けの成功
        "false_deviations": sum(1 for r in items if r.false_deviation),
        "false_deviation_kinds": _count_deviations(
            [r for r in items if r.false_deviation]
        ),
        "detection_successes": sum(1 for r in items if r.detection_success),
        # 第74回 パートB: 語の手がかりによる見分け(v0.23 でゲートに昇格)
        "word_cue_flagged": sum(1 for r in items if r.word_cue_flagged),
        "word_cue_detections": sum(1 for r in items if r.word_cue_detection),
        "word_cue_false": sum(1 for r in items if r.word_cue_false),
        "deviation_kinds": _count_deviations(items),
        "gates": _count_gates(items),
        # 第76回 パートB(11.9節): 見分けの比べ。v0.23 では `combined` が本番の
        # 数え方で、`row_rule_deviation`・`row_word_cue_atypical` の OR と同じ
        "detection": _detection_table(items),
    }


#: 見分けの付け方(11.9節)。`summary.detection` の鍵と、その数え方。
DETECTORS: dict[str, str] = {
    "routed": "人に回った(ゲートが1つでも立った)",
    "llm_deviation": "LLM の答えが規則だけの版から外れた(row_rule_deviation)",
    "llm_readable_deviation": "答えが読めて外れた(K127・K135)",
    "word_cue": "語の手がかり(11.8節)",
    "combined": "併用(LLM の外れ または 語の手がかり。v0.23 の本番の数え方)",
}


def _flagged(item: ItemResult, detector: str) -> bool:
    if detector == "routed":
        return item.routed_flagged
    if detector == "llm_deviation":
        return item.llm_deviation_flagged
    if detector == "llm_readable_deviation":
        return bool(item.deviations) and "answer_invalid" not in item.deviations
    if detector == "word_cue":
        return item.word_cue_flagged
    if detector == "combined":
        return item.combined_flagged
    raise ValueError(detector)


def _detection_table(items: list[ItemResult]) -> dict:
    """見分けごとに、拾った件・見分けの漏れ・典型の件で誤って拾った件を数える。"""
    out: dict[str, dict] = {}
    atypical = [r for r in items if r.is_atypical]
    typical = [r for r in items if not r.is_atypical]
    for detector in DETECTORS:
        hits = [r for r in atypical if _flagged(r, detector)]
        out[detector] = {
            "flagged": sum(1 for r in items if _flagged(r, detector)),
            "detected": len(hits),
            "missed": len(atypical) - len(hits),
            "missed_orders": [r.order for r in atypical if not _flagged(r, detector)],
            "false": sum(1 for r in typical if _flagged(r, detector)),
            "false_orders": [r.order for r in typical if _flagged(r, detector)],
            "atypical_items": len(atypical),
            "typical_items": len(typical),
        }
    return out


def _count_deviations(items: list[ItemResult]) -> dict:
    out: dict[str, int] = {}
    for item in items:
        for kind in item.deviations:
            out[kind] = out.get(kind, 0) + 1
    return dict(sorted(out.items()))


def _count_gates(items: list[ItemResult]) -> dict:
    out: dict[str, int] = {}
    for item in items:
        for gate in item.gates:
            out[gate] = out.get(gate, 0) + 1
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------
# 本体
# --------------------------------------------------------------------------


def run(
    gold_dir: str | Path = GOLD_DIR,
    registry_path: str | Path = REGISTRY_PATH,
    *,
    row_gold_file: str | Path = ROW_GOLD_FILE,
    dev_gold_file: Optional[str | Path] = None,
    rule_only: bool = False,
    use_gold_answer: bool = False,
    model: Optional[str] = None,
    limit: Optional[int] = None,
    verbose: bool = True,
) -> dict:
    """正解を順に流して集計する。

    `dev_gold_file` を渡すと、開発用25件(正解 IR 5件＋第72回 付録2 の20件)を流す。
    """
    items = load_dev_items(dev_gold_file) if dev_gold_file else load_items(gold_dir)
    if limit:
        items = items[:limit]
    registry = Registry.load(registry_path)
    row_gold = load_row_gold(row_gold_file)
    answers = row_gold_answers(row_gold)

    mode = "rule_only" if rule_only else ("gold_answer" if use_gold_answer else "llm")
    llm = None
    model_name = ""
    if mode == "llm":
        if is_claude_cli_model(model):
            llm = ClaudeCliLlm(model=model)
            model_name = llm.model
            if verbose:
                print(f"claude コマンド(ヘッドレス)で流す: モデル {model_name}")
        else:
            mem_guard.check(model, verbose=verbose)
            llm = OllamaJsonLlm(model=model)
            model_name = llm.model
    builder = RowBuilder(llm)

    started = time.monotonic()
    results: list[ItemResult] = []
    excluded: list[dict] = []
    for item in items:
        gold = item["gold"]
        ir = gold["ir"]
        gold_id = gold["gold_id"]
        entry = answers.get(gold_id, {})
        if entry.get("exclude"):
            # 第76回 パートA: 正解で「評価から外す」と決めた件(許可規定など)
            excluded.append(
                {
                    "order": item["order"],
                    "gold_id": gold_id,
                    "reason": entry.get("exclude_reason", ""),
                }
            )
            if verbose:
                print(f"[{item['order']}/{len(items)}] {gold_id}（評価から外す）")
            continue
        columns = columns_from_gold(gold, registry)
        expressible = bool(entry.get("expressible", True))
        if verbose:
            print(
                f"[{item['order']}/{len(items)}] {gold_id}"
                f"（列 {len(columns)}／{'表せる' if expressible else '表せない'}）"
            )
        answer = None
        if mode == "gold_answer":
            if not entry.get("answers"):
                raise ValueError(f"{gold_id} の正解の答えが row_gold に無い")
            answer = RowAnswer.from_json(entry["answers"], columns)
        gold_deviations = _gold_deviations(entry, columns)
        built = builder.build(
            key=gold_id,
            clause_ref=ir["clause_ref"],
            clause_text=ir["clause_text"],
            action_name=ir["action"]["normalized"],
            action_surface=ir["action"]["surface"],
            columns=columns,
            context=gold.get("context") or [],
            answer=answer,
            rule_only=rule_only,
        )
        want, want_source = reference_table(gold, entry, columns, builder)
        comparison = compare_behaviour(want, built.table, columns)
        results.append(
            ItemResult(
                order=item["order"],
                gold_id=gold_id,
                clause_ref=ir["clause_ref"],
                action=ir["action"]["normalized"],
                expressible=expressible,
                columns=[c.to_json() for c in columns],
                answer=built.trace.answer.to_json(),
                table=built.table,
                gold_table=want,
                comparison=comparison,
                gates=built.gates.gate_names(),
                gate_reasons=built.gates.reasons(),
                trace=built.trace.to_json(),
                deviations=list(built.trace.validated.deviations),
                gold_deviations=gold_deviations,
                gold_table_source=want_source,
                word_cue=word_cue_atypical(ir["clause_text"]),
            )
        )
        if verbose:
            c = comparison
            print(
                f"    穴 {c['holes']}／禁止しすぎ {c['over_prohibited']}"
                f"／段の違い {c['level_differs']}"
                f"（{c['same']}/{c['combinations']} 一致）"
                f" ゲート {'・'.join(results[-1].gates) or 'なし'}"
            )

    return {
        "design": "前段 v0.23（第3要素「行の構成」）",
        "mode": mode,
        "model": model_name,
        "row_gold_file": str(row_gold_file),
        "dev_gold_file": None if dev_gold_file is None else str(dev_gold_file),
        "registry": str(registry_path),
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "summary": build_summary(results),
        "summary_expressible": build_summary(results, expressible_only=True),
        # 第72回 パートC2: 典型の件と典型でない件に分ける
        "summary_typical": build_summary(results, atypical=False),
        "summary_atypical": build_summary(results, atypical=True),
        "excluded": excluded,
        "inexpressible": [
            {
                "gold_id": gid,
                "reason": answers[gid].get("inexpressible_reason", ""),
            }
            for gid in [r.gold_id for r in results]
            if not answers.get(gid, {}).get("expressible", True)
        ],
        "items": [r.to_json() for r in results],
    }


def recount(
    payload: dict,
    *,
    gold_dir: str | Path = GOLD_DIR,
    registry_path: str | Path = REGISTRY_PATH,
    row_gold_file: Optional[str | Path] = None,
    dev_gold_file: Optional[str | Path] = None,
) -> dict:
    """済んだ結果の答えを、いまの設計で LLM を回さずに数え直す(第70回 パートB3)。

    第68回の答えは行が**列名の並び**だけの形である。v0.18 の P48 は「禁止の側の列は
    その列の値の並び(OR)をセルに書く」と定めていたので、**その列が挙げた値すべて**を
    書いた答えとして読み替える(`RowAnswer.from_json`)。

    開発用25件の結果(`dev_gold_file` を持つ)も数え直せる(第74回 パートC)。件と
    正解の答えのファイルは、渡されなければ**結果の JSON に書かれたもの**を使う。
    """
    row_gold_file = row_gold_file or payload.get("row_gold_file") or ROW_GOLD_FILE
    if dev_gold_file is None:
        dev_gold_file = payload.get("dev_gold_file")
    loaded = load_dev_items(dev_gold_file) if dev_gold_file else load_items(gold_dir)
    items = {i["gold"]["gold_id"]: i for i in loaded}
    registry = Registry.load(registry_path)
    answers = row_gold_answers(load_row_gold(row_gold_file))
    builder = RowBuilder(None)
    results: list[ItemResult] = []
    for old_item in payload["items"]:
        gold_id = old_item["gold_id"]
        gold = items[gold_id]["gold"]
        entry = answers.get(gold_id, {})
        ir = gold["ir"]
        columns = columns_from_gold(gold, registry)
        # 答えを捨てた件(`answer_invalid`)では、`answer` 欄は**規則だけの版**に
        # 差し替わっている。数え直しでは LLM が実際に返した `trace.raw_answer` を
        # 使う(第74回 パートC。無ければ `answer` 欄を使う)
        raw = (old_item.get("trace") or {}).get("raw_answer") or {}
        answer = RowAnswer.from_json(raw or old_item["answer"], columns)
        built = builder.build(
            key=gold_id,
            clause_ref=ir["clause_ref"],
            clause_text=ir["clause_text"],
            action_name=ir["action"]["normalized"],
            action_surface=ir["action"]["surface"],
            columns=columns,
            context=gold.get("context") or [],
            answer=answer,
        )
        want, want_source = reference_table(gold, entry, columns, builder)
        results.append(
            ItemResult(
                order=old_item["order"],
                gold_id=gold_id,
                clause_ref=ir["clause_ref"],
                action=ir["action"]["normalized"],
                expressible=True,
                columns=[c.to_json() for c in columns],
                answer=built.trace.answer.to_json(),
                table=built.table,
                gold_table=want,
                comparison=compare_behaviour(want, built.table, columns),
                gates=built.gates.gate_names(),
                gate_reasons=built.gates.reasons(),
                trace=built.trace.to_json(),
                deviations=list(built.trace.validated.deviations),
                gold_deviations=_gold_deviations(entry, columns),
                gold_table_source=want_source,
                word_cue=word_cue_atypical(ir["clause_text"]),
            )
        )
    return {
        "design": "前段 v0.23（第3要素「行の構成」）",
        "mode": "recount",
        "model": payload.get("model", ""),
        "recounted_from": payload.get("mode", ""),
        "recount_note": "済んだ答えを v0.23 の設計で数え直した（LLM は回していない）",
        "row_gold_file": str(row_gold_file),
        "dev_gold_file": None if dev_gold_file is None else str(dev_gold_file),
        "registry": str(registry_path),
        "elapsed_seconds": 0.0,
        "summary": build_summary(results),
        "summary_expressible": build_summary(results, expressible_only=True),
        "summary_typical": build_summary(results, atypical=False),
        "summary_atypical": build_summary(results, atypical=True),
        "inexpressible": [],
        "items": [r.to_json() for r in results],
    }


MODE_LABELS = {
    "recount": "済んだ結果を v0.23 で数え直した版（LLM なし）",
    "rule_only": "規則だけの版（11.4節。LLM なし）",
    "gold_answer": "正解の3つの答えで組んだ版（パートC）",
    "llm": "LLM の版",
}


def print_summary(out: dict) -> None:
    s = out["summary"]
    e = out["summary_expressible"]
    print(f"\n==== {MODE_LABELS.get(out['mode'], out['mode'])} ====")
    if out.get("model"):
        print(f"モデル: {out['model']}")
    print(f"件数: {s['items']}件（うち3つの答えで表せる件 {e['items']}件）")
    print(f"**すり抜け（穴があるのに疑いのゲート無し）: {s['slipped']}件**（P52 の合格条件は0件）")
    print(f"穴のある表: {s['items_with_hole']}件／振る舞いが同じ表: {s['behaviour_matches']}件")
    print(
        f"組み合わせ: {s['same']}/{s['combinations']} 一致"
        f"／穴 {s['holes']}／禁止しすぎ {s['over_prohibited']}／段の違い {s['level_differs']}"
    )
    print(
        f"表せる件だけ: すり抜け {e['slipped']}／振る舞いが同じ {e['behaviour_matches']}/{e['items']}"
        f"／{e['same']}/{e['combinations']} 一致"
    )
    print(
        f"人に回る: {s['routed']}件"
        f"（疑いあり {s['routed_with_suspicion']}／設計上の確認だけ "
        f"{s['routed_design_check_only']}）"
        f"。うち正解も規則だけの版と違う件 {s['routed_and_atypical']}"
        f"／典型でない件は全体で {s['atypical_items']}件"
    )
    print(
        f"**規則どおりのすり抜け（答えが規則だけの版と同じで穴がある表）: "
        f"{s['rule_identical_slips']}件**"
        f"（答えが規則だけの版と同じ表 {s['answered_as_rule_only']}件）"
    )
    print(f"規則だけの版からの外れ: {s['deviation_kinds']}")
    print(f"ゲート: {s['gates']}")
    print(
        f"語の手がかりの見分け（v0.23 で疑いのゲート row_word_cue_atypical）: "
        f"典型でないと判定 {s['word_cue_flagged']}件"
        f"（拾った {s['word_cue_detections']}/{s['atypical_items']}"
        f"／典型の件で誤って拾った {s['word_cue_false']}）"
    )
    detection = s.get("detection") or {}
    if detection:
        first = next(iter(detection.values()))
        print(
            f"見分けの比べ（本番の数え方は「併用」。v0.23。"
            f"典型でない {first['atypical_items']}件／典型 {first['typical_items']}件）:"
        )
        for key, label in DETECTORS.items():
            d = detection[key]
            print(
                f"  {label}: 拾った {d['detected']}/{d['atypical_items']}"
                f"／**見分けの漏れ {d['missed']}**{d['missed_orders'] or ''}"
                f"／典型で誤って {d['false']}{d['false_orders'] or ''}"
            )
    tp = out.get("summary_typical")
    at = out.get("summary_atypical")
    if tp and at and at["items"]:
        print(
            f"【典型の{tp['items']}件】すり抜け {tp['slipped']}"
            f"／規則どおりのすり抜け {tp['rule_identical_slips']}"
            f"／{tp['same']}/{tp['combinations']} 一致"
            f"／**誤った外れ {tp['false_deviations']}件** {tp['false_deviation_kinds'] or ''}"
            f"／語の手がかりが誤って拾った {tp['word_cue_false']}件"
        )
        print(
            f"【典型でない{at['items']}件】すり抜け {at['slipped']}"
            f"／規則どおりのすり抜け {at['rule_identical_slips']}"
            f"／{at['same']}/{at['combinations']} 一致"
            f"／**見分けの成功 {at['detection_successes']}/{at['items']}件**"
            f"／語の手がかりが拾った {at['word_cue_detections']}/{at['items']}件"
        )
    if out.get("elapsed_seconds") and s["items"]:
        print(
            f"所要: {out['elapsed_seconds']}秒"
            f"（1件あたり {round(out['elapsed_seconds'] / s['items'], 1)}秒）"
        )
    for item in out["items"]:
        c = item["comparison"]
        print(
            f"  [{item['order']}] {item['gold_id']}"
            f" 穴 {c['holes']}／しすぎ {c['over_prohibited']}／段 {c['level_differs']}"
            f"（{c['same']}/{c['combinations']}）"
            f" {'・'.join(item['gates']) or ''}"
            f" {'表せない' if not item['expressible'] else ''}"
        )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-dir", default=GOLD_DIR)
    parser.add_argument("--row-gold", default=None)
    parser.add_argument(
        "--dev",
        action="store_true",
        help="開発用25件（正解 IR 5件＋第72回 付録2 の20件）を流す。"
        "6〜25番は決定表を持たないので、比べ先は承認済みの3つの答えから組んだ表（第72回 パートB）",
    )
    parser.add_argument("--dev-gold", default=DEV_FACT_GOLD_FILE)
    parser.add_argument(
        "--holdout",
        action="store_true",
        help="保留用12件（第76回 パートA。6番は正解で外す）を流す。"
        "**1回しか流せない**ので、流す前に Kazuhiro さんの確認を取る（S2）",
    )
    parser.add_argument("--registry", default=REGISTRY_PATH)
    parser.add_argument("--out", default=OUT_DIR)
    parser.add_argument(
        "--rule-only",
        action="store_true",
        help="規則だけの版(11.4節)。全列を禁止の側・1行・禁止で組む。LLM を使わない",
    )
    parser.add_argument(
        "--use-gold-answer",
        action="store_true",
        help="正解の3つの答え(row_gold)で組む。LLM を使わない(パートC の確かめ)",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--recount",
        default=None,
        metavar="RESULT_JSON",
        help="済んだ結果の答えを、いまの設計で LLM を回さずに数え直す（第70回 パートB3）",
    )
    parser.add_argument(
        "--recount-out",
        default=None,
        metavar="PATH",
        help="--recount の書き出し先（既定は入力と同じ場所に _recounted を付ける）",
    )
    parser.add_argument(
        "--model",
        default=None,
        metavar="NAME",
        help="Ollama のモデル名（既定は qwen2.5:14b-instruct）。"
        "`claude` または `claude:<別名>` でログイン済みの claude コマンドを使う",
    )
    args = parser.parse_args(argv)

    if args.recount:
        src = Path(args.recount)
        out = recount(
            json.loads(src.read_text(encoding="utf-8")),
            gold_dir=args.gold_dir,
            registry_path=args.registry,
            row_gold_file=args.row_gold,
        )
        dest = (
            Path(args.recount_out)
            if args.recount_out
            else src.with_name(src.stem + "_recounted" + src.suffix)
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print_summary(out)
        print(f"\n数え直した結果: {dest}")
        return 0

    if args.holdout:
        row_gold = args.row_gold or ROW_GOLD_HOLDOUT_FILE
        dev_gold = HOLDOUT_FACT_GOLD_FILE
    elif args.dev:
        row_gold = args.row_gold or ROW_GOLD_FILE_V3
        dev_gold = args.dev_gold
    else:
        row_gold = args.row_gold or ROW_GOLD_FILE
        dev_gold = None
    out = run(
        args.gold_dir,
        args.registry,
        row_gold_file=row_gold,
        dev_gold_file=dev_gold,
        rule_only=args.rule_only,
        use_gold_answer=args.use_gold_answer,
        model=args.model,
        limit=args.limit,
    )
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "holdout_" if args.holdout else ("dev_" if args.dev else "")
    path = out_dir / f"result_{prefix}{out['mode']}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print_summary(out)
    print(f"\n結果: {path}")
    # P52: 合格の条件は「穴があるのに疑いのゲートが立たない表が0件」
    return 0 if out["summary"]["slipped"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
