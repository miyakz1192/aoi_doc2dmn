"""答えを1つ間違えたときの影響を数える(参考。第96回 パートE。RU1・RU6・RU7)。

(a) 禁止になるシナリオごとに、**答えを1つだけ反対にして**(「はい」⇔「いいえ」)
流し直し、結論が許可に変わる件を数える。どの項目をマスタから取るべきか(RU6)を
決める材料である。合否は付けない。

- 反対にすると矛盾の確かめ(R12)で人に回る件は、**分けて数える**(危なさが違う。
  人に回れば自動では通らない)
- 行為ごとの質問の数(値の数と、「その他」の数)も出す(RU8)
"""
from __future__ import annotations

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

#: 1つ反対にすると自動で通ってしまう結論
LOOSE_DECISIONS = ("許可", "条件付き許可")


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


def flip_one(answers: dict, variable: str, value: str) -> dict:
    """答えを1つだけ反対にする(「はい」⇔「いいえ」)。"""
    answer = dict(answers[variable])
    answer[value] = NO if answer[value] == YES else YES
    return dict(answers, **{variable: answer})


def run_flips(
    result_path: str | Path,
    wiring_dir: str | Path,
    *,
    root: Optional[str | Path] = None,
) -> dict:
    """(a) のシナリオごとに、答えを1つ反対にして流し直す。"""
    base = Path(root) if root is not None else Path(".")
    payload = json.loads(Path(result_path).read_text(encoding="utf-8"))
    wiring = load_wiring_set(wiring_dir, allow_unapproved=BOOTSTRAP_DECISIONS)
    attach_relations(wiring, load_value_relations(root=base))
    rows: list[dict] = []
    by_fact: dict[str, dict[str, int]] = {}
    by_action: dict[str, dict[str, int]] = {}
    for item in payload.get("records", []):
        scenario = item["scenario"]
        if scenario.get("kind") != "prohibited":
            continue
        answers = scenario["facts"]
        action = scenario["action"]
        for variable, answer in answers.items():
            if not isinstance(answer, dict):
                continue  # 比較型は値を1つ答えるので、反対にする意味がない
            for value in answer:
                if answer[value] not in (YES, NO):
                    continue
                flipped = flip_one(answers, variable, value)
                record = decide(
                    {
                        "actor": scenario["actor"],
                        "action": action,
                        "request_id": (
                            f"{scenario['gold_id']}::flip::{variable}::{value}"
                        ),
                        "facts": flipped,
                    },
                    wiring,
                )
                decision = record.get("decision") or ""
                contradiction = decision == ESCALATE_DECISION and any(
                    (e.get("result") or {}).get("_contradictions")
                    for e in record.get("decisions", [])
                )
                kind = (
                    "loose"
                    if decision in LOOSE_DECISIONS
                    else "contradiction"
                    if contradiction
                    else "escalate"
                    if decision == ESCALATE_DECISION
                    else "same"
                )
                counts = by_fact.setdefault(variable, {})
                counts[kind] = counts.get(kind, 0) + 1
                per_action = by_action.setdefault(action, {})
                per_action[kind] = per_action.get(kind, 0) + 1
                if kind == "loose":
                    rows.append(
                        {
                            "gold_id": scenario["gold_id"],
                            "action": action,
                            "variable": variable,
                            "value": value,
                            "from": answer[value],
                            "decision": decision,
                        }
                    )
    questions = {}
    for item in payload.get("records", []):
        scenario = item["scenario"]
        key = (scenario["actor"], scenario["action"])
        if key in questions:
            continue
        questions[key] = question_counts(wiring, *key)
    return {
        "flips": sum(sum(v.values()) for v in by_fact.values()),
        "loose": sum(v.get("loose", 0) for v in by_fact.values()),
        "contradiction": sum(v.get("contradiction", 0) for v in by_fact.values()),
        "escalate": sum(v.get("escalate", 0) for v in by_fact.values()),
        "by_fact": by_fact,
        "by_action": by_action,
        "questions": {f"{a}／{b}": v for (a, b), v in questions.items()},
        "loose_rows": rows,
    }


def print_flips(out: dict) -> None:
    print("==== 答えを1つ間違えたときの影響（参考。合否なし） ====")
    print(
        f"反対にした答え: {out['flips']}件／そのうち許可・条件付き許可に変わった件 "
        f"**{out['loose']}件**／矛盾として人に回った件 {out['contradiction']}件／"
        f"ほかの理由で人に回った件 {out['escalate']}件"
    )
    print("fact ごと（許可に変わった件が多い順）:")
    ranked = sorted(
        out["by_fact"].items(), key=lambda kv: -kv[1].get("loose", 0)
    )
    for variable, counts in ranked[:15]:
        print(
            f"  {variable}: 許可 {counts.get('loose', 0)}件／矛盾 "
            f"{counts.get('contradiction', 0)}件／人に回る {counts.get('escalate', 0)}件"
            f"／変わらない {counts.get('same', 0)}件"
        )
    print("行為ごと（許可に変わった件が多い順）:")
    for action, counts in sorted(
        out["by_action"].items(), key=lambda kv: -kv[1].get("loose", 0)
    )[:15]:
        questions = out["questions"].get(f"あおい／{action}") or {}
        print(
            f"  {action}: 許可 {counts.get('loose', 0)}件／矛盾 "
            f"{counts.get('contradiction', 0)}件／質問 {questions.get('total', '-')}問"
            f"（値 {questions.get('value_questions', '-')}＋その他 "
            f"{questions.get('other_questions', '-')}＋比較型 "
            f"{questions.get('comparison_facts', '-')}）"
        )


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="答えを1つ間違えたときの影響を数える（参考。第96回 パートE）"
    )
    parser.add_argument("result", help="シナリオの結果 JSON（承認済みの配線で流した本）")
    parser.add_argument("wiring", help="その結果を出した配線の置き場所")
    parser.add_argument("--out-dir", default="docs/eval", help="書き出し先")
    parser.add_argument("--stem", default="answer_flips", help="ファイル名")
    args = parser.parse_args(argv)

    out = run_flips(args.result, args.wiring)
    print_flips(out)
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
