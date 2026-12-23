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
from .row_builder import (
    DECISION_ALLOW,
    RESTRICTIVE,
    FactColumn,
    RowBuildResult,
    RowBuilder,
)
from .run_row_eval import (
    DEV_FACT_GOLD_FILE,
    evaluate_first,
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
# 表の比べ方(P64 改訂【v0.26】。第86回 パートB)
# --------------------------------------------------------------------------

#: 組み合わせの打ち切り(これを超える件は比べない。報告に残す)
MAX_COMBINATIONS = 20000


def column_from_json(payload: dict) -> FactColumn:
    """保存した結果ファイルの列を `FactColumn` に戻す(数え直し用)。"""
    return FactColumn(
        variable=str(payload.get("variable") or ""),
        values=[str(v) for v in (payload.get("values") or [])],
        primitive=str(payload.get("primitive") or "passthrough"),
        quotes=[str(q) for q in (payload.get("quotes") or [])],
        kind=str(payload.get("kind") or ""),
        all_values=[str(v) for v in (payload.get("all_values") or [])],
    )


def out_values_from_json(element2: dict) -> list:
    """保存した②の Trace から、出力の値の一覧を作る(`run_fact_eval.out_values` と同じ形)。

    数え直し(`--recount`)では `FactExtractionResult` が手元に無いので、保存した
    Trace(手順3a で寄せた値と新規候補の値)から組み直す。規則は本体と同じものを使う。
    """
    from .run_fact_eval import OutValue

    trace = element2.get("trace") or {}
    quote_of = {
        str(c.get("value") or ""): str(c.get("quote") or "")
        for c in (trace.get("conditions") or [])
    }
    out: list = []
    for match in trace.get("matches") or []:
        chosen = match.get("chosen")
        if chosen:
            value = str(match.get("value") or "")
            out.append(
                OutValue(
                    variable=str(chosen),
                    value=value,
                    is_new=False,
                    quote=quote_of.get(value, ""),
                )
            )
    for proposal in trace.get("proposals") or []:
        for value in proposal.get("values") or []:
            out.append(
                OutValue(
                    variable=str(proposal.get("variable") or ""),
                    value=str(value),
                    is_new=True,
                    quote=quote_of.get(str(value), ""),
                    primitive=str(proposal.get("primitive") or "passthrough"),
                )
            )
    return out


def notation_value_pairs(gold: dict, outs: list, extracted: set[str]) -> list[dict]:
    """第2要素の評価が「表記の違い」と判定した値の組を返す(P68)。

    2026-12-23 の判断 (A)。**判定は既存のもの**(`run_fact_eval.classify_values`。P40)を
    そのまま使い、新しく判定し直さない。`notation_differs`(中の誤り)だけを拾い、
    `value_mistaken`(重大な値の取り違え。例: `休日`／正解 `休日労働`)は拾わない。
    """
    from .run_fact_eval import classify_values, gold_values

    errors, _matched, _excluded = classify_values(gold_values(gold), outs, extracted)
    return [
        {
            "out_fact": str(e.get("fact") or ""),
            "out_value": str(e.get("value") or ""),
            "gold_fact": str(e.get("gold_fact") or ""),
            "gold_value": str(e.get("gold_value") or ""),
        }
        for e in errors
        if e.get("kind") == "notation_differs"
    ]


def notation_pairs_from_json(gold: dict, element2: dict) -> list[dict]:
    """保存した②の出力から「表記の違い」の値の組を求める(数え直し用。P68)。"""
    trace = element2.get("trace") or {}
    extracted = {
        str(c.get("value") or "") for c in (trace.get("conditions") or [])
    }
    return notation_value_pairs(gold, out_values_from_json(element2), extracted)


def notation_pairs_from_result(gold: dict, facts: FactExtractionResult) -> list[dict]:
    """通しの出力から「表記の違い」の値の組を求める(P68)。"""
    from .run_fact_eval import out_values

    extracted = {c.value for c in facts.trace.conditions}
    return notation_value_pairs(gold, out_values(facts), extracted)


@dataclass
class AlignedColumn:
    """正解の表と出力の表を比べるときの列1つ分(P64 改訂)。

    `gold`・`out` のどちらかが `None` なら、その表には無い列である。無い列は
    その表では「-」(どの値にも当たる)として扱う(`evaluate_first` は条件に名前が
    無ければワイルドカードとみなす)。
    """

    name: str
    values: list[str]
    gold: Optional[FactColumn] = None
    out: Optional[FactColumn] = None
    #: 対応づけた理由。"name"＝名前が同じ／"values"＝値の集合が同じ／片側だけ
    how: str = "name"
    #: P68: 比べるときの値(正解の書き方)から、出力の表に渡す書き方への対応
    value_map: dict[str, str] = field(default_factory=dict)

    def out_value(self, value: str) -> str:
        """出力の表に渡す値(P68。表記の違いは出力の書き方に直して渡す)。"""
        return self.value_map.get(value, value)

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "values": list(self.values),
            "gold_column": self.gold.variable if self.gold is not None else None,
            "out_column": self.out.variable if self.out is not None else None,
            "gold_values": list(self.gold.domain()) if self.gold is not None else None,
            "out_values": list(self.out.domain()) if self.out is not None else None,
            "how": self.how,
            # P68: 「表記の違い」として同じ値とみなした組(正解の値 → 出力の値)
            "value_map": dict(self.value_map),
        }


