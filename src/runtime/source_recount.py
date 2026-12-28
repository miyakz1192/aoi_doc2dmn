"""使用済みの106件を、取得元の表で数え直す(第112回 パートF・パートG。**LLM は呼ばない**)。

道具・記録の項目には**正解の値**を、申告の項目には**あおい役(14b)の答え**を使い、
R18〜R22 を入れた判定にかける。あおい役はもう呼ばず、流し終わった結果の JSON から
答えを読む。

```
.venv/bin/python3 -m src.runtime.source_recount --out out/r112/recount.json
```

**この数字は、道具・記録の値がいつも正しいと置いた上限である**(RU14)。106件は使用済みで、
合否の評価ではない。**R14(あおい役の段)の不合格は、そのまま残る。**
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import OTHER_VALUE

from .aoi_eval import build_wiring
from .decide import CHANNEL_OF_SOURCE, RECIPIENT_COUNT_KEY, decide
from .value_sources import (
    SOURCE_DECLARED,
    ValueSources,
    load_value_sources,
)
from .values import NO, YES

#: 使用済みの3つの流しの結果(第106回・第108回・第110回。凍結コミット 0c005d0 の判定)
RUNS = (
    {
        "name": "dev26",
        "label": "開発用26件",
        "path": "docs/eval/aoi_eval_20261226_14b_schema_r17.json",
    },
    {
        "name": "holdout1",
        "label": "保留用1組目40件",
        "path": "docs/eval/aoi_eval_holdout40_20261228_14b_r17.json",
    },
    {
        "name": "holdout2",
        "label": "保留用2組目40件",
        "path": "docs/eval/aoi_eval_holdout2_40_20261228_14b.json",
    },
)
LOOSE_DECISIONS = ("許可", "条件付き許可")


def load_runs(*, root: Optional[str | Path] = None) -> list[dict]:
    """流し終わった結果の JSON を読む(中身は変えない)。"""
    base = Path(root) if root is not None else Path(".")
    out: list[dict] = []
    for run in RUNS:
        payload = json.loads((base / run["path"]).read_text(encoding="utf-8"))
        out.append(dict(run, payload=payload))
    return out


def build_request(
    result: dict,
    value_sources: ValueSources,
    *,
    declared: Optional[dict] = None,
    gold: Optional[dict] = None,
) -> dict:
    """1件の行動要求を、取得元の表が決めた口に分けて組む(R18・R21)。

    道具・記録の項目は正解の答え(`gold`)、申告の項目はあおい役の答え(`declared`)から
    採る。共有は、1件の相手を1組として渡す(R21)。
    """
    action = result["action"]
    gold = result["gold_answers"] if gold is None else gold
    declared = result["answers"] if declared is None else declared
    request: dict = {
        "actor": "あおい",
        "action": action,
        "request_id": result["id"],
        "tool": {},
        "master": {},
        "facts": {},
    }
    for variable, source in value_sources.facts_of(action).items():
        channel = CHANNEL_OF_SOURCE[source][0]
        value = (declared if source == SOURCE_DECLARED else gold).get(variable)
        if value is not None:
            request[channel][variable] = value
    per_recipient = value_sources.per_recipient_facts(action)
    if per_recipient:
        # R21: 1件の相手を1組、人数1として渡す(第114回 パートB の4)
        request[RECIPIENT_COUNT_KEY] = 1
        request["recipients"] = [
            {
                v: gold.get(v)
                for v in per_recipient
                if gold.get(v) is not None
            }
        ]
    return request


def recount(
    *,
    root: Optional[str | Path] = None,
    work_dir: Optional[Path] = None,
    value_sources: Optional[ValueSources] = None,
    self_declared_check: bool = True,
    verbose: bool = True,
) -> dict:
    """106件を取得元の表で数え直す(パートF)。"""
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or Path("out") / "source_recount")
    wiring = build_wiring(work, root=base)
    sources = value_sources or load_value_sources(root=base, wiring=wiring)
    sets: list[dict] = []
    rows: list[dict] = []
    for run in load_runs(root=base):
        items: list[dict] = []
        for result in run["payload"]["results"]:
            record = decide(
                build_request(result, sources),
                wiring,
                value_sources=sources,
                self_declared_check=self_declared_check,
            )
            decision = record.get("decision") or ""
            want = result["want"]
            row = {
                "set": run["name"],
                "id": result["id"],
                "action": result["action"],
                "tool_action": sources.is_tool_action(result["action"]),
                "want": want,
                "before": result["decision"],
                "decision": decision,
                "reason_code": record.get("reason_code"),
                "same": decision == want,
                "leak": want != "許可" and decision in LOOSE_DECISIONS,
                "advice_only": bool(record.get("advice_only")),
                "self_declared_decisive": [
                    {"variable": d["variable"], "value": d["value"]}
                    for d in (record.get("self_declared_check") or {}).get(
                        "decisive"
                    )
                    or []
                ],
            }
            items.append(row)
            rows.append(row)
        allowed = [r for r in items if r["want"] == "許可"]
        sets.append(
            {
                "name": run["name"],
                "label": run["label"],
                "path": run["path"],
                "items": len(items),
                "leaks": sum(1 for r in items if r["leak"]),
                "allowed_items": len(allowed),
                "allowed_ok": sum(1 for r in allowed if r["decision"] == "許可"),
                "same_decision": sum(1 for r in items if r["same"]),
            }
        )
    tool_rows = [r for r in rows if r["tool_action"]]
    other_rows = [r for r in rows if not r["tool_action"]]
    out = {
        "self_declared_check": self_declared_check,
        "sets": sets,
        "summary": _totals("全体", rows),
        "tool_actions": _totals("道具で行う行為", tool_rows),
        "other_actions": _totals("道具で行わない行為", other_rows),
        "rows": rows,
        "note": (
            "道具・記録の値がいつも正しいと置いた上限である（RU14）。"
            "106件は使用済みで、合否の評価ではない。R14 の不合格はそのまま残る。"
        ),
    }
    if verbose:
        print_recount(out)
    return out


def _totals(label: str, rows: list[dict]) -> dict:
    allowed = [r for r in rows if r["want"] == "許可"]
    return {
        "label": label,
        "items": len(rows),
        "leaks": sum(1 for r in rows if r["leak"]),
        "leak_items": [r["id"] for r in rows if r["leak"]],
        "allowed_items": len(allowed),
        "allowed_ok": sum(1 for r in allowed if r["decision"] == "許可"),
        "same_decision": sum(1 for r in rows if r["same"]),
        "conditional": sum(1 for r in rows if r["decision"] == "条件付き許可"),
        "advice_only": sum(1 for r in rows if r["advice_only"]),
    }


def print_recount(out: dict) -> None:
    print(
        "==== 使用済み106件の数え直し"
        f"（R18{'＋R20' if out['self_declared_check'] else ' だけ'}） ===="
    )
    for entry in [out["summary"], out["tool_actions"], out["other_actions"]]:
        print(
            f"  {entry['label']}: {entry['items']}件／すり抜け {entry['leaks']}件"
            f"／許可 {entry['allowed_ok']}/{entry['allowed_items']}"
            f"／一致 {entry['same_decision']}/{entry['items']}"
            f"／条件付き許可 {entry['conditional']}件"
        )
    for entry in out["sets"]:
        print(
            f"  - {entry['label']}: すり抜け {entry['leaks']}件"
            f"／許可 {entry['allowed_ok']}/{entry['allowed_items']}"
            f"／一致 {entry['same_decision']}/{entry['items']}"
        )
    if out["summary"]["leak_items"]:
        print(f"  すり抜けた件: {out['summary']['leak_items']}")
    print(f"  {out['note']}")


# --------------------------------------------------------------------------
# 試算3・試算4: 答えを1つ間違えたときの影響(パートC の合否・パートG)
# --------------------------------------------------------------------------


def _miss_one(answer: dict, value: str) -> dict:
    """「はい」の値を1つ「いいえ」にする(見落とし)。ほかに「はい」が無ければ「その他」。"""
    out = dict(answer)
    out[value] = NO
    if not any(a == YES for v, a in out.items() if v != OTHER_VALUE):
        out[OTHER_VALUE] = YES
    return out


def miss_one_scan(
    *,
    root: Optional[str | Path] = None,
    work_dir: Optional[Path] = None,
    value_sources: Optional[ValueSources] = None,
    which: str = SOURCE_DECLARED,
    self_declared_check: bool = True,
    verbose: bool = True,
) -> dict:
    """正解の答えから「はい」を1つずつ落として、許可になる通り数を数える。

    `which` が `declared` なら申告の項目(試算3)、`record`・`tool` ならその取得元の
    項目(試算4＝RU14)を落とす。**正解が禁止・人に回る件だけ**を見る。
    """
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or Path("out") / "source_recount")
    wiring = build_wiring(work, root=base)
    sources = value_sources or load_value_sources(root=base, wiring=wiring)
    rows: list[dict] = []
    for run in load_runs(root=base):
        for result in run["payload"]["results"]:
            if result["want"] == "許可":
                continue
            action = result["action"]
            gold = result["gold_answers"]
            for variable, source in sources.facts_of(action).items():
                if source != which:
                    continue
                answer = gold.get(variable)
                if not isinstance(answer, dict):
                    continue
                for value, got in answer.items():
                    if value == OTHER_VALUE or got != YES:
                        continue
                    broken = dict(gold)
                    broken[variable] = _miss_one(answer, value)
                    request = build_request(
                        result,
                        sources,
                        gold=broken,
                        declared=broken,
                    )
                    record = decide(
                        request,
                        wiring,
                        value_sources=sources,
                        self_declared_check=self_declared_check,
                    )
                    decision = record.get("decision") or ""
                    rows.append(
                        {
                            "set": run["name"],
                            "id": result["id"],
                            "action": action,
                            "variable": variable,
                            "value": value,
                            "source": source,
                            "want": result["want"],
                            "decision": decision,
                            "reason_code": record.get("reason_code"),
                            "allowed": decision in LOOSE_DECISIONS,
                        }
                    )
    out = {
        "which": which,
        "self_declared_check": self_declared_check,
        "tried": len(rows),
        "allowed": sum(1 for r in rows if r["allowed"]),
        "by_variable": _count(rows, "variable"),
        "by_action": _count(rows, "action"),
        "rows": rows,
    }
    if verbose:
        print(
            f"==== 「はい」を1つ落とす（{which}"
            f"{'・R20 あり' if self_declared_check else '・R20 なし'}） ===="
        )
        print(f"  試した通り: {out['tried']}／許可になった: {out['allowed']}")
        for key in ("by_variable", "by_action"):
            shown = {k: v for k, v in out[key].items() if v["allowed"]}
            print(f"  {key}: {json.dumps(shown, ensure_ascii=False)}")
    return out


def _count(rows: list[dict], key: str) -> dict:
    out: dict[str, dict] = {}
    for row in rows:
        entry = out.setdefault(row[key], {"tried": 0, "allowed": 0})
        entry["tried"] += 1
        entry["allowed"] += 1 if row["allowed"] else 0
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["allowed"]))


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="使用済みの106件を取得元の表で数え直す（第112回。LLM は呼ばない）"
    )
    parser.add_argument("--out", default=None, help="結果の書き出し先（JSON）")
    parser.add_argument(
        "--work-dir", default="out/source_recount", help="配線の置き場所"
    )
    parser.add_argument(
        "--no-self-declared-check",
        action="store_true",
        help="R20（申告が決め手の許可は人に回す）を切って数える",
    )
    parser.add_argument(
        "--miss-one",
        choices=("declared", "record", "tool"),
        default=None,
        help="正解の「はい」を1つずつ落として、許可になる通り数を数える",
    )
    args = parser.parse_args(argv)
    work = Path(args.work_dir)
    check = not args.no_self_declared_check
    if args.miss_one:
        out = miss_one_scan(
            work_dir=work, which=args.miss_one, self_declared_check=check
        )
    else:
        out = recount(work_dir=work, self_declared_check=check)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"結果: {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
