"""人が確認する値の組の一覧を作る(R9。第94回 パートD)。

同じ行為で評価される表(継承を含む)の間で、**同じ fact を違う語で挙げている**組を
機械的に並べる。関係の案(別物・同義・重なる)は**書かない**。案は2案で作り、
Kazuhiro さんが承認する(運用メモ3章・S1)。

- 組は「fact・値1・値2」。順序は問わないので、組ごとに1行にまとめる
- それぞれの値について、挙げた条文の ID と、本文の該当箇所(第2要素の正解の `quote`)
- 「確認が済むと通るようになるシナリオの件数」は、承認済みの正解の表で流した
  シナリオ(R8 の本)で、その組が未確認のために人に回った件の数
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from src.stage3_frontstage.run_frontstage import REGISTRY_PATH, RUN_SETS, load_run_items
from src.stage3_frontstage.run_level_eval import compose_ledger, load_compose_entries
from src.stage3_generate.ir_schema import OTHER_VALUE
from src.stage3_generate.registry import Registry


def quote_index(root: Optional[str | Path] = None, sets=RUN_SETS) -> dict:
    """gold_id -> fact -> 値 -> 本文の該当箇所(第2要素の正解の `quote`)。"""
    base = Path(root) if root is not None else Path(".")
    out: dict[str, dict[str, dict[str, str]]] = {}
    for item in load_run_items(sets, root=base):
        gold = item["gold"]
        quotes: dict[str, dict[str, str]] = {}
        fact_gold = gold.get("fact_gold") or {}
        for fact in fact_gold.get("facts") or []:
            for value in fact.get("values") or []:
                quotes.setdefault(fact["variable"], {})[value["value"]] = value.get(
                    "quote", ""
                )
        # 正解 IR の件は fact_gold を持たないので、evidence から拾う(同じ承認済みの
        # 正解の中の「値 -> 条文の該当箇所」である)
        for entry in (gold.get("evidence") or {}).get("possible_values") or []:
            if entry.get("fact") and entry.get("value"):
                quotes.setdefault(entry["fact"], {}).setdefault(
                    entry["value"], entry.get("quote", "")
                )
        facts = (gold.get("ir") or {}).get("facts") or {}
        for fact in facts.get("new_facts") or []:
            for value in fact.get("possible_values") or []:
                quotes.setdefault(fact["variable"], {}).setdefault(value, "")
        out[gold["gold_id"]] = quotes
    return out


def pairs_to_confirm(
    entries: list[dict], ancestors, *, root: Optional[str | Path] = None
) -> list[dict]:
    """確認が要る値の組を並べる(宣言順)。"""
    by_action: dict[tuple, list[dict]] = {}
    for entry in entries:
        by_action.setdefault((entry["actor"], entry["action"]), []).append(entry)
    quotes = quote_index(root)
    pairs: dict[tuple, dict] = {}
    for entry in entries:
        group = list(by_action.get((entry["actor"], entry["action"]), []))
        for ancestor in ancestors(entry["action"]):
            group.extend(by_action.get((entry["actor"], ancestor), []))
        mine = {c.variable: list(c.values) for c in entry["columns"]}
        for other in group:
            if other["gold_id"] == entry["gold_id"]:
                continue
            for column in other["columns"]:
                listed = mine.get(column.variable)
                if listed is None:
                    continue
                for value in column.values:
                    if value in listed or value == OTHER_VALUE:
                        continue
                    for counterpart in listed:
                        if counterpart == OTHER_VALUE or counterpart == value:
                            continue
                        key = (
                            column.variable,
                            min(value, counterpart),
                            max(value, counterpart),
                        )
                        if key in pairs:
                            continue
                        pairs[key] = {
                            "variable": column.variable,
                            "value_a": value,
                            "clause_a": other["gold_id"],
                            "clause_ref_a": other["clause_ref"],
                            "quote_a": (quotes.get(other["gold_id"], {}).get(
                                column.variable, {}
                            ) or {}).get(value, ""),
                            "value_b": counterpart,
                            "clause_b": entry["gold_id"],
                            "clause_ref_b": entry["clause_ref"],
                            "quote_b": (quotes.get(entry["gold_id"], {}).get(
                                column.variable, {}
                            ) or {}).get(counterpart, ""),
                            "scenarios_blocked": 0,
                            "scenario_names": [],
                        }
    return list(pairs.values())


def count_blocked(pairs: list[dict], result_path: str | Path) -> list[dict]:
    """シナリオの結果から、その組が未確認のために人に回った件を数える。"""
    payload = json.loads(Path(result_path).read_text(encoding="utf-8"))
    # 組は順序を問わないので、索引も引き当ても (min, max) の順にそろえる
    # (第94回は索引だけ (value_a, value_b) の順で作っていたため、順が逆の21組が
    # 見つからず0件と数えていた。第96回 パートB5)
    index = {
        (p["variable"], min(p["value_a"], p["value_b"]), max(p["value_a"], p["value_b"])): p
        for p in pairs
    }
    for item in payload.get("records", []):
        scenario, record = item["scenario"], item["record"]
        name = f"{scenario.get('gold_id')} {scenario.get('name')}"
        seen: set[tuple] = set()
        for evaluated in record.get("decisions", []):
            for blocked in (evaluated.get("result") or {}).get(
                "_unconfirmed_values", []
            ):
                variable = blocked.get("variable")
                value = blocked.get("value")
                for counterpart in blocked.get("unconfirmed_with") or []:
                    key = (
                        variable,
                        min(value, counterpart),
                        max(value, counterpart),
                    )
                    pair = index.get(key)
                    if pair is None or key in seen:
                        continue
                    seen.add(key)
                    pair["scenarios_blocked"] += 1
                    if len(pair["scenario_names"]) < 5:
                        pair["scenario_names"].append(name)
    return pairs


def as_markdown(pairs: list[dict]) -> str:
    """人が読む表(関係の案は書かない)。"""
    lines = [
        "# 人が確認する値の組（R9。第94回 パートD）",
        "",
        "同じ行為で評価される表の間で、同じ fact を違う語で挙げている組である。",
        "**関係の案（別物・同義・重なる）はここには書かない。**案は2案で作り、",
        "Kazuhiro さんが承認する（運用メモ3章・S1）。",
        "",
        f"組の件数: **{len(pairs)}件**",
        "",
        "| # | fact | 値1 | 値1の条文 | 値1の該当箇所 | 値2 | 値2の条文 | 値2の該当箇所 | 確認で通るシナリオ |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for index, pair in enumerate(
        sorted(pairs, key=lambda p: (-p["scenarios_blocked"], p["variable"])), 1
    ):
        lines.append(
            f"| {index} | `{pair['variable']}` | {pair['value_a']} | "
            f"{pair['clause_a']} | {pair['quote_a'] or '—'} | {pair['value_b']} | "
            f"{pair['clause_b']} | {pair['quote_b'] or '—'} | "
            f"{pair['scenarios_blocked']}件 |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="人が確認する値の組を並べる（R9。関係の案は書かない）"
    )
    parser.add_argument(
        "--result",
        default="out/runtime94/runtime_scenarios_dev37.json",
        help="シナリオの結果（承認済みの正解の表で流した本）",
    )
    parser.add_argument("--out-dir", default="docs/eval", help="書き出し先")
    parser.add_argument("--stem", default="value_pairs_to_confirm", help="ファイル名")
    args = parser.parse_args(argv)

    registry = Registry.load(REGISTRY_PATH)
    entries = load_compose_entries(registry)
    ledger = compose_ledger(registry, entries)
    parents = {a["name"]: a.get("parent") for a in ledger}

    def ancestors(action: str) -> list[str]:
        out: list[str] = []
        seen = {action}
        current = parents.get(action)
        while current and current not in seen:
            out.append(current)
            seen.add(current)
            current = parents.get(current)
        return out

    pairs = pairs_to_confirm(entries, ancestors)
    if Path(args.result).exists():
        pairs = count_blocked(pairs, args.result)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{args.stem}.json"
    json_path.write_text(
        json.dumps(
            {"pairs": pairs, "count": len(pairs)}, ensure_ascii=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    md_path = out_dir / f"{args.stem}.md"
    md_path.write_text(as_markdown(pairs), encoding="utf-8")
    blocked = sum(1 for p in pairs if p["scenarios_blocked"])
    print(f"確認が要る値の組: {len(pairs)}件（いまシナリオを止めている組 {blocked}件）")
    for pair in sorted(pairs, key=lambda p: -p["scenarios_blocked"])[:10]:
        print(
            f"  {pair['variable']}: {pair['value_a']}（{pair['clause_a']}） / "
            f"{pair['value_b']}（{pair['clause_b']}）"
            f" → {pair['scenarios_blocked']}件"
        )
    print(f"結果: {json_path} / {md_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