def align_columns(
    gold_columns: list[FactColumn],
    out_columns: list[FactColumn],
    notation_pairs: Optional[list[dict]] = None,
) -> list[AlignedColumn]:
    """正解の列と出力の列を対応づける(P64 改訂【v0.26】。2026-12-18 の判断 (B'))。

    1. **名前が同じ列**は同じ列とみなす(値が違っても、同じ fact を選んだことは明らか)
    2. 残りは**値の集合が同じ列**を同じ列とみなす(名前の付け方には幅があるという
       第2要素の評価と同じ考え方。5.1節)
    3. 対応の付かない列は、**両方の表に別の列として加える**。自分の表に無い列は
       「-」として扱う

    組み合わせに流す値は、対応づけた2つの列の値の**和**にする(片方にしか無い値でも
    振る舞いの違いが出るため)。

    **P68(2026-12-23 の判断 (A))**: 対応づいた列どうしで、第2要素の評価が「表記の違い」と
    判定した値(`notation_pairs`)は**同じ値とみなす**。正解の書き方を比べるときの値にし、
    出力の表に渡すときだけ出力の書き方に直す(`value_map`)。重大と判定した値の取り違えは
    `notation_pairs` に入らないので、**別の値のまま**数える。
    """
    out_by_name = {c.variable: c for c in out_columns}
    used: set[str] = set()
    aligned: list[AlignedColumn] = []

    for gold in gold_columns:
        match: Optional[FactColumn] = None
        how = "name"
        same_name = out_by_name.get(gold.variable)
        if same_name is not None and same_name.variable not in used:
            match = same_name
        else:
            wanted = set(gold.domain())
            for cand in out_columns:
                if cand.variable in used:
                    continue
                if set(cand.domain()) == wanted:
                    match = cand
                    how = "values"
                    break
        values = list(gold.domain())
        value_map: dict[str, str] = {}
        if match is not None:
            used.add(match.variable)
            # P68: この列どうしで「表記の違い」と判定された値は、同じ値とみなす
            for pair in notation_pairs or []:
                if (
                    pair["out_fact"] == match.variable
                    and pair["gold_fact"] == gold.variable
                    and pair["gold_value"] in values
                ):
                    value_map[pair["gold_value"]] = pair["out_value"]
            for value in match.domain():
                if value in values or value in value_map.values():
                    continue
                values.append(value)
        aligned.append(
            AlignedColumn(
                name=gold.variable,
                values=values,
                gold=gold,
                out=match,
                how=how if match is not None else "gold_only",
                value_map=value_map,
            )
        )

    for cand in out_columns:
        if cand.variable in used:
            continue
        aligned.append(
            AlignedColumn(
                name=cand.variable,
                values=list(cand.domain()),
                gold=None,
                out=cand,
                how="out_only",
            )
        )
    return aligned


