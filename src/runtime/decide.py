"""行動要求を1件さばく(実行時の設計書 v0.1。R1〜R7)。

```
あおいの行動要求（actor・action・状況）
  -> ① ルーティング表で判定を引く（actor × action。継承する判定も）
  -> ② 判定が読む fact の値を集める（取得元：行動要求・マスタ・固定値）
  -> ③ 値を表の語にそろえる（承認済みの同義語だけ。R3）
  -> ④ 入口（D46・P70）：知らない値・欠け・「分からない」があれば人に回す
  -> ⑤ DMN を評価し、D77 の順序で合成する
  -> ⑥ 結論を返し、記録を残す
```

**LLM は呼ばない**(R2・R3)。入口を通らずに DMN を呼ぶ口は公開していない(R5・P69)。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.stage3_generate.dmn_engine import DmnEvalError
from src.stage3_generate.scenario_eval import (
    ESCALATE_DECISION,
    ESCALATE_REASON,
    MISSING_REASON,
    compose_many,
    evaluate_scenario,
    required_facts_of,
)

from .values import (
    UNCONFIRMED_KIND,
    align_for_table,
    approved_relations_of,
)
from .wiring_set import WiringSet, load_wiring_set

#: R2: あおいが「選べない」と答えるための予約語。欠け(P70)と同じに扱う
UNKNOWN_DECLARED = "分からない"
#: R2: 「分からない」で人に回った件の内訳の名前(理由コードは missing_fact_value)
UNKNOWN_DECLARED_KIND = "unknown_declared"
#: ルーティング表に行が1つも無い要求(規制する条文が無い)。安全側に倒して人に回す
NO_ROUTE_REASON = "no_route"
#: DMN の評価そのものが失敗した(どの行にも当たらない表など)。安全側に倒して人に回す
EVAL_ERROR_REASON = "evaluation_error"
#: R9: 表の値の一覧に無い値で、関係が未確認のもの(理由コードは unknown_fact_value)
UNCONFIRMED_REASON = ESCALATE_REASON
#: 取得元(R4)
SOURCE_REQUEST = "action_request"
SOURCE_MASTER = "master"
SOURCE_LITERAL = "literal"
#: 制限的な結論(R4 の印の対象)
RESTRICTIVE = ("禁止", "条件付き許可", ESCALATE_DECISION)


# --------------------------------------------------------------------------
# ② 値の収集と ③ 語の照合
# --------------------------------------------------------------------------


def choices_for(wiring: WiringSet, variables: list[str]) -> dict[str, dict]:
    """判定が読む fact ごとに、取れる値の一覧を返す(R2 の「用紙」)。

    あおいに示す選択肢である。`values` は表の値(passthrough なら予約語「その他」を
    含む。D45)で、これに「分からない」を加えたものが答えてよい値のすべてになる。
    承認済みの同義語は併記してよいが、寄せるのは承認済みのものだけ(R3)。
    """
    out: dict[str, dict] = {}
    for variable in variables:
        fact = wiring.facts.get(variable)
        if fact is None:
            continue
        out[variable] = {
            "values": list(fact.get("possible_values") or []),
            "unknown": UNKNOWN_DECLARED,
            "aliases": approved_aliases_of(fact),
            "sources": fact.get("sources") or {},
        }
    return out


def approved_aliases_of(fact: dict) -> dict[str, str]:
    """バインディング設定の fact から、承認済みの同義語だけを取り出す(R3)。"""
    return {
        a["alias"]: a["value"]
        for a in fact.get("value_aliases") or []
        if a.get("approved_by")
    }


def targets_of(wiring: WiringSet, actor: str, action: str) -> list[dict]:
    """その要求で評価する判定を並べる(①。自分の判定と、継承する判定。D81・D75)。"""
    targets: list[dict] = []
    seen: set[tuple] = set()
    for route in wiring.routes_for(actor, action):
        if route.get("decision_id"):
            key = (route.get("dmn_model"), route["decision_id"])
            if key not in seen:
                seen.add(key)
                targets.append(
                    {
                        "kind": "own",
                        "dmn_model": route.get("dmn_model"),
                        "decision_id": route["decision_id"],
                    }
                )
        for inherited in route.get("inherited_decisions", []):
            key = (inherited.get("dmn_model"), inherited.get("decision_id"))
            if key in seen:
                continue
            seen.add(key)
            targets.append(
                {
                    "kind": "inherited",
                    "dmn_model": inherited.get("dmn_model"),
                    "decision_id": inherited.get("decision_id"),
                }
            )
    for target in targets:
        model = wiring.model_of(target["dmn_model"])
        target["model"] = model
        target["facts"] = required_facts_of(model, target["decision_id"]) or []
    return targets


def facts_needed(wiring: WiringSet, actor: str, action: str) -> list[str]:
    """その要求で評価するすべての判定が読む fact(宣言順。②)。"""
    out: list[str] = []
    for target in targets_of(wiring, actor, action):
        for variable in target["facts"]:
            if variable not in out:
                out.append(variable)
    return out


def form_for_request(wiring: WiringSet, actor: str, action: str) -> dict[str, dict]:
    """あおいに示す「用紙」(R2)。その要求で答えるべき fact と、取れる値の一覧。"""
    return choices_for(wiring, facts_needed(wiring, actor, action))


@dataclass
class Collected:
    """集めた値と、その出どころ(R4)・そろえた語(R3)。"""

    values: dict[str, str] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    aliases_used: list[dict] = field(default_factory=list)
    declared_unknown: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "values": dict(self.values),
            "provenance": dict(self.provenance),
            "aliases_used": list(self.aliases_used),
            "declared_unknown": list(self.declared_unknown),
        }


def collect_values(
    request: dict, wiring: WiringSet, variables: list[str]
) -> Collected:
    """判定が読む fact の値を集め、承認済みの同義語で表の値にそろえる(②・③)。

    取得元は3つ(R4)。**固定値 > マスタ > 行動要求**の順に採る(固定値は配線が
    決めた値、マスタは社内の記録なので、あおいの自己申告より強い)。

    「分からない」(R2)は値として渡さず、`declared_unknown` に記録する。入口は
    値が無い列として扱うので、欠け(P70)と同じく人に回る。
    """
    out = Collected()
    declared = request.get("facts") or {}
    master = request.get("master") or {}
    for variable in variables:
        fact = wiring.facts.get(variable) or {}
        literal = _literal_of(fact)
        if literal is not None:
            raw, source = literal, SOURCE_LITERAL
        elif variable in master:
            raw, source = master[variable], SOURCE_MASTER
        elif variable in declared:
            raw, source = declared[variable], SOURCE_REQUEST
        else:
            continue
        raw = str(raw)
        if raw == UNKNOWN_DECLARED:
            out.declared_unknown.append(variable)
            out.provenance[variable] = source
            continue
        aliases = approved_aliases_of(fact)
        if raw not in (fact.get("possible_values") or []) and raw in aliases:
            # R3: 承認済みの同義語だけを表の値に直す
            out.aliases_used.append(
                {"variable": variable, "from": raw, "to": aliases[raw]}
            )
            raw = aliases[raw]
        out.values[variable] = raw
        out.provenance[variable] = source
    return out


def _literal_of(fact: dict) -> Optional[str]:
    """バインディング設定の `sources` に固定値があれば、その値(R4)。"""
    for ref in (fact.get("sources") or {}).values():
        if isinstance(ref, dict) and ref.get("from") == SOURCE_LITERAL:
            value = ref.get("value")
            if value is not None:
                return str(value)
    return None


# --------------------------------------------------------------------------
# R9: 表ごとの値の一覧に合わせる
# --------------------------------------------------------------------------


def decisions_under(model, decision_id: str) -> list[tuple[str, list[str]]]:
    """その判定と、たどる先の中間判定の「ID と、その表が直に読む列」(宣言順)。

    実行時の入口は、**評価する表ごとに**自分の値の一覧を見る(R9)。中間判定の列も
    同じ扱いにするため、情報要件をたどって表ごとの列に分ける。
    """
    decisions = getattr(model, "decisions", None) or {}
    names = getattr(model, "input_data_by_id", None) or {}
    out: list[tuple[str, list[str]]] = []
    seen: set[str] = set()

    def walk(current: str) -> None:
        if current in seen or current not in decisions:
            return
        seen.add(current)
        decision = decisions[current]
        columns: list[str] = []
        for input_id in getattr(decision, "required_input_ids", []) or []:
            name = names.get(input_id)
            if name and name not in columns:
                columns.append(name)
        out.append((current, columns))
        for sub in getattr(decision, "required_decision_ids", []) or []:
            walk(sub)

    walk(decision_id)
    return out


def align_values(
    wiring: WiringSet, model, decision_id: str, values: dict[str, str]
) -> tuple[dict[str, str], list[dict], list[dict]]:
    """1つの判定に渡す値を、その判定の表の値の一覧に合わせる(R9)。

    戻り値は `(渡す値, 直した記録, 未確認で人に回す列)`。**直すのはこの判定に渡す値
    だけ**で、ほかの判定に渡す値は変えない。1つの列を複数の表(自分の表と中間判定の
    表)が読んでいて、直す先が食い違う場合も人に回す(1つの要求に1つの値しか渡せない
    ので、どちらかの表が誤った行に当たる)。
    """
    adjusted = dict(values)
    notes: list[dict] = []
    unconfirmed: list[dict] = []
    wanted: dict[str, dict[str, dict]] = {}
    for sub_id, columns in decisions_under(model, decision_id):
        for variable in columns:
            if variable not in values:
                continue
            fact = wiring.facts.get(variable) or {}
            if fact.get("primitive") != "passthrough":
                continue  # 比較型の列は対象外(R9)
            listed = wiring.values_of(sub_id, variable)
            if listed is None:
                continue  # 一覧の無い表は、いまの動き(層3の値で見る)
            value = values[variable]
            new_value, kind, counterparts = align_for_table(
                value, listed, approved_relations_of(fact)
            )
            if new_value is None:
                unconfirmed.append(
                    {
                        "decision_id": sub_id,
                        "variable": variable,
                        "value": value,
                        "unconfirmed_with": counterparts,
                    }
                )
                continue
            wanted.setdefault(variable, {})[new_value] = {
                "decision_id": sub_id,
                "variable": variable,
                "from": value,
                "to": new_value,
                "kind": kind,
            }
    for variable, choices in wanted.items():
        if len(choices) > 1:
            unconfirmed.append(
                {
                    "decision_id": decision_id,
                    "variable": variable,
                    "value": values[variable],
                    "unconfirmed_with": sorted(choices),
                    "note": "同じ列を読む表の間で、直す先が食い違う",
                }
            )
            continue
        new_value, note = next(iter(choices.items()))
        if new_value == values[variable]:
            continue
        adjusted[variable] = new_value
        notes.append(note)
    return adjusted, notes, unconfirmed


# --------------------------------------------------------------------------
# R4: 自己申告だけで決まる判定の印
# --------------------------------------------------------------------------


def _column_is_self_declared(model, column: str, provenance: dict[str, str]) -> bool:
    """決定表の1つの列が、自己申告の値だけで決まるか(R4)。

    列が fact なら取得元をそのまま見る。列が「判定名.出力名」(ドット参照)なら、
    **その判定が読む fact** をたどり、すべて自己申告なら自己申告とみなす
    (中間判定を挟んでも、もとは自己申告だから)。
    """
    if column in provenance:
        return provenance[column] == SOURCE_REQUEST
    if "." in column:
        name = column.split(".", 1)[0]
        decisions_by_name = getattr(model, "decisions_by_name", {}) or {}
        decision_id = decisions_by_name.get(name)
        if decision_id is None:
            return False
        facts = required_facts_of(model, decision_id) or []
        return bool(facts) and all(
            provenance.get(f) == SOURCE_REQUEST for f in facts
        )
    return False


def restrictive_rows_are_self_declared(
    model, decision_id: str, provenance: dict[str, str]
) -> bool:
    """制限的な行が、自己申告の fact だけで決まるか(R4)。

    その判定の決定表で、結論が禁止・条件付き許可・エスカレーションの行を見て、
    **条件が付いている列**(セルが「-」でない)がすべて行動要求から来ているなら
    印を付ける。マスタ・固定値の列が1つでも条件に入っていれば印は付かない。
    ドット参照の列は、参照先の判定が読む fact をたどって判断する。
    """
    decisions = getattr(model, "decisions", None) or {}
    decision = decisions.get(decision_id)
    table = getattr(decision, "decision_table", None) if decision else None
    if table is None:
        return False
    columns = [i.expression_text for i in table.inputs]
    outputs = [o.name for o in table.outputs]
    if "decision" not in outputs:
        return False
    index = outputs.index("decision")
    for rule in table.rules:
        entries = rule.output_entries
        if index >= len(entries):
            continue
        conclusion = entries[index].strip().strip('"')
        if conclusion not in RESTRICTIVE:
            continue
        constrained = [
            column
            for column, cell in zip(columns, rule.input_entries)
            if cell.strip() != "-"
        ]
        if not constrained:
            continue
        if all(
            _column_is_self_declared(model, column, provenance)
            for column in constrained
        ):
            return True
    return False


# --------------------------------------------------------------------------
# ①〜⑥
# --------------------------------------------------------------------------


def decide(request: dict, wiring: WiringSet) -> dict:
    """行動要求を1件さばき、結論と記録を返す(R1・R7)。"""
    actor = request.get("actor", "")
    action = request.get("action", "")
    rows = wiring.routes_for(actor, action)
    record: dict = {
        "actor": actor,
        "action": action,
        "request_id": request.get("request_id"),
        "routes": [],
        "decisions": [],
        "self_declared_only": [],
    }
    if not rows:
        # 規制する条文が1つも無い要求。黙って許可にせず人に回す(安全側)
        record["decision"] = ESCALATE_DECISION
        record["reason_code"] = NO_ROUTE_REASON
        record["collected"] = Collected().to_json()
        return record

    # ① 判定を引く(自分の判定と、継承する判定)
    for route in rows:
        record["routes"].append(
            {
                "decision_id": route.get("decision_id"),
                "dmn_model": route.get("dmn_model"),
                "inherited_decisions": route.get("inherited_decisions", []),
            }
        )
    targets = targets_of(wiring, actor, action)

    # ② 読む fact を集める(判定ごとに情報要件からたどる。P70・K164)
    variables: list[str] = []
    for target in targets:
        for variable in target["facts"]:
            if variable not in variables:
                variables.append(variable)
    collected = collect_values(request, wiring, variables)
    record["collected"] = collected.to_json()
    record["form"] = choices_for(wiring, variables)

    # ④⑤ 入口を通してから評価し、D77 の順序で合成する
    owns: list[dict] = []
    inherited_results: list[dict] = []
    for target in targets:
        bindings = wiring.bindings_for(target["facts"])
        # R9: この判定の表の値の一覧に合わせる(直すのはこの判定に渡す値だけ)
        values, adjustments, unconfirmed = align_values(
            wiring, target["model"], target["decision_id"], collected.values
        )
        try:
            if unconfirmed:
                # 表の一覧に無い値で、人が関係を確認していない。DMN に渡さず人に回す
                result = {
                    "decision": ESCALATE_DECISION,
                    "reason_code": UNCONFIRMED_REASON,
                    f"_{UNCONFIRMED_KIND}": unconfirmed,
                }
            else:
                result = evaluate_scenario(
                    target["model"],
                    target["decision_id"],
                    values,
                    bindings=bindings,
                    required_facts=target["facts"],
                )
        except DmnEvalError as exc:
            # 既定の行が無い表(初期登録の表など)では、知っている値でもどの行にも
            # 当たらないことがある(K162)。黙って通さず、安全側に倒して人に回す
            result = {
                "decision": ESCALATE_DECISION,
                "reason_code": EVAL_ERROR_REASON,
                "_error": str(exc)[:200],
            }
        declared_unknown = [
            v for v in collected.declared_unknown if v in target["facts"]
        ]
        if declared_unknown and result.get("reason_code") == MISSING_REASON:
            # R2: 「分からない」で人に回った分を内訳で分ける
            result = dict(result)
            result[f"_{UNKNOWN_DECLARED_KIND}"] = declared_unknown
        entry = {
            "kind": target["kind"],
            "dmn_model": target["dmn_model"],
            "decision_id": target["decision_id"],
            "facts_read": list(target["facts"]),
            "result": result,
        }
        if adjustments:
            # R7: 表の値に直したことを記録に残す(R9)
            entry["values_adjusted"] = adjustments
            record.setdefault("values_adjusted", []).extend(adjustments)
        if restrictive_rows_are_self_declared(
            target["model"], target["decision_id"], collected.provenance
        ):
            entry["self_declared_only"] = True
            record["self_declared_only"].append(target["decision_id"])
        record["decisions"].append(entry)
        item = {
            "dmn_model": target["dmn_model"],
            "decision_id": target["decision_id"],
            "result": result,
        }
        if target["kind"] == "own":
            owns.append(item)
        else:
            inherited_results.append(item)

    composed = compose_many(owns, inherited_results)
    record["decision"] = composed.get("decision")
    record["reason_code"] = composed.get("reason_code")
    record["composed_from"] = composed.get("_composed_from")
    record["evaluated"] = composed.get("_evaluated")
    return record


def decide_file(
    request_path: str | Path,
    wiring_dir: str | Path,
    *,
    model_factory=None,
    allow_unapproved=False,
) -> dict:
    """JSON の行動要求を1件さばく(CLI 用)。

    `allow_unapproved` の既定は `False`(承認済みでない表がある配線は読まない。R10)。
    """
    payload = json.loads(Path(request_path).read_text(encoding="utf-8"))
    kwargs = {} if model_factory is None else {"model_factory": model_factory}
    wiring = load_wiring_set(
        wiring_dir, allow_unapproved=allow_unapproved, **kwargs
    )
    return decide(payload, wiring)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="行動要求を1件さばく（実行時の仕組みの最初の版。R1）"
    )
    parser.add_argument("request", help="行動要求の JSON ファイル")
    parser.add_argument(
        "--wiring",
        default="out/runtime/wiring",
        help="配線（4点セット）の置き場所（既定: out/runtime/wiring）",
    )
    parser.add_argument("--out", default=None, help="記録の書き出し先（JSON）")
    parser.add_argument(
        "--allow-unapproved",
        action="store_true",
        help="承認済みでない表がある配線も読む（R10 の例外。既定は止める）",
    )
    args = parser.parse_args(argv)

    record = decide_file(
        args.request, args.wiring, allow_unapproved=args.allow_unapproved
    )
    print(f"結論: {record['decision']}（{record['reason_code']}）")
    for entry in record.get("decisions", []):
        result = entry["result"]
        mark = "（自己申告だけで決まる）" if entry.get("self_declared_only") else ""
        print(
            f"  [{entry['kind']}] {entry['decision_id']}: "
            f"{result.get('decision')}（{result.get('reason_code')}）{mark}"
        )
    if record.get("self_declared_only"):
        print(f"  自己申告だけで決まる判定: {record['self_declared_only']}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"記録: {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
