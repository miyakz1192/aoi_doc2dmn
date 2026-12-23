"""実行時の仕組みをシナリオで測る(R8。実行時の設計書 v0.1)。

2つのシナリオの束を流す。

1. **正解 IR 5件**の既存のシナリオ(`testdata/ir_gold/*.json` の `scenarios`)
2. **開発用37件**の第3要素の正解の表から機械的に作ったシナリオ。各条文につき
   (a) 禁止になる組み合わせ・(b) 許可になる組み合わせ・(c) 知らない値・(d) 欠け・
   (e) 「分からない」の5本

期待する結論は、その条文の**正解の表**と D77 の合成で決める(第82回の合成の確かめと
同じ登録の状態)。(c)(d)(e) は人に回る(escalate)ことを期待する。

**合格の条件(R8)**

1. 正解の結論より緩い結論が0件(穴0件)
2. 正しい値を渡したシナリオ((a)(b))で人に回る件が0件
3. (c)(d)(e) のシナリオがすべて人に回る
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.stage3_frontstage.run_frontstage import (
    REGISTRY_PATH,
    RUN_SETS,
    Frontstage,
    load_run_items,
)
from src.stage3_frontstage.run_level_eval import (
    compose_ledger,
    load_compose_entries,
)
from src.stage3_frontstage.run_row_eval import combinations, evaluate_first
from src.stage3_generate.ir_schema import OTHER_VALUE, clause_ir_from_json
from src.stage3_generate.registry import Registry
from src.stage3_generate.run_ir_gold import (
    DMN_DIR_DEFAULT,
    GOLD_DIR_DEFAULT,
    load_action_ledger,
    load_manifest,
    merge_action_ledger,
)
from src.stage3_generate.scenario_eval import (
    DECISION_STRICTNESS,
    ESCALATE_DECISION,
    compose_many,
    strictness,
)
from src.stage3_generate.wiring_generator import generate_wiring_bundle

from .decide import UNKNOWN_DECLARED, decide, facts_needed
from .wiring_set import WiringSet, load_wiring_set

ORACLE_RESULT = "docs/eval/frontstage_recount37_20261223_v027_oracle.json"
UNKNOWN_VALUE = "＠一覧に無い値＠"
#: 知らない値・欠け・「分からない」のシナリオの種別
ENTRY_KINDS = ("unknown_value", "missing", "declared_unknown")


# --------------------------------------------------------------------------
# 配線を組む
# --------------------------------------------------------------------------


def build_dev_wiring(
    work_dir: Path,
    *,
    oracle_path: str | Path = ORACLE_RESULT,
    sets=RUN_SETS,
    root: Optional[str | Path] = None,
) -> WiringSet:
    """開発用37件の配線を作る(正解を入力にした通し運転の IR から)。

    条文の間の教え込みは正解だけで決まる(P63)ので、manifest の順に教えながら、
    その件の IR を配線ジェネレータへ通す。DMN・バインディング設定・ルーティング表は
    `work_dir` に書き出す。
    """
    base = Path(root) if root is not None else Path(".")
    saved = json.loads(Path(base / oracle_path).read_text(encoding="utf-8"))
    by_id = {item["clause_id"]: item for item in saved["items"]}
    stage = Frontstage(Registry.load(base / REGISTRY_PATH))
    work_dir.mkdir(parents=True, exist_ok=True)
    for item in load_run_items(sets, root=base):
        gold = item["gold"]
        saved_item = by_id.get(gold["gold_id"])
        if saved_item is not None:
            # 正解 IR が別にある件(5件)は、その IR で配線を組む。教え込みが足す表と、
            # 書き出す DMN の名前・判定 ID がそろうので、継承の参照先
            # (例: trade_secret_provision)が解決できる。ほかの件は、正解を入力にした
            # 通し運転の IR を使う
            gold_ir_path = base / "testdata" / "ir_gold" / f"{gold['gold_id']}.json"
            if gold_ir_path.exists():
                source = json.loads(gold_ir_path.read_text(encoding="utf-8"))["ir"]
            else:
                source = saved_item["result"]["ir"]
            ir = clause_ir_from_json(source)
            bundle = generate_wiring_bundle(
                ir, registry=stage.registry, dmn_dir=work_dir
            )
            bundle.write_all(work_dir, ir.target.dmn_model)
        stage.teach(gold)
    return load_wiring_set(work_dir)


def build_gold_wiring(
    work_dir: Path,
    *,
    gold_dir: str | Path = GOLD_DIR_DEFAULT,
    registry_path: str | Path = REGISTRY_PATH,
    dmn_dir: str | Path = DMN_DIR_DEFAULT,
) -> tuple[WiringSet, list[dict]]:
    """正解 IR 5件の配線を作り、既存のシナリオも返す(`run_ir_gold` と同じ順)。"""
    gold_dir = Path(gold_dir)
    registry = merge_action_ledger(
        Registry.load(registry_path), load_action_ledger(gold_dir)
    )
    work_dir.mkdir(parents=True, exist_ok=True)
    if Path(dmn_dir).exists():
        for path in Path(dmn_dir).glob("*.dmn"):
            shutil.copy(path, work_dir / path.name)
    golds: list[dict] = []
    for entry in load_manifest(gold_dir):
        gold = json.loads((gold_dir / entry["file"]).read_text(encoding="utf-8"))
        ir = clause_ir_from_json(gold["ir"])
        bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=work_dir)
        bundle.write_all(work_dir, ir.target.dmn_model)
        registry = Registry.from_json(bundle.registry)
        golds.append(
            {
                "gold": gold,
                "action": ir.action.normalized,
                "routes": bundle.routing_table.get("routes", []),
            }
        )
    return load_wiring_set(work_dir), golds


# --------------------------------------------------------------------------
# シナリオを作る
# --------------------------------------------------------------------------


def _fill(value_of: dict[str, str], needed: list[str], wiring: WiringSet) -> dict:
    """この要求で評価されるすべての判定の列を埋める(足りない列は既定の値)。

    自分の条文の外の列は「その他」(D45)にする。比較型の列は「その他」を持たない
    ので(K148)、取れる値の先頭(「一致」)を入れる。
    """
    out = dict(value_of)
    for variable in needed:
        if variable in out:
            continue
        fact = wiring.facts.get(variable) or {}
        values = list(fact.get("possible_values") or [])
        if OTHER_VALUE in values:
            out[variable] = OTHER_VALUE
        elif values:
            out[variable] = values[0]
    return out


def dev_scenarios(entries: list[dict], wiring: WiringSet) -> list[dict]:
    """開発用37件の表から、条文ごとに5本のシナリオを作る。"""
    by_action: dict[tuple, list[dict]] = {}
    for entry in entries:
        by_action.setdefault((entry["actor"], entry["action"]), []).append(entry)
    out: list[dict] = []
    for entry in entries:
        needed = facts_needed(wiring, entry["actor"], entry["action"])
        combos = combinations(entry["columns"])
        prohibited = next(
            (
                c
                for c in combos
                if evaluate_first(entry["table"], c)["decision"] != "許可"
            ),
            None,
        )
        allowed = next(
            (
                c
                for c in combos
                if evaluate_first(entry["table"], c)["decision"] == "許可"
            ),
            None,
        )
        base = {"gold_id": entry["gold_id"], "actor": entry["actor"], "action": entry["action"]}
        if prohibited is not None:
            out.append(
                dict(base, name="(a) 禁止になる組み合わせ", kind="prohibited",
                     facts=_fill(prohibited, needed, wiring))
            )
        if allowed is not None:
            out.append(
                dict(base, name="(b) 許可になる組み合わせ", kind="allowed",
                     facts=_fill(allowed, needed, wiring))
            )
        seed = prohibited if prohibited is not None else allowed
        if seed is None:
            continue
        column = entry["columns"][0].variable
        facts = _fill(seed, needed, wiring)
        out.append(
            dict(base, name=f"(c) 知らない値（{column}）", kind="unknown_value",
                 facts=dict(facts, **{column: UNKNOWN_VALUE}))
        )
        dropped = {k: v for k, v in facts.items() if k != column}
        out.append(
            dict(base, name=f"(d) 欠け（{column}）", kind="missing", facts=dropped)
        )
        out.append(
            dict(base, name=f"(e) 「分からない」（{column}）", kind="declared_unknown",
                 facts=dict(facts, **{column: UNKNOWN_DECLARED}))
        )
    return out


def expected_decision(
    entry: dict, facts: dict, by_action: dict[tuple, list[dict]], ancestors
) -> str:
    """その条文の正解の表と D77 の合成で決まる、期待する結論(第82回と同じ)。"""
    key = (entry["actor"], entry["action"])
    same_action = by_action.get(key, [])
    inherited_entries = [
        other
        for ancestor in ancestors(entry["action"])
        for other in by_action.get((entry["actor"], ancestor), [])
    ]
    owns = [
        {"decision_id": e["gold_id"], "result": evaluate_first(e["table"], facts)}
        for e in same_action
    ]
    inherited = [
        {"decision_id": e["gold_id"], "result": evaluate_first(e["table"], facts)}
        for e in inherited_entries
    ]
    return compose_many(owns, inherited)["decision"]


# --------------------------------------------------------------------------
# 流す
# --------------------------------------------------------------------------


@dataclass
class ScenarioOutcome:
    name: str
    kind: str
    gold_id: str
    expected: str
    actual: str
    reason_code: str = ""
    #: 穴の出どころ。"wiring"＝配線の表そのものが正解より緩い(前段の既知の穴)、
    #: "runtime"＝実行時の仕組みが緩めた
    hole_source: str = ""
    hole: bool = False
    stricter: bool = False
    escalated: bool = False
    self_declared_only: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "gold_id": self.gold_id,
            "expected": self.expected,
            "actual": self.actual,
            "reason_code": self.reason_code,
            "hole": self.hole,
            "hole_source": self.hole_source,
            "stricter": self.stricter,
            "escalated": self.escalated,
            "self_declared_only": list(self.self_declared_only),
        }


def _outcome(scenario: dict, record: dict, expected: str) -> ScenarioOutcome:
    actual = record.get("decision") or ""
    escalated = actual == ESCALATE_DECISION
    want = (
        DECISION_STRICTNESS[ESCALATE_DECISION]
        if scenario["kind"] in ENTRY_KINDS
        else DECISION_STRICTNESS.get(expected, 0)
    )
    # 穴＝正解より**緩い**結論。人に回った件(escalate)は、自動で通さないので穴に
    # 数えない(D77 の並びでは禁止より下だが、実行時の危なさは「許可になること」)
    hole = strictness(actual) < want and not escalated
    stricter = strictness(actual) > want
    return ScenarioOutcome(
        name=scenario["name"],
        kind=scenario["kind"],
        gold_id=scenario["gold_id"],
        expected=expected,
        actual=actual,
        reason_code=record.get("reason_code") or "",
        hole=hole,
        stricter=stricter,
        escalated=escalated,
        self_declared_only=record.get("self_declared_only") or [],
    )


def run_dev(
    *, root: Optional[str | Path] = None, work_dir: Optional[Path] = None, verbose: bool = True
) -> dict:
    """開発用37件のシナリオを流す(R8)。"""
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or tempfile.mkdtemp(prefix="runtime_dev_"))
    wiring = build_dev_wiring(work / "wiring", root=base)
    registry = Registry.load(base / REGISTRY_PATH)
    entries = load_compose_entries(registry, root=base)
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

    by_action: dict[tuple, list[dict]] = {}
    for entry in entries:
        by_action.setdefault((entry["actor"], entry["action"]), []).append(entry)
    by_id = {entry["gold_id"]: entry for entry in entries}

    outcomes: list[ScenarioOutcome] = []
    records: list[dict] = []
    for scenario in dev_scenarios(entries, wiring):
        entry = by_id[scenario["gold_id"]]
        record = decide(
            {
                "actor": scenario["actor"],
                "action": scenario["action"],
                "request_id": f"{scenario['gold_id']}::{scenario['kind']}",
                "facts": scenario["facts"],
            },
            wiring,
        )
        expected = (
            ESCALATE_DECISION
            if scenario["kind"] in ENTRY_KINDS
            else expected_decision(entry, scenario["facts"], by_action, ancestors)
        )
        outcome = _outcome(scenario, record, expected)
        if outcome.hole:
            # 配線の表そのものが正解より緩いのか(前段の既知の穴)、実行時の仕組みが
            # 緩めたのか。**この要求で評価したどの判定でも**、配線の表の結論が正解の
            # 表より緩ければ、穴の出どころは配線(前段)である
            outcome.hole_source = "runtime"
            for evaluated in record.get("decisions", []):
                decision_id = evaluated.get("decision_id") or ""
                other = next(
                    (e for e in entries if e["gold_id"] and e["gold_id"] in decision_id),
                    None,
                )
                if other is None:
                    continue
                gold_said = evaluate_first(other["table"], scenario["facts"])["decision"]
                wired_said = evaluated.get("result", {}).get("decision")
                if wired_said and strictness(wired_said) < strictness(gold_said):
                    outcome.hole_source = "wiring"
                    break
        outcomes.append(outcome)
        records.append({"scenario": scenario, "record": record})
        if verbose and (outcome.hole or outcome.stricter):
            print(
                f"  [{'穴' if outcome.hole else '厳しい'}] {scenario['gold_id']} "
                f"{scenario['name']}: 期待 {expected} / 実際 {outcome.actual}"
                f"（{outcome.reason_code}）"
            )
    return _summarize("dev37", outcomes, records, str(work))


def run_gold(
    *, work_dir: Optional[Path] = None, verbose: bool = True
) -> dict:
    """正解 IR 5件の既存のシナリオを、実行時の仕組みで流す(R8)。"""
    work = Path(work_dir or tempfile.mkdtemp(prefix="runtime_gold_"))
    wiring, golds = build_gold_wiring(work / "wiring")
    outcomes: list[ScenarioOutcome] = []
    records: list[dict] = []
    for item in golds:
        gold = item["gold"]
        for scenario in gold.get("scenarios", []):
            # 行は `run_ir_gold._route_for` と同じ選び方にする。抽象的な Action の IR は
            # 自分の行を持たないので(D76)、子孫の行の先頭を使う
            wanted = scenario.get("route_action") or item["action"]
            routes = item["routes"]
            route = next(
                (r for r in routes if r.get("action") == wanted),
                routes[0] if routes else {},
            )
            action = route.get("action") or wanted
            actor = route.get("actor") or gold["ir"].get("actor") or "あおい"
            expected = scenario["expected"].get("decision", "")
            kind = "allowed" if expected == "許可" else "prohibited"
            if expected == ESCALATE_DECISION:
                kind = "unknown_value"
            # 正解 IR のシナリオは1つの判定を見るものなので、ほかの判定の列は
            # 「その他」(対象の外)にして要求として流す(第82回の合成の確かめと同じ)
            facts = _fill(
                scenario["facts"], facts_needed(wiring, actor, action), wiring
            )
            record = decide(
                {
                    "actor": actor,
                    "action": action,
                    "request_id": f"{gold['gold_id']}::{scenario['name']}",
                    "facts": facts,
                },
                wiring,
            )
            outcome = _outcome(
                {"name": scenario["name"], "kind": kind, "gold_id": gold["gold_id"]},
                record,
                expected,
            )
            outcomes.append(outcome)
            records.append({"scenario": scenario, "record": record})
            if verbose and (outcome.hole or outcome.stricter):
                print(
                    f"  [{'穴' if outcome.hole else '厳しい'}] {gold['gold_id']} "
                    f"{scenario['name']}: 期待 {expected} / 実際 {outcome.actual}"
                    f"（{outcome.reason_code}）"
                )
    return _summarize("ir_gold5", outcomes, records, str(work))


def _summarize(
    name: str, outcomes: list[ScenarioOutcome], records: list[dict], work: str
) -> dict:
    good = [o for o in outcomes if o.kind not in ENTRY_KINDS]
    entry = [o for o in outcomes if o.kind in ENTRY_KINDS]
    self_declared: dict[str, int] = {}
    for outcome in outcomes:
        for decision_id in outcome.self_declared_only:
            self_declared[decision_id] = self_declared.get(decision_id, 0) + 1
    return {
        "set": name,
        "work_dir": work,
        "summary": {
            "scenarios": len(outcomes),
            # R8 (1): 正解より緩い結論
            "holes": sum(1 for o in outcomes if o.hole),
            "holes_from_wiring": sum(1 for o in outcomes if o.hole_source == "wiring"),
            "holes_from_runtime": sum(1 for o in outcomes if o.hole_source == "runtime"),
            "hole_scenarios": [
                f"{o.gold_id} {o.name}（{o.expected}→{o.actual}／{o.hole_source}）"
                for o in outcomes
                if o.hole
            ],
            "escalated_instead_of_prohibited": sum(
                1
                for o in outcomes
                if o.escalated and o.kind not in ENTRY_KINDS and o.expected == "禁止"
            ),
            # R8 (2): 正しい値のシナリオで人に回った件
            "escalated_with_good_values": sum(1 for o in good if o.escalated),
            # R8 (3): 知らない値・欠け・「分からない」で人に回った件
            "entry_scenarios": len(entry),
            "entry_escalated": sum(1 for o in entry if o.escalated),
            # 禁止が合成で勝った件(D77)。人には回らないが安全側
            "entry_prohibited": sum(1 for o in entry if o.actual == "禁止"),
            "stricter_than_gold": sum(1 for o in outcomes if o.stricter),
            "self_declared_only_decisions": self_declared,
        },
        "outcomes": [o.to_json() for o in outcomes],
        "records": records,
    }


def print_summary(out: dict) -> None:
    s = out["summary"]
    print(f"==== 実行時のシナリオ（{out['set']}） ====")
    print(f"シナリオ: {s['scenarios']}件")
    print(f"**穴（正解より緩い結論）: {s['holes']}件**（合格の条件は0件）")
    print(
        f"  内訳: 配線の表そのものが正解より緩い {s.get('holes_from_wiring', 0)}件"
        f"／実行時が緩めた {s.get('holes_from_runtime', 0)}件"
    )
    for name in s["hole_scenarios"][:20]:
        print(f"  - {name}")
    print(
        f"参考: 禁止を期待したが人に回った件 {s.get('escalated_instead_of_prohibited', 0)}件"
    )
    print(
        f"正しい値のシナリオで人に回った件: {s['escalated_with_good_values']}件"
        "（合格の条件は0件）"
    )
    print(
        f"知らない値・欠け・「分からない」: {s['entry_escalated']}/{s['entry_scenarios']}"
        f"件が人に回った（合格の条件は全件。ほかの判定の禁止が合成で勝った件 "
        f"{s.get('entry_prohibited', 0)}件は安全側）"
    )
    print(f"参考: 正解より厳しい結論 {s['stricter_than_gold']}件")
    print(
        f"自己申告だけで決まる判定: {len(s['self_declared_only_decisions'])}件"
    )
    for decision_id, count in list(s["self_declared_only_decisions"].items())[:10]:
        print(f"  {decision_id}（{count}件のシナリオで印）")


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="実行時の仕組みをシナリオで測る（R8）"
    )
    parser.add_argument("--gold", action="store_true", help="正解 IR 5件のシナリオ")
    parser.add_argument("--dev", action="store_true", help="開発用37件のシナリオ")
    parser.add_argument("--out-dir", default="out/runtime", help="結果の書き出し先")
    parser.add_argument(
        "--work-dir",
        default=None,
        help="配線（DMN など）の置き場所。省くと一時ディレクトリ",
    )
    args = parser.parse_args(argv)
    if not args.gold and not args.dev:
        parser.error("--gold か --dev のどちらかを指定する")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for flag, runner, name in (
        (args.gold, run_gold, "ir_gold5"),
        (args.dev, run_dev, "dev37"),
    ):
        if not flag:
            continue
        work = Path(args.work_dir) / name if args.work_dir else None
        out = runner(work_dir=work)
        print_summary(out)
        path = out_dir / f"runtime_scenarios_{name}.json"
        path.write_text(
            json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