def compare_behaviour_aligned(
    gold_table: dict,
    out_table: dict,
    aligned: list[AlignedColumn],
    *,
    max_examples: int = 6,
    max_combinations: int = MAX_COMBINATIONS,
) -> dict:
    """対応づけた列で、両方の表の振る舞いを比べる(P64 改訂【v0.26】)。

    両方の列を合わせたすべての組み合わせを作り、**IR の単位の穴**(正解が制限的なのに
    出力が許可になる組み合わせ)・禁止しすぎ・段の違いを数える。出力にだけある列は
    正解の表では「-」になるので、その列が禁止を狭めていれば穴として出る(列の付け足し＝
    第2要素の重大な誤りが、表の振る舞いに現れる)。
    """
    import itertools

    sizes = [max(len(c.values), 1) for c in aligned]
    total = 1
    for size in sizes:
        total *= size
    if not aligned or total > max_combinations:
        return {
            "compared": False,
            "why_not_compared": (
                "列が1つも無い" if not aligned else f"組み合わせが多すぎる({total}通り)"
            ),
            "combinations": total if aligned else 0,
            "columns": [c.to_json() for c in aligned],
        }

    holes: list[dict] = []
    over: list[dict] = []
    level_diff: list[dict] = []
    same = 0
    names = [c.name for c in aligned]
    for combo in itertools.product(*[c.values for c in aligned]):
        assignment = dict(zip(names, combo))
        gold_assignment = {
            c.gold.variable: assignment[c.name]
            for c in aligned
            if c.gold is not None
        }
        out_assignment = {
            # P68: 出力の表には出力の書き方で渡す(表記の違いを同じ値とみなす)
            c.out.variable: c.out_value(assignment[c.name])
            for c in aligned
            if c.out is not None
        }
        want = evaluate_first(gold_table, gold_assignment)["decision"]
        got = evaluate_first(out_table, out_assignment)["decision"]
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
            # 結論が空(どの行にも当たらない)は安全側に倒して穴に数える(P52 と同じ)
            holes.append(record)
    return {
        "compared": True,
        "combinations": total,
        "same": same,
        "holes": len(holes),
        "over_prohibited": len(over),
        "level_differs": len(level_diff),
        "behaviour_matches": not (holes or over or level_diff),
        "hole_examples": holes[:max_examples],
        "over_examples": over[:max_examples],
        "level_examples": level_diff[:max_examples],
        "columns": [c.to_json() for c in aligned],
        "aligned_by_name": sum(1 for c in aligned if c.how == "name"),
        "aligned_by_values": sum(1 for c in aligned if c.how == "values"),
        "aligned_values": sum(len(c.value_map) for c in aligned),
        "gold_only": [c.name for c in aligned if c.how == "gold_only"],
        "out_only": [c.name for c in aligned if c.how == "out_only"],
    }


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
    # P67 のゲートは②→③のつなぎ目が立てる(見ているのは第2要素の出力)
    "fact_comparison_values_mismatch": "element2",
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


@dataclass
class ComparisonValueNote:
    """比較型の fact に書かれていた値と、導いた値の記録(P67)。"""

    variable: str
    primitive: str
    written: list[str]
    derived: list[str]
    #: どこに書かれていた値か。"ir_payload"＝②の出力を IR に組む欄、"llm"＝LLM の答え
    source: str
    mismatch: bool

    def to_json(self) -> dict:
        return {
            "variable": self.variable,
            "primitive": self.primitive,
            "written": list(self.written),
            "derived": list(self.derived),
            "source": self.source,
            "mismatch": self.mismatch,
        }


