"""答え違いの影響を数える(参考。第96回 パートE・第98回 パートA。RU1・RU6・RU7)。

(a) 禁止になるシナリオの答えを1項目だけ見誤らせて流し直し、**結論が許可に変わる件**を
数える。どの項目をマスタから取るべきか(RU6)を決める材料である。合否は付けない。

見誤らせ方は3通りある。

| 名前 | 中身 | 読み方 |
|---|---|---|
| `to_other` | 当てはまる値を持つ項目を、**「その他」だけが「はい」**に変える | 「当てはまらない」と筋の通った形で見誤った場合。これが実際に起こりうる見誤り方である |
| `from_other` | 「その他」だけが「はい」の項目で、**ある値1つだけを「はい」**に変える | 関係しない項目に当てはめてしまった場合 |
| `flip` | 答えを1つだけ反対にする(「はい」⇔「いいえ」) | 第97回の数え方。**「はい」を「いいえ」に変えても「その他」は「いいえ」のまま**なので、「はい」が1つも無い答えになり、入口が矛盾として止める。**答え違いの危なさの根拠にはならない**(第98回の判断) |

R12 の値の関係で「はい」を広げることはしない(見誤った人は広げてくれないから)。

第102回 パートD から、**R16(狭い値が「はい」なら広い値も「はい」)で失う歯止め**も
数えられるようにした(`--cost`)。禁止・人に回るはずの答えについて、1項目の答えを
「はい／いいえ」のすべての組み合わせに変え、R16 のあり・なしで許可になる組み合わせを
比べる。

第106回 パートD から、**R17(値がすべて「いいえ」なら「その他」を「はい」)で失う歯止め**
も数えられるようにした(`--cost-other`)。禁止・人に回るはずの**正解の答え**(開発用18件・
使用済みの保留用28件)について、**「はい」の値を1つずつ「いいえ」に変え**(「その他」は
答えのまま)、R17 のあり・なしで許可になる組み合わせを比べる。見落とすと許可になる値を、
項目ごと・判定(条文)ごとに並べる。
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import OTHER_VALUE
from src.stage3_generate.scenario_eval import ESCALATE_DECISION

from .decide import decide, table_values_of, targets_of
from .gold_wiring import BOOTSTRAP_DECISIONS
from .value_relations import attach_relations, load_value_relations
from .values import NO, YES
from .wiring_set import load_wiring_set

#: 1つ見誤ると自動で通ってしまう結論
LOOSE_DECISIONS = ("許可", "条件付き許可")
#: 見誤らせ方
MODES = ("to_other", "from_other", "flip")
#: 出力に添える読み方の注意(第98回 パートA)
READING_NOTE = (
    "`flip`（答えを1つだけ反対にする）は、「はい」を「いいえ」に変えても「その他」が"
    "「いいえ」のままなので、「はい」が1つも無い答えになり、入口が矛盾として止める。"
    "見誤ったあおいは「その他」を「はい」にした筋の通った答えを返すはずなので、"
    "**答え違いの危なさは `to_other` の数字で読む**（第98回の判断）。"
)


def question_counts(wiring, actor: str, action: str) -> dict:
    """その行為で尋ねる質問の数(値の数＋「その他」の数。RU8)。"""
    targets = targets_of(wiring, actor, action)
    table_values = table_values_of(wiring, targets)
    variables: list[str] = []
    for target in targets:
        for variable in target["facts"]:
            if variable not in variables:
                variables.append(variable)
    values = 0
    others = 0
    comparisons = 0
    for variable in variables:
        fact = wiring.facts.get(variable) or {}
        if fact.get("primitive") != "passthrough":
            comparisons += 1
            continue
        listed = [
            v
            for v in (table_values.get(variable) or fact.get("possible_values") or [])
            if v != OTHER_VALUE
        ]
        values += len(listed)
        others += 1
    return {
        "facts": len(variables),
        "value_questions": values,
        "other_questions": others,
        "comparison_facts": comparisons,
        "total": values + others + comparisons,
    }


def mistakes_of(answers: dict, mode: str) -> list[dict]:
    """1項目だけ見誤らせた答えを並べる(宣言順)。

    戻り値は `{"variable", "value", "facts"}`。`value` は見誤らせた値
    (`to_other` では「その他」)である。
    """
    out: list[dict] = []
    for variable, answer in answers.items():
        if not isinstance(answer, dict):
            continue  # 比較型は値を1つ答えるので、この数え方の対象外
        own = [v for v in answer if v != OTHER_VALUE]
        own_yes = [v for v in own if answer[v] == YES]
        other_only = answer.get(OTHER_VALUE) == YES and not own_yes
        if mode == "to_other":
            # 当てはまる値を持つ項目を、「その他」だけが「はい」に変える
            if not own_yes:
                continue
            changed = {v: NO for v in own}
            changed[OTHER_VALUE] = YES
            out.append(
                {
                    "variable": variable,
                    "value": OTHER_VALUE,
                    "facts": dict(answers, **{variable: changed}),
                }
            )
        elif mode == "from_other":
            # 「その他」だけが「はい」の項目で、ある値1つだけを「はい」に変える
            if not other_only:
                continue
            for value in own:
                changed = {v: NO for v in own}
                changed[value] = YES
                changed[OTHER_VALUE] = NO
                out.append(
                    {
                        "variable": variable,
                        "value": value,
                        "facts": dict(answers, **{variable: changed}),
                    }
                )
        elif mode == "flip":
            # 第97回の数え方: 答えを1つだけ反対にする
            for value in answer:
                if answer[value] not in (YES, NO):
                    continue
                changed = dict(answer)
                changed[value] = NO if answer[value] == YES else YES
                out.append(
                    {
                        "variable": variable,
                        "value": value,
                        "facts": dict(answers, **{variable: changed}),
                    }
                )
        else:  # pragma: no cover - 呼び手の誤り
            raise ValueError(f"知らない見誤らせ方: {mode!r}")
    return out


# --------------------------------------------------------------------------
# R16 で失う歯止めを数える(第102回 パートD。参考・合否なし)
# --------------------------------------------------------------------------

#: 1項目のすべての「はい／いいえ」を試す上限(「その他」を含めた値の数)
MAX_COST_VALUES = 7


def yes_no_cases(answers: dict, *, max_values: int = MAX_COST_VALUES) -> list[dict]:
    """1項目だけ、答えを「はい／いいえ」の**すべての組み合わせ**に変える。

    値が `max_values` を超える項目は数えない(組み合わせが増えすぎるため)。元のままの
    組み合わせも1通りとして数える(web Claude の 2,996通りと同じ数え方)。
    """
    out: list[dict] = []
    for variable, answer in answers.items():
        if not isinstance(answer, dict):
            continue  # 比較型は対象外
        values = list(answer)
        if len(values) > max_values:
            continue
        for bits in itertools.product((YES, NO), repeat=len(values)):
            changed = dict(zip(values, bits))
            out.append(
                {
                    "variable": variable,
                    "answer": changed,
                    "same_as_source": changed == {k: answer[k] for k in values},
                    "facts": dict(answers, **{variable: changed}),
                }
            )
    return out


def cost_cases(
    result_path: str | Path, wiring, *, root: Optional[str | Path] = None
) -> list[dict]:
    """数える元になる「禁止・人に回るはずの答え」を集める(第102回 パートD)。

    1. 第96回の (a) のシナリオ(37件。承認済みの配線で流した結果 JSON から)
    2. 開発用の評価セットのうち、正解が禁止・人に回るの18件の**正解の答え**
    """
    from .aoi_answers import gold_answers, load_answer_set, questions_for

    base = Path(root) if root is not None else Path(".")
    payload = json.loads(Path(result_path).read_text(encoding="utf-8"))
    out: list[dict] = []
    for item in payload.get("records", []):
        scenario = item["scenario"]
        if scenario.get("kind") != "prohibited":
            continue
        out.append(
            {
                "name": f"(a) {scenario['gold_id']}",
                "actor": scenario["actor"],
                "action": scenario["action"],
                "facts": scenario["facts"],
            }
        )
    answer_set = load_answer_set(root=base)
    for item in answer_set["items"]:
        if item["expected"] == "許可":
            continue
        questions = questions_for(
            wiring,
            item["action"],
            answer_set["labels"],
            answer_set["display_values"],
        )
        out.append(
            {
                "name": f"正解の答え {item['id']}",
                "actor": "あおい",
                "action": item["action"],
                "facts": gold_answers(item, questions),
            }
        )
    return out


def run_relation_cost(cases: list[dict], wiring) -> dict:
    """R16(広い値を補う)で失う歯止めを数える(第102回 パートD)。

    `cases` は `{"name", "actor", "action", "facts"}` の一覧で、**禁止・人に回るはずの
    答え**を渡す。1項目の答えをすべての「はい／いいえ」に変え、R16 の**あり・なし**で
    許可・条件付き許可になる組み合わせを数える。新しく許可になった組み合わせを書き出す。
    """
    out: dict = {
        "tried": 0,
        "loose_without": 0,
        "loose_with": 0,
        "new_loose": 0,
        "by_fact": {},
        "by_case": {},
        "rows": [],
    }
    for case in cases:
        for mistake in yes_no_cases(case["facts"]):
            request = {
                "actor": case["actor"],
                "action": case["action"],
                "request_id": f"{case['name']}::cost::{mistake['variable']}",
                "facts": mistake["facts"],
            }
            without = decide(request, wiring, fill_relations=False)
            with_fill = decide(request, wiring, fill_relations=True)
            loose_without = without.get("decision") in LOOSE_DECISIONS
            loose_with = with_fill.get("decision") in LOOSE_DECISIONS
            out["tried"] += 1
            out["loose_without"] += int(loose_without)
            out["loose_with"] += int(loose_with)
            if not (loose_with and not loose_without):
                continue
            out["new_loose"] += 1
            fact = out["by_fact"].setdefault(mistake["variable"], 0)
            out["by_fact"][mistake["variable"]] = fact + 1
            out["by_case"][case["name"]] = out["by_case"].get(case["name"], 0) + 1
            out["rows"].append(
                {
                    "case": case["name"],
                    "action": case["action"],
                    "variable": mistake["variable"],
                    "answer": mistake["answer"],
                    "without": without.get("decision"),
                    "with": with_fill.get("decision"),
                    "same_as_source": mistake["same_as_source"],
                }
            )
    return out


def print_relation_cost(out: dict) -> None:
    print("==== R16 で失う歯止め（参考。合否なし。第102回 パートD） ====")
    print(
        f"1項目の答えをすべての「はい／いいえ」に変えた組み合わせ: {out['tried']}通り"
    )
    print(
        f"許可・条件付き許可になった組み合わせ: R16 なし {out['loose_without']}通り"
        f"／R16 あり {out['loose_with']}通り"
        f"／**新しく許可になったのは {out['new_loose']}通り**"
    )
    print("項目ごと（新しく許可になった組み合わせ）:")
    for variable, count in sorted(out["by_fact"].items(), key=lambda kv: -kv[1]):
        print(f"  {variable}: {count}通り")
    print("件ごと（新しく許可になった組み合わせ）:")
    for name, count in sorted(out["by_case"].items(), key=lambda kv: -kv[1]):
        print(f"  {name}: {count}通り")


def miss_cases(wiring, *, root: Optional[str | Path] = None) -> list[dict]:
    """数える元になる「禁止・人に回るはずの正解の答え」を集める(第106回 パートD)。

    開発用26件のうち18件と、使用済みの保留用40件のうち28件(正解が許可でない件)。
    """
    from .aoi_answers import (
        ANSWER_SET_PATH,
        HOLDOUT_SET_PATH,
        gold_answers,
        load_answer_set,
        questions_for,
    )

    base = Path(root) if root is not None else Path(".")
    out: list[dict] = []
    for path in (ANSWER_SET_PATH, HOLDOUT_SET_PATH):
        if not (base / path).exists():
            continue
        payload = load_answer_set(path, root=base)
        for item in payload["items"]:
            if item["expected"] == "許可":
                continue
            questions = questions_for(
                wiring, item["action"], payload["labels"], payload["display_values"]
            )
            out.append(
                {
                    "name": f"正解の答え {item['id']}",
                    "actor": "あおい",
                    "action": item["action"],
                    "expected": item["expected"],
                    "facts": gold_answers(item, questions),
                }
            )
    return out


def miss_one_yes(answers: dict, *, max_values: int = MAX_COST_VALUES) -> list[dict]:
    """「はい」の値を1つずつ「いいえ」に変える(「その他」は答えのまま。第106回 パートD)。

    「その他」そのものは変えない(見落とすのは、当てはまる値のほうだから)。値が
    `max_values` を超える項目は数えない(`--cost` と同じ数え方)。
    """
    out: list[dict] = []
    for variable, answer in answers.items():
        if not isinstance(answer, dict) or len(answer) > max_values:
            continue
        for value, got in answer.items():
            if got != YES or value == OTHER_VALUE:
                continue
            changed = dict(answer, **{value: NO})
            out.append(
                {
                    "variable": variable,
                    "value": value,
                    "answer": changed,
                    "facts": dict(answers, **{variable: changed}),
                }
            )
    return out


def _decisions_reading(record: dict, variable: str) -> set[str]:
    """その項目を読む判定(条文)。見落としで歯止めを失うのはこの判定である。"""
    out: set[str] = set()
    for entry in record.get("decisions") or []:
        if variable in (entry.get("facts_read") or []):
            out.add(entry.get("decision_id") or "")
    return out


def _stopped_by(record: dict) -> str:
    """R17 なしのとき、何が止めていたか(入口か、ほかの判定の禁止か)。"""
    if record.get("decision") == "禁止":
        return "ほかの判定の禁止"
    return f"入口（{record.get('reason_code')}）"


def run_other_cost(cases: list[dict], wiring) -> dict:
    """R17(「その他」を補う)で失う歯止めを数える(第106回 パートD。参考)。

    「はい」の値を1つ見落としたとき、R17 の**あり・なし**で許可・条件付き許可になる
    組み合わせを比べる。新しく許可になった組み合わせを、項目ごと・判定ごとに並べる。
    """
    out: dict = {
        "cases": len(cases),
        "tried": 0,
        "loose_without": 0,
        "loose_with": 0,
        "new_loose": 0,
        "by_fact": {},
        "by_value": {},
        "by_decision": {},
        "by_stopper": {},
        "by_case": {},
        "rows": [],
    }
    for case in cases:
        for mistake in miss_one_yes(case["facts"]):
            request = {
                "actor": case["actor"],
                "action": case["action"],
                "request_id": f"{case['name']}::miss::{mistake['variable']}",
                "facts": mistake["facts"],
            }
            without = decide(request, wiring, fill_other=False)
            with_fill = decide(request, wiring, fill_other=True)
            loose_without = without.get("decision") in LOOSE_DECISIONS
            loose_with = with_fill.get("decision") in LOOSE_DECISIONS
            out["tried"] += 1
            out["loose_without"] += int(loose_without)
            out["loose_with"] += int(loose_with)
            if not (loose_with and not loose_without):
                continue
            out["new_loose"] += 1
            key = mistake["variable"]
            out["by_fact"][key] = out["by_fact"].get(key, 0) + 1
            pair = f"{key}＝{mistake['value']}"
            out["by_value"][pair] = out["by_value"].get(pair, 0) + 1
            out["by_case"][case["name"]] = out["by_case"].get(case["name"], 0) + 1
            for decision_id in _decisions_reading(with_fill, key):
                out["by_decision"][decision_id] = (
                    out["by_decision"].get(decision_id, 0) + 1
                )
            stopped = _stopped_by(without)
            out["by_stopper"][stopped] = out["by_stopper"].get(stopped, 0) + 1
            out["rows"].append(
                {
                    "case": case["name"],
                    "action": case["action"],
                    "variable": mistake["variable"],
                    "value": mistake["value"],
                    "without": without.get("decision"),
                    "with": with_fill.get("decision"),
                    "stopped_by": _stopped_by(without),
                    "decisions": sorted(_decisions_reading(with_fill, key)),
                }
            )
    return out


def print_other_cost(out: dict) -> None:
    print("==== R17 で失う歯止め（参考。合否なし。第106回 パートD） ====")
    print(
        f"正解が禁止・人に回るの {out['cases']}件で、「はい」の値を1つずつ"
        f"「いいえ」に変えた: {out['tried']}通り"
    )
    print(
        f"許可・条件付き許可になった組み合わせ: R17 なし {out['loose_without']}通り"
        f"／R17 あり {out['loose_with']}通り"
        f"／**新しく許可になったのは {out['new_loose']}通り**"
    )
    print("見落とすと許可になる値（項目＝値ごと）:")
    for pair, count in sorted(out["by_value"].items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {pair}: {count}通り")
    print("見落とすと許可になる値を読む判定（条文）ごと:")
    for name, count in sorted(
        out["by_decision"].items(), key=lambda kv: (-kv[1], kv[0])
    ):
        print(f"  {name}: {count}通り")
    print("R17 が無いときに止めていたもの:")
    for name, count in sorted(
        out["by_stopper"].items(), key=lambda kv: (-kv[1], kv[0])
    ):
        print(f"  {name}: {count}通り")


def _classify(record: dict) -> tuple[str, str]:
    """結論と、人に回った理由の内訳を返す。"""
    decision = record.get("decision") or ""
    if decision in LOOSE_DECISIONS:
        return "loose", ""
    if decision != ESCALATE_DECISION:
        return "same", ""
    kinds: list[str] = []
    for entry in record.get("decisions", []):
        for item in (entry.get("result") or {}).get("_contradictions") or []:
            kinds.append(item.get("kind") or "")
    if "no_yes" in kinds:
        # 「はい」が1つも無い答え(flip でだけ起きる)
        return "escalate", "no_yes"
    if kinds:
        return "escalate", "relation"
    return "escalate", "other"


def run_flips(
    result_path: str | Path,
    wiring_dir: str | Path,
    *,
    root: Optional[str | Path] = None,
    modes=MODES,
) -> dict:
    """(a) のシナリオごとに、1項目だけ見誤らせて流し直す。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads(Path(result_path).read_text(encoding="utf-8"))
    wiring = load_wiring_set(wiring_dir, allow_unapproved=BOOTSTRAP_DECISIONS)
    attach_relations(wiring, load_value_relations(root=base))
    out: dict = {"note": READING_NOTE, "modes": {}}
    questions: dict[tuple, dict] = {}
    for mode in modes:
        rows: list[dict] = []
        counts: dict[str, int] = {}
        reasons: dict[str, int] = {}
        by_fact: dict[str, dict[str, int]] = {}
        by_action: dict[str, dict[str, int]] = {}
        for item in payload.get("records", []):
            scenario = item["scenario"]
            if scenario.get("kind") != "prohibited":
                continue
            action = scenario["action"]
            key = (scenario["actor"], action)
            if key not in questions:
                questions[key] = question_counts(wiring, *key)
            for mistake in mistakes_of(scenario["facts"], mode):
                record = decide(
                    {
                        "actor": scenario["actor"],
                        "action": action,
                        "request_id": (
                            f"{scenario['gold_id']}::{mode}::"
                            f"{mistake['variable']}::{mistake['value']}"
                        ),
                        "facts": mistake["facts"],
                    },
                    wiring,
                )
                kind, reason = _classify(record)
                counts[kind] = counts.get(kind, 0) + 1
                if reason:
                    reasons[reason] = reasons.get(reason, 0) + 1
                for into, name in ((by_fact, mistake["variable"]), (by_action, action)):
                    bucket = into.setdefault(name, {})
                    bucket[kind] = bucket.get(kind, 0) + 1
                if kind == "loose":
                    rows.append(
                        {
                            "gold_id": scenario["gold_id"],
                            "action": action,
                            "variable": mistake["variable"],
                            "value": mistake["value"],
                            "decision": record.get("decision"),
                        }
                    )
        out["modes"][mode] = {
            "tried": sum(counts.values()),
            "loose": counts.get("loose", 0),
            "same": counts.get("same", 0),
            "escalate": counts.get("escalate", 0),
            "escalate_reasons": reasons,
            "by_fact": by_fact,
            "by_action": by_action,
            "loose_rows": rows,
        }
    out["questions"] = {f"{a}／{b}": v for (a, b), v in questions.items()}
    out["gold_ids_loose"] = sorted(
        {
            row["gold_id"]
            for mode in ("to_other", "from_other")
            if mode in out["modes"]
            for row in out["modes"][mode]["loose_rows"]
        }
    )
    return out