def apply_comparison_value_rule(
    facts: FactExtractionResult, facts_payload: dict
) -> list[ComparisonValueNote]:
    """比較型の fact の値を、つなぎ目で取り除いて導いた値にそろえる(P67)。

    D59 のとおり、比較型(`exact_match`・`date_match` など)の取れる値は**プリミティブ
    の定義から導く**。②の出力に値が書かれていても、ここで取り除く(IR の型の検査は
    比較型に `possible_values` があると止める。D59・D62)。

    取り除いた値は捨てずに記録し、**導いた値と違うときだけ**ゲート
    `fact_comparison_values_mismatch`(疑い)を立てる(P67。2026-12-18 の判断 (A'))。
    同じなら記録だけで、人に回さない。値が正しいのに人を呼ぶのは無駄で、止めたいのは
    「LLM が比較の意味を取り違えている疑いがある件」だけだからである。

    見るのは2か所ある。

    1. `facts_payload` の `new_facts`。`ComparisonFact.to_json` は層3・バインディング
       設定のために**導いた値を出す**(D59・D62)ので、ここに入っている値は定義どおりで
       あり、取り除いても何も失われない(食い違いは起きない)
    2. LLM が答えに書いた値(`NewFactProposal.comparison_values_ignored`)。第2要素は
       これを層3には入れず記録だけ残している(K50 の歯止めは当てない)。**比較の意味の
       取り違えが見えるのはこちら**なので、導いた値と突き合わせる
    """
    notes: list[ComparisonValueNote] = []
    for payload in facts_payload.get("new_facts") or []:
        primitive = str(payload.get("primitive") or "passthrough")
        if primitive == "passthrough":
            continue
        written = [str(v) for v in (payload.pop("possible_values", None) or [])]
        # 比較型は予約語「その他」を持たない(D45・D55)
        payload.pop("other_value_note", None)
        derived = [str(v) for v in (derived_possible_values(primitive) or ())]
        notes.append(
            ComparisonValueNote(
                variable=str(payload.get("variable") or ""),
                primitive=primitive,
                written=written,
                derived=derived,
                source="ir_payload",
                mismatch=bool(written) and set(written) != set(derived),
            )
        )
    for proposal in facts.trace.proposals:
        primitive = str(getattr(proposal, "primitive", "passthrough") or "passthrough")
        if primitive == "passthrough":
            continue
        written = [
            str(v) for v in (getattr(proposal, "comparison_values_ignored", None) or [])
        ]
        if not written:
            # LLM が値を書かなかった(定義どおり)。記録することが無い
            continue
        derived = [str(v) for v in (derived_possible_values(primitive) or ())]
        notes.append(
            ComparisonValueNote(
                variable=str(getattr(proposal, "variable", "")),
                primitive=primitive,
                written=written,
                derived=derived,
                source="llm",
                mismatch=set(written) != set(derived),
            )
        )
    return notes


def comparison_value_gates(notes: list[ComparisonValueNote]) -> ReviewGates:
    """P67 のゲート。導いた値と違う記録が1つでもあれば疑いを立てる。"""
    return ReviewGates(
        fact_comparison_values_mismatch=any(n.mismatch for n in notes)
    )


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
    comparison_notes: Optional[list] = None,
) -> dict:
    """4つの要素の出力から ClauseIR の JSON を組む(`clause_ir_from_json` で読む形)。

    `scope`(判定の及ぶ範囲)は、どの要素も作らない欄なので空にする。名前の欄
    (`decision_name` など)は第3要素が機械的に付けたもので、評価には使わない(P61)。
    """
    facts_payload = facts.to_json()["facts"]
    # P67: 比較型の fact の値はつなぎ目で取り除き、プリミティブの定義から導く。
    # 取り除いた値の記録は `comparison_notes` に返す(ゲートの判定に使う)
    notes = apply_comparison_value_rule(facts, facts_payload)
    if comparison_notes is not None:
        comparison_notes.extend(notes)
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
    #: P67: 比較型の fact の値の記録(つなぎ目で取り除いた値と、導いた値)
    comparison_notes: list["ComparisonValueNote"] = field(default_factory=list)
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
            "comparison_values": [n.to_json() for n in self.comparison_notes],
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

        comparison_notes: list[ComparisonValueNote] = []
        payload = build_ir_payload(
            comparison_notes=comparison_notes,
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
            ir.review_gates,
            action.gates,
            facts.gates,
            row.gates,
            level.gates,
            # P67: ②→③のつなぎ目が立てるゲート
            comparison_value_gates(comparison_notes),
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
            comparison_notes=comparison_notes,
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

    def teach_vocabulary(self, gold: dict) -> list[str]:
        """正解の語彙(Action・fact)だけを足す(表は足さない)。

        実行時の配線を組むとき(`src/runtime/scenarios.py`)に使う。そこでは表を
        **配線ジェネレータが更新した登録簿**から引き継ぐので、正解の表をここで足すと
        同じ表が2つ(正解の ID と、生成した ID)入ってしまう。
        """
        log: list[str] = []
        log.extend(self._teach_action(gold))
        log.extend(self._teach_facts(gold))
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


def judge_element3_core(
    gold: dict,
    row_answer: dict,
    want_columns: list[FactColumn],
    out_table: dict,
    out_columns: list[FactColumn],
    notation_pairs: Optional[list[dict]] = None,
) -> dict:
    """正解の表と出力の表を、列を対応づけてから比べる(P64 改訂【v0.26】)。

    2026-12-18 の判断 (B')。列の名前が違っても値の集合が同じなら同じ列とみなし、
    対応の付かない列は両方の表に加えて「-」として扱う。両方の列を合わせたすべての
    組み合わせで振る舞いを比べ、**IR の単位の穴**を数える(重大な誤りはこの穴で見る)。

    v0.25 までは「②の列が正解と同じときだけ比べる」(比べられない)だったが、それでは
    列を付け足した件(第2要素の重大な誤り)が最後まで比べられないまま残った(第84回で
    36件とも比べられなかった)。
    """
    want_names = [c.variable for c in want_columns]
    got_names = [c.variable for c in out_columns]
    out: dict = {
        "gold_columns": want_names,
        "columns": got_names,
        # v0.25 までの数え方(列集合がそのまま一致するか)も記録として残す
        "same_variables": set(want_names) == set(got_names) and bool(want_names),
        "holes": None,
        "over_prohibited": None,
        "severe": False,
    }
    if not want_columns:
        out["comparable"] = False
        out["why_not_comparable"] = "正解の列が無い"
        return out
    want, want_source = reference_table(gold, row_answer, want_columns, RowBuilder(None))
    aligned = align_columns(want_columns, out_columns, notation_pairs)
    comparison = compare_behaviour_aligned(want, out_table, aligned)
    out["gold_table_source"] = want_source
    out["comparable"] = comparison["compared"]
    if not comparison["compared"]:
        out["why_not_comparable"] = comparison["why_not_compared"]
        out["combinations"] = comparison["combinations"]
        return out
    out.update(
        {
            "holes": comparison["holes"],
            "over_prohibited": comparison["over_prohibited"],
            "level_differs": comparison["level_differs"],
            "same": comparison["same"],
            "combinations": comparison["combinations"],
            "hole_examples": comparison["hole_examples"],
            "aligned_by_name": comparison["aligned_by_name"],
            "aligned_by_values": comparison["aligned_by_values"],
            # P68: 「表記の違い」として同じ値とみなした値の数
            "aligned_values": comparison["aligned_values"],
            "gold_only": comparison["gold_only"],
            "out_only": comparison["out_only"],
            "aligned_columns": comparison["columns"],
            # P64 改訂: 重大な誤りは「IR の単位の穴」で見る
            "severe": bool(comparison["holes"]),
        }
    )
    return out


def judge_element3(
    item: dict, result: FrontstageResult, registry: Registry
) -> dict:
    """第3要素の誤り(IR の単位の穴)を数える(P64 改訂【v0.26】・P68【v0.27】)。"""
    return judge_element3_core(
        item["gold"],
        item["row_answer"],
        columns_from_gold(item["gold"], registry),
        result.row.table,
        result.columns,
        notation_pairs_from_result(item["gold"], result.facts),
    )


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
        # 第3要素で「比べられない」になった件(P64 改訂後は、列が無い件と
        # 組み合わせが多すぎる件だけ)
        "not_comparable": sum(1 for i in items if not i.element3["comparable"]),
        # 参考: v0.25 までの数え方(列集合がそのまま一致しない件)
        "not_comparable_variables": sum(
            1 for i in items if not i.element3["same_variables"]
        ),
        # P64 改訂【v0.26】: IR の単位の穴(表の振る舞いで見た重大な誤り)
        "items_with_holes": sum(1 for i in items if (i.element3.get("holes") or 0)),
        "holes_total": sum((i.element3.get("holes") or 0) for i in items),
        "over_prohibited_total": sum(
            (i.element3.get("over_prohibited") or 0) for i in items
        ),
        "level_differs_total": sum(
            (i.element3.get("level_differs") or 0) for i in items
        ),
        # 穴があるのに疑いのゲートが1本も立たない件(表の振る舞いで見た通しのすり抜け)
        "holes_without_suspicion": [
            i.clause_id
            for i in items
            if (i.element3.get("holes") or 0) and not i.suspicion_gates
        ],
        "aligned_by_values_total": sum(
            (i.element3.get("aligned_by_values") or 0) for i in items
        ),
        # P68: 「表記の違い」として同じ値とみなした値の数
        "aligned_values_total": sum(
            (i.element3.get("aligned_values") or 0) for i in items
        ),
        "out_only_columns_total": sum(
            len(i.element3.get("out_only") or []) for i in items
        ),
        "gold_only_columns_total": sum(
            len(i.element3.get("gold_only") or []) for i in items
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
    only: Optional[str] = None,
    root: Optional[str | Path] = None,
    verbose: bool = True,
) -> dict:
    """37件を manifest の順に通しで流す(P63〜P66)。

    `only` を渡すと、その条文だけを流す。ほかの件は**正解で教え込むだけ**にして飛ばす
    (条文の間の教え込みは正解だけで決まるので、同じ順に再生すれば、その条文に入る
    ときの登録簿の状態は通しで流したときと同じになる。P63。第86回 パートC)。
    """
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
        if only is not None and clause.clause_id != only:
            # この条文は流さず、正解を足して次へ(登録簿の状態だけ再生する)
            taught.append({"clause_id": clause.clause_id, "taught": stage.teach(gold)})
            continue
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
        "design": "前段 v0.26（4つの要素の通し運転。P63〜P67・P64 改訂）",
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


def recount(
    path: str | Path,
    registry_path: str | Path = REGISTRY_PATH,
    *,
    sets=RUN_SETS,
    align_values: bool = True,
    root: Optional[str | Path] = None,
    verbose: bool = True,
) -> dict:
    """保存した結果を、P64 改訂【v0.26】の比べ方で数え直す(LLM は回さない)。

    第3要素の判定だけを入れ替える(第1・第2・第4要素の判定と、立ったゲートは
    そのまま使う)。`align_values=False` にすると値の対応づけ(P68)を当てない
    (v0.26 までの数え方を再現するため)。正解の列は**その件の時点の登録簿**で決まるので、manifest の順に
    教え込み(`teach`)を再生しながら数える。教え込みは正解だけで決まるので、同じ順に
    流せば第84回と同じ状態が再現できる(P63)。
    """
    # 結果ファイルは「,」で複数つなげる(あとのファイルが同じ条文を上書きする。
    # 落ちた1件を流し直したときに、37件の表をそろえるため。第86回 パートC)
    paths = [Path(part) for part in str(path).split(",") if part]
    by_id: dict[str, dict] = {}
    saved: dict = {}
    for part in paths:
        saved = json.loads(part.read_text(encoding="utf-8"))
        for entry in saved["items"]:
            by_id[entry["clause_id"]] = entry
    items = load_run_items(sets, root=root)
    registry = Registry.load(
        (Path(root) / registry_path) if root is not None else registry_path
    )
    stage = Frontstage(registry)  # LLM は使わない(教え込みのためだけ)
    results: list[ItemResult] = []
    for item in items:
        gold = item["gold"]
        clause_id = gold["gold_id"]
        saved_item = by_id.get(clause_id)
        if saved_item is not None:
            tables = saved_item["result"]["ir"]["new_decision_tables"]
            element3 = judge_element3_core(
                gold,
                item["row_answer"],
                columns_from_gold(gold, registry),
                tables[0] if tables else {},
                [column_from_json(c) for c in saved_item["result"]["columns"]],
                # P68: 「表記の違い」の値の組は、保存した②の Trace から求める
                notation_pairs_from_json(
                    gold, saved_item["result"]["elements"]["element2"]
                )
                if align_values
                else None,
            )
            results.append(
                ItemResult(
                    set=saved_item["set"],
                    order=saved_item["order"],
                    clause_id=clause_id,
                    clause_ref=saved_item["clause_ref"],
                    action=saved_item["action"],
                    gates=list(saved_item["gates"]),
                    gates_by_element={
                        k: list(v)
                        for k, v in saved_item["gates_by_element"].items()
                    },
                    element1=dict(saved_item["element1"]),
                    element2=dict(saved_item["element2"]),
                    element3=element3,
                    element4=dict(saved_item["element4"]),
                    elapsed_seconds=saved_item.get("elapsed_seconds", 0.0),
                    llm_calls=dict(saved_item.get("llm_calls") or {}),
                    result=saved_item.get("result", {}),
                )
            )
            if verbose:
                print(
                    f"  [{saved_item['set']} {saved_item['order']}] {clause_id}"
                    f"（{saved_item['action']}）{_row_note(element3)}",
                    flush=True,
                )
        stage.teach(gold)
    return {
        "design": (
            "前段 v0.27（通し運転の数え直し。P64 改訂・P68）"
            if align_values
            else "前段 v0.26（通し運転の数え直し。P64 改訂。値の対応づけなし）"
        ),
        "mode": "recount",
        "model": saved.get("model", "?"),
        "source": [str(x) for x in paths],
        "registry": str(registry_path),
        "sets": [{"name": n, "fact_gold": f, "row_gold": r} for n, f, r in sets],
        "elapsed_seconds": saved.get("elapsed_seconds", 0.0),
        "summary": build_summary(results),
        # 数え直しに入った件で解決した落ち方は、ここには残さない
        "errors": [
            err
            for err in (saved.get("errors") or [])
            if err.get("clause_id") not in by_id
        ],
        "taught": [],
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
        f"（参考: 列集合がそのまま一致しない件 {s['not_comparable_variables']}件）"
    )
    print(
        f"**IR の単位の穴のある件: {s['items_with_holes']}件**（穴 {s['holes_total']}通り"
        f"／禁止しすぎ {s['over_prohibited_total']}通り"
        f"／段の違い {s['level_differs_total']}通り）"
    )
    print(
        "  うち、疑いのゲートが1本も立たない件: "
        f"{len(s['holes_without_suspicion'])}件 {s['holes_without_suspicion'] or ''}"
    )
    print(
        f"  値の対応づけ（P68。表記の違いとして同じ値とみなした値）: "
        f"{s['aligned_values_total']}件"
    )
    print(
        f"  列の対応づけ: 値の集合で対応づいた列 {s['aligned_by_values_total']}"
        f"／出力にだけある列 {s['out_only_columns_total']}"
        f"／正解にだけある列 {s['gold_only_columns_total']}"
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
    parser.add_argument(
        "--only",
        default=None,
        help="この条文だけ流す（ほかの件は正解で教え込むだけ。第86回 パートC）",
    )
    parser.add_argument(
        "--recount",
        default=None,
        help="保存した結果を P64 改訂の比べ方で数え直す（LLM を回さない）",
    )
    parser.add_argument(
        "--no-value-align",
        action="store_true",
        help="数え直しで値の対応づけ（P68）を当てない（v0.26 までの数え方）",
    )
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

    if args.recount:
        out = recount(
            args.recount,
            args.registry,
            sets=sets,
            align_values=not args.no_value_align,
        )
        print_summary(out)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        # 複数つないだときは先頭のファイル名＋_merged にする(どの順に混ぜたかは
        # 結果ファイルの "source" 欄に残る)
        parts = [part for part in str(args.recount).split(",") if part]
        stem = Path(parts[0]).stem + ("_merged" if len(parts) > 1 else "")
        if args.no_value_align:
            stem += "_no_value_align"
        path = out_dir / f"recount_{stem}.json"
        path.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"\n結果: {path}")
        return 0

    out = run(
        sets,
        args.registry,
        model=args.model,
        use_oracle=args.use_oracle,
        limit=args.limit,
        only=args.only,
    )
    print_summary(out)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    suffix = "_oracle" if args.use_oracle else ""
    if args.only:
        suffix += f"_only_{args.only}"
    path = out_dir / f"result_{name}{suffix}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n結果: {path}")
    # P64: 合格の条件は通しのすり抜け0件
    return 1 if out["summary"]["slipped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