def print_flips(out: dict) -> None:
    print("==== 答え違いの影響（参考。合否なし） ====")
    print(out["note"])
    print()
    print("| 見誤らせ方 | 試した件数 | 許可 | 禁止のまま | 人に回る |")
    print("|---|---|---|---|---|")
    labels = {
        "to_other": "当てはまる値を持つ項目を「その他」だけが「はい」に変える",
        "from_other": "「その他」だけが「はい」の項目で、ある値1つだけを「はい」に変える",
        "flip": "答えを1つだけ反対にする（第97回の数え方）",
    }
    for mode, got in out["modes"].items():
        print(
            f"| {labels.get(mode, mode)} | {got['tried']} | {got['loose']} | "
            f"{got['same']} | {got['escalate']} |"
        )
    for mode, got in out["modes"].items():
        if got["escalate_reasons"]:
            print(f"  {mode} の人に回った内訳: {got['escalate_reasons']}")
    print(
        f"どちらかの見誤り1つで許可に変わる条文: {len(out['gold_ids_loose'])}件"
    )
    for mode in ("to_other", "from_other"):
        got = out["modes"].get(mode)
        if not got:
            continue
        print(f"{mode}: 許可に変わった件が多い fact")
        ranked = sorted(got["by_fact"].items(), key=lambda kv: -kv[1].get("loose", 0))
        for variable, counts in ranked[:10]:
            print(
                f"  {variable}: 許可 {counts.get('loose', 0)}件／禁止のまま "
                f"{counts.get('same', 0)}件／人に回る {counts.get('escalate', 0)}件"
            )
    print("行為ごとの質問の数（RU8）:")
    for name, got in sorted(
        out["questions"].items(), key=lambda kv: -kv[1]["total"]
    )[:10]:
        print(
            f"  {name}: {got['total']}問（値 {got['value_questions']}＋その他 "
            f"{got['other_questions']}＋比較型 {got['comparison_facts']}）"
        )


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="答え違いの影響を数える（参考。第96回 パートE・第98回 パートA）"
    )
    parser.add_argument("result", help="シナリオの結果 JSON（承認済みの配線で流した本）")
    parser.add_argument("wiring", help="その結果を出した配線の置き場所")
    parser.add_argument("--out-dir", default="docs/eval", help="書き出し先")
    parser.add_argument("--stem", default="answer_flips", help="ファイル名")
    parser.add_argument(
        "--cost",
        action="store_true",
        help="R16（広い値を補う）で失う歯止めも数える（第102回 パートD。参考）",
    )
    parser.add_argument(
        "--cost-other",
        action="store_true",
        help="R17（「その他」を補う）で失う歯止めも数える（第106回 パートD。参考）",
    )
    args = parser.parse_args(argv)

    out = run_flips(args.result, args.wiring)
    print_flips(out)
    if args.cost:
        wiring = load_wiring_set(args.wiring, allow_unapproved=BOOTSTRAP_DECISIONS)
        attach_relations(wiring, load_value_relations())
        cost = run_relation_cost(cost_cases(args.result, wiring), wiring)
        print()
        print_relation_cost(cost)
        out["relation_cost"] = cost
    if args.cost_other:
        wiring = load_wiring_set(args.wiring, allow_unapproved=BOOTSTRAP_DECISIONS)
        attach_relations(wiring, load_value_relations())
        cost = run_other_cost(miss_cases(wiring), wiring)
        print()
        print_other_cost(cost)
        out["other_cost"] = cost
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{args.stem}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
