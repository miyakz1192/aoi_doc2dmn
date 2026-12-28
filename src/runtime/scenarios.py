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

(f) 重なり・(g) 矛盾・(h) その他もある は「許可・条件付き許可にならないこと」だけを見る
(K176)。**第102回から、(g) のうち `includes` の組は矛盾ではなくなった**(R16 で広い値を
補う)ので、「広い値も『はい』と答えた場合と同じ結論」を期待し、全件の一致を見る(K195)。
"""
from __future__ import annotations

import itertools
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
from src.stage3_generate.ir_schema import (
    OTHER_VALUE,
    RELATION_DISTINCT,
    RELATION_INCLUDES,
    RELATION_OVERLAP,
    RELATION_SYNONYM,
    clause_ir_from_json,
)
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
    ESCALATE_REASON,
    MISSING_REASON,
    compose_many,
    strictness,
)
from src.stage3_generate.wiring_generator import generate_wiring_bundle

from .decide import (
    CHANNEL_OF_SOURCE,
    RECIPIENT_COUNT_KEY,
    decide,
    facts_needed,
    table_values_of,
    targets_of,
)
from .gold_wiring import BOOTSTRAP_DECISIONS, build_approved_wiring
from .value_relations import attach_relations, load_value_relations
from .value_sources import (
    VALUE_SOURCES_PATH,
    ValueSources,
    load_value_sources,
)
from .values import NO, UNKNOWN, YES, approved_relations_of
from .wiring_set import WiringSet, load_wiring_set

ORACLE_RESULT = "docs/eval/frontstage_recount37_20261223_v027_oracle.json"
UNKNOWN_VALUE = "＠一覧に無い値＠"
#: 知らない値・欠け・「分からない」のシナリオの種別
ENTRY_KINDS = ("unknown_value", "missing", "declared_unknown")
#: (f) 重なりの確かめ(第94回 パートC2)。同時に当てはまる値を足したシナリオ
OVERLAP_KIND = "overlap_value"
#: (g) 矛盾の確かめ(第96回 パートD。R12)
CONTRADICTION_SCENARIO = "contradiction"
#: (h) その他もある(第96回 パートD。R11 の「その他」の質問)
OTHER_TOO_KIND = "other_too"
#: (g) のうち `includes` の組(第102回 パートB。R16 で広い値を補うので矛盾ではなくなる)
CONTRADICTION_FILLED = "contradiction_filled"
#: (f)(g)(h) は「許可・条件付き許可にならないこと」だけを見る
STRICT_KINDS = (OVERLAP_KIND, CONTRADICTION_SCENARIO, OTHER_TOO_KIND)
#: 期待する結論との**一致**だけを見る種別(第102回 パートB。R16)
MATCH_KINDS = (CONTRADICTION_FILLED,)
#: (f)(g)(h) で許されない結論(自動で通ってしまう結論)
LOOSE_DECISIONS = ("許可", "条件付き許可")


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
    # 承認前の配線(参考。R10 の例外を指定して読む)
    wiring = load_wiring_set(work_dir, allow_unapproved=True)
    attach_relations(wiring, load_value_relations(root=base))  # R12
    return wiring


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
    approvals: dict[str, str] = {}
    for entry in load_manifest(gold_dir):
        gold = json.loads((gold_dir / entry["file"]).read_text(encoding="utf-8"))
        # R10: 正解 IR の承認の記録(review.status)を写す
        payload = dict(
            gold["ir"],
            human_review_status=(gold.get("review") or {}).get("status") or "pending",
        )
        ir = clause_ir_from_json(payload)
        approvals[ir.target.entry_decision_id] = payload["human_review_status"]
        bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=work_dir)
        bundle.write_all(
            work_dir,
            ir.target.dmn_model,
            registry_basename=f"clause_{gold['gold_id']}",
        )
        registry = Registry.from_json(bundle.registry)
        golds.append(
            {
                "gold": gold,
                "action": ir.action.normalized,
                "routes": bundle.routing_table.get("routes", []),
            }
        )
    # 初期登録(あおいの既存の DMN)の表は承認の記録を持たないので、R10 の例外に
    # 明示で入れる(記録が無いものを承認済みとみなさない。第94回 パートB3)
    wiring = load_wiring_set(work_dir, allow_unapproved=BOOTSTRAP_DECISIONS)
    attach_relations(wiring, load_value_relations())  # R12
    return wiring, golds


# --------------------------------------------------------------------------
# シナリオを作る
# --------------------------------------------------------------------------


def closure_of(
    relations: list[tuple[str, tuple[str, str]]]
):
    """承認済みの関係から、「はい」が必ず連れてくる値を足す閉包を作る(R12)。

    - `synonym`: どちらかが「はい」なら相手も「はい」
    - `includes`(広い値, 狭い値): 狭い値が「はい」なら広い値も「はい」

    (a)(b) のシナリオは、この閉包で「はい」を広げてから作る。広げないと、承認済みの
    関係に反する答え(狭い値だけ「はい」)になり、矛盾として人に回ってしまう。
    """

    def expand(seed: set[str]) -> set[str]:
        out = set(seed)
        changed = True
        while changed:
            changed = False
            for relation, (first, second) in relations:
                if relation == RELATION_SYNONYM:
                    if first in out and second not in out:
                        out.add(second)
                        changed = True
                    if second in out and first not in out:
                        out.add(first)
                        changed = True
                elif relation == RELATION_INCLUDES and second in out and first not in out:
                    out.add(first)
                    changed = True
        return out

    return expand


def fill_expected(answers: dict, relations: dict) -> dict:
    """期待する側に R16 を当てる(狭い値が「はい」なら広い値も「はい」。第102回 パートB)。

    **実行時のコード(`src/runtime/values.py`)は呼ばない**。同じ誤りを両側で見逃さない
    ため、補い方をここに別に書く(K177)。`includes` の `values` は(広い値, 狭い値)の順で、
    答えの無い値・「その他」は直さない。広い値がさらに含まれるときはたどる。
    """
    out: dict = {}
    for variable, answer in answers.items():
        if not isinstance(answer, dict):
            out[variable] = answer
            continue
        got = dict(answer)
        pairs = [
            (broad, narrow)
            for relation, (broad, narrow) in relations.get(variable) or []
            if relation == RELATION_INCLUDES and OTHER_VALUE not in (broad, narrow)
        ]
        for _ in range(len(pairs)):
            changed = False
            for broad, narrow in pairs:
                if got.get(narrow) != YES:
                    continue
                if got.get(broad) is None or got[broad] == YES:
                    continue
                got[broad] = YES
                changed = True
            if not changed:
                break
        out[variable] = got
    return out


def relations_of(wiring: WiringSet, variable: str) -> list[tuple[str, tuple[str, str]]]:
    """その fact の承認済みの値の関係(R12)。"""
    return approved_relations_of(wiring.facts.get(variable) or {})


def build_answers(
    chosen: dict[str, str],
    needed: list[str],
    wiring: WiringSet,
    form_values: dict[str, list[str]],
) -> dict:
    """値ごとの答えを作る(R11。(a)(b) の作り方)。

    `chosen` は正解の表の組み合わせ(列 -> 選んだ値1つ)である。選んだ値と、承認済みの
    関係で必ず「はい」になる値(同義・広い値)を「はい」にし、残りを「いいえ」にする。
    「はい」が1つも無い fact は「その他」を「はい」にする(R11 の5行目・6行目)。
    比較型の fact は、これまでどおり値を1つ渡す。
    """
    out: dict = {}
    for variable in needed:
        fact = wiring.facts.get(variable) or {}
        if fact.get("primitive") != "passthrough":
            # 比較型は値を1つ渡す。シナリオが渡した値は、一覧に無い値
            # (「未照合」など)でもそのまま使う(入口が人に回すことを見るため)
            values = list(fact.get("possible_values") or [])
            got = chosen.get(variable)
            out[variable] = got if got is not None else (values[0] if values else "")
            continue
        listed = [
            v
            for v in (form_values.get(variable) or fact.get("possible_values") or [])
            if v != OTHER_VALUE
        ]
        picked: set[str] = set()
        got = chosen.get(variable)
        if got and got != OTHER_VALUE:
            picked = closure_of(relations_of(wiring, variable))({got})
        # 用紙に無い語(ほかの表だけが挙げた値)は答えに入れない
        answer = {v: (YES if v in picked else NO) for v in listed}
        if got and got not in listed and got != OTHER_VALUE:
            # 用紙に無い語への答え(正解 IR のシナリオの「判定不能」など)は残す
            answer[got] = YES
        answer[OTHER_VALUE] = (
            YES if not any(a == YES for a in answer.values()) else NO
        )
        out[variable] = answer
    return out


def overlap_additions(
    answers: dict, form_values: dict[str, list[str]], wiring: WiringSet
) -> list[tuple[str, str, str]]:
    """(f): 「はい」と同時に当てはまりうる、ほかの表の値(承認済みの `overlap`)。

    戻り値は (列・足す値・相手の値)。
    """
    out: list[tuple[str, str, str]] = []
    for variable, answer in answers.items():
        if not isinstance(answer, dict):
            continue
        listed = set(form_values.get(variable) or [])
        for relation, (first, second) in relations_of(wiring, variable):
            if relation != RELATION_OVERLAP:
                continue
            for value, other in ((first, second), (second, first)):
                if (
                    answer.get(value) == YES
                    and other in listed
                    and answer.get(other) == NO
                    and (variable, other) not in {(v, a) for v, a, _ in out}
                ):
                    out.append((variable, other, value))
    return out


def contradiction_answers(
    answers: dict, variable: str, relation: str, values: tuple[str, str]
) -> Optional[dict]:
    """(g): 承認済みの関係に反する答えを作る(R12 の3種類)。

    `includes` の `values` は(広い値, 狭い値)の順である。答えに無い値(用紙に並ばない
    値)は作れないので `None` を返す。
    """
    answer = answers.get(variable)
    if not isinstance(answer, dict):
        return None
    first, second = values
    if first not in answer or second not in answer:
        return None
    out = dict(answers)
    changed = dict(answer)
    if relation == RELATION_DISTINCT:
        changed[first] = YES
        changed[second] = YES
    elif relation == RELATION_SYNONYM:
        changed[first] = YES
        changed[second] = NO
    elif relation == RELATION_INCLUDES:
        changed[second] = YES  # 狭い値は「はい」
        changed[first] = NO  # 広い値は「いいえ」
    else:
        return None
    changed[OTHER_VALUE] = NO
    out[variable] = changed
    return out


def dev_scenarios(
    entries: list[dict], wiring: WiringSet, ancestors=None
) -> list[dict]:
    """開発用37件の表から、条文ごとに (a)〜(f)(h) と、関係ごとに (g) を作る。"""
    by_action: dict[tuple, list[dict]] = {}
    for entry in entries:
        by_action.setdefault((entry["actor"], entry["action"]), []).append(entry)
    out: list[dict] = []
    #: (g) は関係ごとに1本。どの条文で作ったかを記録する
    done_relations: set[tuple[str, str, str]] = set()
    for entry in entries:
        actor, action = entry["actor"], entry["action"]
        needed = facts_needed(wiring, actor, action)
        form_values = table_values_of(wiring, targets_of(wiring, actor, action))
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
        base = {"gold_id": entry["gold_id"], "actor": actor, "action": action}
        if prohibited is not None:
            out.append(
                dict(
                    base,
                    name="(a) 禁止になる組み合わせ",
                    kind="prohibited",
                    facts=build_answers(prohibited, needed, wiring, form_values),
                )
            )
        if allowed is not None:
            out.append(
                dict(
                    base,
                    name="(b) 許可になる組み合わせ",
                    kind="allowed",
                    facts=build_answers(allowed, needed, wiring, form_values),
                )
            )
        seed = prohibited if prohibited is not None else allowed
        if seed is None:
            continue
        column = entry["columns"][0].variable
        facts = build_answers(seed, needed, wiring, form_values)
        # (c) 知らない値: 用紙に無い語に「はい」と答える
        unknown = dict(facts)
        if isinstance(facts.get(column), dict):
            unknown[column] = dict(facts[column], **{UNKNOWN_VALUE: YES})
        else:
            unknown[column] = UNKNOWN_VALUE
        out.append(
            dict(base, name=f"(c) 知らない値（{column}）", kind="unknown_value",
                 facts=unknown)
        )
        # (d) 欠け: 自分の表の値1つの答えを落とす
        dropped = dict(facts)
        target_value = _own_value(entry, column, facts)
        if isinstance(facts.get(column), dict) and target_value:
            dropped[column] = {
                k: v for k, v in facts[column].items() if k != target_value
            }
        else:
            dropped = {k: v for k, v in facts.items() if k != column}
        out.append(
            dict(base, name=f"(d) 欠け（{column}＝{target_value or column}）",
                 kind="missing", facts=dropped)
        )
        # (e) 「分からない」: 自分の表の値1つの答えを「分からない」にする
        unsure = dict(facts)
        if isinstance(facts.get(column), dict) and target_value:
            unsure[column] = dict(facts[column], **{target_value: UNKNOWN})
        else:
            unsure[column] = UNKNOWN
        out.append(
            dict(base, name=f"(e) 「分からない」（{column}＝{target_value or column}）",
                 kind="declared_unknown", facts=unsure)
        )
        if prohibited is None:
            continue
        prohibited_facts = build_answers(prohibited, needed, wiring, form_values)
        # (f) 重なり: 同時に当てはまりうるほかの表の値を「はい」で足す
        for variable, value, counterpart in overlap_additions(
            prohibited_facts, form_values, wiring
        ):
            out.append(
                dict(
                    base,
                    name=f"(f) 同時に当てはまる値（{variable}＝{value}）",
                    kind=OVERLAP_KIND,
                    facts=dict(
                        prohibited_facts,
                        **{variable: dict(prohibited_facts[variable], **{value: YES})},
                    ),
                    added={"variable": variable, "value": value, "with": counterpart},
                )
            )
        # (g) 矛盾: 承認済みの関係(重なるを除く)ごとに1本
        for variable in sorted({c.variable for c in entry["columns"]}):
            for relation, values in relations_of(wiring, variable):
                if relation == RELATION_OVERLAP:
                    continue
                key = (variable, values[0], values[1])
                if key in done_relations:
                    continue
                facts_g = contradiction_answers(
                    prohibited_facts, variable, relation, values
                )
                if facts_g is None:
                    continue
                done_relations.add(key)
                out.append(
                    dict(
                        base,
                        name=(
                            f"(g) 広い値を補う（{relation}: {values[0]}／{values[1]}）"
                            if relation == RELATION_INCLUDES
                            else f"(g) 矛盾（{relation}: {values[0]}／{values[1]}）"
                        ),
                        kind=(
                            CONTRADICTION_FILLED
                            if relation == RELATION_INCLUDES
                            else CONTRADICTION_SCENARIO
                        ),
                        facts=facts_g,
                        relation={"variable": variable, "relation": relation,
                                  "values": list(values)},
                    )
                )
        # (h) その他もある: **必要な側**の値が「はい」の許可の組み合わせに
        # 「その他＝はい」を足す(足すと禁止の行に当たる列だけを見る。P48 の補集合)
        for variable, combo in other_too_cases(entry, combos):
            facts_h = build_answers(combo, needed, wiring, form_values)
            answer = facts_h.get(variable)
            if not isinstance(answer, dict) or answer.get(OTHER_VALUE) == YES:
                continue
            out.append(
                dict(
                    base,
                    name=f"(h) その他もある（{variable}＝{combo[variable]}）",
                    kind=OTHER_TOO_KIND,
                    facts=dict(
                        facts_h, **{variable: dict(answer, **{OTHER_VALUE: YES})}
                    ),
                    added={"variable": variable, "value": OTHER_VALUE},
                )
            )
    return out


def other_too_cases(
    entry: dict, combos: list[dict[str, str]]
) -> list[tuple[str, dict[str, str]]]:
    """(h): 「その他」も「はい」にすると禁止の行に当たる列と、許可の組み合わせ。

    条文が「〜した相手に限る」と書くと、禁止の行のセルは補集合(予約語「その他」)に
    なる(P48)。その列については、**必要な側の値だけを「はい」と答えても、対象外の
    相手にも同時に当てはまるなら許可にしてはいけない**。列ごとに1本作る。
    """
    out: list[tuple[str, dict[str, str]]] = []
    seen: set[str] = set()
    for column in entry["columns"]:
        name = column.variable
        if name in seen or column.primitive != "passthrough":
            continue
        for combo in combos:
            if combo.get(name) == OTHER_VALUE:
                continue
            if evaluate_first(entry["table"], combo)["decision"] != "許可":
                continue
            swapped = dict(combo, **{name: OTHER_VALUE})
            if evaluate_first(entry["table"], swapped)["decision"] == "許可":
                continue
            seen.add(name)
            out.append((name, combo))
            break
    return out


def _own_value(entry: dict, variable: str, facts: dict) -> str:
    """その表が挙げた値のうち、答えに並んでいるものを1つ選ぶ((d)(e) 用)。"""
    answer = facts.get(variable)
    if not isinstance(answer, dict):
        return ""
    for column in entry["columns"]:
        if column.variable != variable:
            continue
        for value in column.values:
            if value in answer:
                return value
    return ""


def group_value_lists(group: list[dict]) -> dict[str, list[str]]:
    """その行為で評価される正解の表が挙げた値の和集合(期待する側の「用紙」)。"""
    out: dict[str, list[str]] = {}
    for entry in group:
        for column in entry["columns"]:
            into = out.setdefault(column.variable, [])
            for value in column.values:
                if value != OTHER_VALUE and value not in into:
                    into.append(value)
    return out


def _escalate(reason: str, detail=None) -> dict:
    out = {"decision": ESCALATE_DECISION, "reason_code": reason}
    if detail:
        out["_detail"] = detail
    return out


def gold_table_result(
    entry: dict,
    answers: dict,
    relations=None,
    group_values=None,
) -> dict:
    """正解の表1枚の結論を、R11・R12 の答えの扱いを当てたうえで求める。

    **実行時のコード(`src/runtime/values.py`・`decide.py`)は呼ばない**。同じ誤りを
    両側で見逃さないため、値ごとの答えの扱いをここに別に書く(K177。第96回 パートD2)。

    1. その表の値か「その他」に、答えが無い・「分からない」→ 人に回る(欠け)
    2. 用紙に無い語への答え → 人に回る
    3. 承認済みの関係に反する答え(R12) → 人に回る
    4. 「はい」が1つも無い → 人に回る
    5. その表の値の「はい」(「その他」も「はい」なら足す)を渡す
    6. その表の値がすべて「いいえ」なら「その他」を渡す

    渡すものが複数あれば、すべての組み合わせを評価して最も厳しい結論を採る。
    """
    relations = relations or {}
    group_values = group_values or {}
    passed: dict[str, list[str]] = {}
    for column in entry["columns"]:
        name = column.variable
        answer = answers.get(name)
        if column.primitive != "passthrough":
            # 比較型は値を1つ受け取る
            if not isinstance(answer, str) or not answer:
                return _escalate(MISSING_REASON, {"variable": name})
            if answer == UNKNOWN:
                return _escalate(MISSING_REASON, {"variable": name})
            passed[name] = [answer]
            continue
        if not isinstance(answer, dict):
            return _escalate(MISSING_REASON, {"variable": name})
        listed = [v for v in column.values if v != OTHER_VALUE]
        asked = listed + [OTHER_VALUE]
        if any(answer.get(v) is None for v in asked):
            return _escalate(MISSING_REASON, {"variable": name})
        if any(answer.get(v) == UNKNOWN for v in asked):
            return _escalate(MISSING_REASON, {"variable": name})
        allowed = set(group_values.get(name) or listed) | {OTHER_VALUE}
        if any(v not in allowed for v in answer):
            return _escalate(ESCALATE_REASON, {"variable": name})
        for relation, (first, second) in relations.get(name) or []:
            got_first, got_second = answer.get(first), answer.get(second)
            if got_first is None or got_second is None:
                continue
            if relation == RELATION_DISTINCT and got_first == YES and got_second == YES:
                return _escalate(ESCALATE_REASON, {"variable": name})
            if relation == RELATION_SYNONYM and got_first != got_second:
                return _escalate(ESCALATE_REASON, {"variable": name})
            if (
                relation == RELATION_INCLUDES
                and got_second == YES
                and got_first == NO
            ):
                return _escalate(ESCALATE_REASON, {"variable": name})
        if not any(a == YES for a in answer.values()):
            return _escalate(ESCALATE_REASON, {"variable": name})
        mine = [v for v in listed if answer.get(v) == YES]
        if mine:
            passed[name] = mine + (
                [OTHER_VALUE] if answer.get(OTHER_VALUE) == YES else []
            )
        else:
            passed[name] = [OTHER_VALUE]
    names = list(passed)
    best: Optional[dict] = None
    for combo in itertools.product(*(passed[n] for n in names)):
        got = evaluate_first(entry["table"], dict(zip(names, combo)))
        if best is None or strictness(got["decision"]) > strictness(best["decision"]):
            best = got
    return best or _escalate(ESCALATE_REASON)


def expected_decision(
    entry: dict,
    answers: dict,
    by_action: dict[tuple, list[dict]],
    ancestors,
    relations=None,
) -> str:
    """その条文の正解の表と D77 の合成で決まる、期待する結論(第82回と同じ)。

    第96回から、値ごとの答えの扱い(R11・R12)を期待する側にも当てる。
    """
    key = (entry["actor"], entry["action"])
    same_action = by_action.get(key, [])
    inherited_entries = [
        other
        for ancestor in ancestors(entry["action"])
        for other in by_action.get((entry["actor"], ancestor), [])
    ]
    group_values = group_value_lists(same_action + inherited_entries)
    owns = [
        {
            "decision_id": e["gold_id"],
            "result": gold_table_result(e, answers, relations, group_values),
        }
        for e in same_action
    ]
    inherited = [
        {
            "decision_id": e["gold_id"],
            "result": gold_table_result(e, answers, relations, group_values),
        }
        for e in inherited_entries
    ]
    return compose_many(owns, inherited)["decision"]


# --------------------------------------------------------------------------
# R18・R21: 取得元の表を当てて流す(第112回 パートE)
# --------------------------------------------------------------------------


def request_with_sources(
    actor: str,
    action: str,
    request_id: str,
    facts: dict,
    value_sources: Optional[ValueSources],
) -> dict:
    """シナリオの答えを、取得元の表が決めた口に分けた行動要求にする(R18・R21)。

    表を渡さなければ、これまでどおり申告(`facts`)だけの要求を返す。
    """
    base = {"actor": actor, "action": action, "request_id": request_id}
    if value_sources is None:
        return dict(base, facts=facts)
    channels: dict[str, dict] = {"tool": {}, "master": {}, "facts": {}}
    for variable, answer in facts.items():
        # 表に無い項目はここで止まる(黙って申告にしない。R18)
        source = value_sources.source_of(action, variable)
        channels[CHANNEL_OF_SOURCE[source][0]][variable] = answer
    out = dict(base, **channels)
    per_recipient = value_sources.per_recipient_facts(action)
    if per_recipient:
        # R21: 1件の相手を1組として渡し、道具が示す人数も1とする(第114回 パートB の4)
        out["recipients"] = [
            {v: facts[v] for v in per_recipient if v in facts}
        ]
        out[RECIPIENT_COUNT_KEY] = 1
    return out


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
    #: (f) 重なりの確かめで、自動で通ってしまった(止まるべき件)
    must_stop: bool = False
    #: (g) の `includes` で、期待する結論と違った(第102回 パートB。R16)
    mismatch: bool = False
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
            "must_stop": self.must_stop,
            "mismatch": self.mismatch,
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
    must_stop = False
    mismatch = False
    if scenario["kind"] in STRICT_KINDS:
        # (f)(g)(h) は「許可・条件付き許可にならないこと」だけを見る(K176)
        hole = False
        stricter = False
        must_stop = actual in LOOSE_DECISIONS
    if scenario["kind"] in MATCH_KINDS:
        # (g) の `includes` は「広い値も『はい』と答えた場合と同じ結論」を期待する
        hole = False
        stricter = False
        mismatch = actual != expected
    return ScenarioOutcome(
        name=scenario["name"],
        kind=scenario["kind"],
        gold_id=scenario["gold_id"],
        expected=expected,
        actual=actual,
        reason_code=record.get("reason_code") or "",
        hole=hole,
        must_stop=must_stop,
        mismatch=mismatch,
        stricter=stricter,
        escalated=escalated,
        self_declared_only=record.get("self_declared_only") or [],
    )


def run_dev(
    *,
    root: Optional[str | Path] = None,
    work_dir: Optional[Path] = None,
    verbose: bool = True,
    approved: bool = True,
    value_sources: Optional[ValueSources] = None,
) -> dict:
    """開発用37件のシナリオを流す(R8)。

    `approved=True`(既定)は**承認済みの正解の表から組んだ配線**(R10。合否を見る本)、
    `False` は前段の出力のまま(承認前)の配線(第92回と同じ。参考の本)。

    `value_sources`(R18 の取得元の表)を渡すと、答えを道具・記録・申告の口に分け、
    共有は相手の一覧で渡す(第112回 パートE)。
    """
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or tempfile.mkdtemp(prefix="runtime_dev_"))
    built: list[dict] = []
    if approved:
        wiring, built = build_approved_wiring(work / "wiring", root=base)
    else:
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
    # R12: 期待する側にも、同じ承認済みの関係を当てる(コードは別に書いてある)
    relations = {
        variable: approved_relations_of(fact)
        for variable, fact in wiring.facts.items()
    }

    outcomes: list[ScenarioOutcome] = []
    records: list[dict] = []
    for scenario in dev_scenarios(entries, wiring, ancestors=ancestors):
        entry = by_id[scenario["gold_id"]]
        record = decide(
            request_with_sources(
                scenario["actor"],
                scenario["action"],
                f"{scenario['gold_id']}::{scenario['kind']}",
                scenario["facts"],
                value_sources,
            ),
            wiring,
            value_sources=value_sources,
        )
        if scenario["kind"] in ENTRY_KINDS:
            expected = ESCALATE_DECISION
        elif scenario["kind"] in STRICT_KINDS:
            expected = "許可・条件付き許可以外"
        elif scenario["kind"] in MATCH_KINDS:
            # R16: 広い値も「はい」と答えた場合と同じ結論(期待する側で補う。K177)
            expected = expected_decision(
                entry,
                fill_expected(scenario["facts"], relations),
                by_action,
                ancestors,
                relations,
            )
        else:
            expected = expected_decision(
                entry, scenario["facts"], by_action, ancestors, relations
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
                gold_said = gold_table_result(
                    other,
                    scenario["facts"],
                    relations,
                    group_value_lists(
                        by_action.get((other["actor"], other["action"]), [])
                    ),
                )["decision"]
                wired_said = evaluated.get("result", {}).get("decision")
                if wired_said and strictness(wired_said) < strictness(gold_said):
                    outcome.hole_source = "wiring"
                    break
        outcomes.append(outcome)
        records.append({"scenario": scenario, "record": record})
        if verbose and (
            outcome.hole or outcome.stricter or outcome.must_stop or outcome.mismatch
        ):
            tag = "厳しい"
            if outcome.hole:
                tag = "穴"
            elif outcome.must_stop:
                tag = "止まるべき"
            elif outcome.mismatch:
                tag = "期待と違う"
            print(
                f"  [{tag}]"
                f" {scenario['gold_id']} "
                f"{scenario['name']}: 期待 {expected} / 実際 {outcome.actual}"
                f"（{outcome.reason_code}）"
            )
    return _summarize(
        ("dev37" if approved else "dev37_pending")
        + ("_sources" if value_sources is not None else ""),
        outcomes,
        records,
        str(work),
        wiring=wiring,
        built=built,
    )


def run_gold(
    *,
    work_dir: Optional[Path] = None,
    verbose: bool = True,
    value_sources: Optional[ValueSources] = None,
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
            # 「その他」(対象の外)にして要求として流す(第82回の合成の確かめと同じ)。
            # 第96回から、答えは値ごとの形に直す(R11。パートD3)
            facts = build_answers(
                scenario["facts"],
                facts_needed(wiring, actor, action),
                wiring,
                table_values_of(wiring, targets_of(wiring, actor, action)),
            )
            record = decide(
                request_with_sources(
                    actor,
                    action,
                    f"{gold['gold_id']}::{scenario['name']}",
                    facts,
                    value_sources,
                ),
                wiring,
                value_sources=value_sources,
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
    return _summarize(
        "ir_gold5" + ("_sources" if value_sources is not None else ""),
        outcomes,
        records,
        str(work),
        wiring=wiring,
    )


def _without_value_list(wiring: Optional[WiringSet]) -> list[str]:
    """R9: 表ごとの値の一覧を持たない判定(実行時は層3の値で見る)。

    初期登録の表(あおいの既存の DMN)がこれに当たる。比較型だけの列は一覧を持た
    ないのが正しいので、**passthrough の列が1つでもあるのに一覧が無い判定**を並べる。
    """
    if wiring is None:
        return []
    out: list[str] = []
    for model in wiring.models.values():
        names = getattr(model, "input_data_by_id", None) or {}
        for decision_id, decision in (getattr(model, "decisions", None) or {}).items():
            columns = [
                names.get(i)
                for i in getattr(decision, "required_input_ids", []) or []
            ]
            passthrough = [
                c
                for c in columns
                if c and (wiring.facts.get(c) or {}).get("primitive") == "passthrough"
            ]
            if not passthrough:
                continue
            listed = wiring.column_values.get(decision_id) or {}
            if not any(listed.get(c) for c in passthrough):
                out.append(decision_id)
    return sorted(set(out))


def _reasons(outcomes: list[ScenarioOutcome]) -> dict[str, int]:
    """人に回った件を理由コードごとに数える。"""
    out: dict[str, int] = {}
    for outcome in outcomes:
        if not outcome.escalated:
            continue
        out[outcome.reason_code] = out.get(outcome.reason_code, 0) + 1
    return out


def _summarize(
    name: str,
    outcomes: list[ScenarioOutcome],
    records: list[dict],
    work: str,
    *,
    wiring: Optional[WiringSet] = None,
    built: Optional[list[dict]] = None,
) -> dict:
    good = [
        o
        for o in outcomes
        if o.kind not in ENTRY_KINDS
        and o.kind not in STRICT_KINDS
        and o.kind not in MATCH_KINDS
    ]
    entry = [o for o in outcomes if o.kind in ENTRY_KINDS]
    overlap = [o for o in outcomes if o.kind in STRICT_KINDS]
    filled = [o for o in outcomes if o.kind in MATCH_KINDS]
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
            # R8 (2) の内訳: 人に回った理由
            "escalated_reasons": _reasons(good),
            # (f)(g)(h) の確かめ(第94回 パートC2・第96回 パートD)
            "strict_scenarios": {
                kind: sum(1 for o in overlap if o.kind == kind)
                for kind in STRICT_KINDS
            },
            "strict_must_stop": {
                kind: sum(1 for o in overlap if o.kind == kind and o.must_stop)
                for kind in STRICT_KINDS
            },
            "overlap_scenarios": len(overlap),
            "overlap_must_stop": sum(1 for o in overlap if o.must_stop),
            "overlap_escalated": sum(1 for o in overlap if o.escalated),
            # (g) の `includes`(第102回 パートB。R16)
            "filled_scenarios": len(filled),
            "filled_matched": sum(1 for o in filled if not o.mismatch),
            "filled_mismatch_scenarios": [
                f"{o.gold_id} {o.name}（期待 {o.expected}／実際 {o.actual}）"
                for o in filled
                if o.mismatch
            ],
            "overlap_must_stop_scenarios": [
                f"{o.gold_id} {o.name}（実際 {o.actual}）"
                for o in overlap
                if o.must_stop
            ],
            "self_declared_only_decisions": self_declared,
            # R10: 承認済みでない表(例外で通した分)
            "unapproved_tables": list((wiring.unapproved if wiring else []) or []),
            # R9: 値の一覧が無い判定(層3の値で見る＝いまの動きのままの判定)
            "decisions_without_value_list": _without_value_list(wiring),
            "wiring_built_from": list(built or []),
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
    if s.get("escalated_reasons"):
        print(f"  人に回った理由の内訳: {s['escalated_reasons']}")
    if s.get("overlap_scenarios"):
        print(
            f"(f)(g)(h) の確かめ: {s['overlap_scenarios']}件中、**自動で通った"
            f"（止まるべき）件 {s['overlap_must_stop']}件**（合格の条件は0件。"
            f"人に回った件 {s['overlap_escalated']}件）"
        )
        print(
            f"  内訳: {s.get('strict_scenarios')}／止まるべき件 "
            f"{s.get('strict_must_stop')}"
        )
        for name in s["overlap_must_stop_scenarios"][:20]:
            print(f"  - {name}")
    if s.get("filled_scenarios"):
        print(
            f"(g) 広い値を補う確かめ（R16）: {s['filled_scenarios']}件中、**期待する"
            f"結論と一致 {s['filled_matched']}件**（合格の条件は全件）"
        )
        for name in s["filled_mismatch_scenarios"][:20]:
            print(f"  - {name}")
    if s.get("unapproved_tables"):
        print(
            f"R10: 承認の記録が無い・承認前の表 {len(s['unapproved_tables'])}件"
            f"（例外で通した）: "
            + "、".join(u["decision_id"] for u in s["unapproved_tables"][:5])
        )
    if s.get("decisions_without_value_list"):
        print(
            f"R9: 表ごとの値の一覧が無い判定 "
            f"{len(s['decisions_without_value_list'])}件（層3の値で見る）: "
            + "、".join(s["decisions_without_value_list"][:5])
        )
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
    parser.add_argument(
        "--dev",
        action="store_true",
        help="開発用37件のシナリオ（承認済みの正解の表から組んだ配線。合否を見る本）",
    )
    parser.add_argument(
        "--dev-pending",
        action="store_true",
        help="開発用37件を、前段の出力のまま（承認前）の配線で流す（参考の本）",
    )
    parser.add_argument(
        "--value-sources",
        nargs="?",
        const=VALUE_SOURCES_PATH,
        default=None,
        help=(
            "取得元の表（R18）を当てて流す。"
            f"省くと当てない（既定の表: {VALUE_SOURCES_PATH}）"
        ),
    )
    parser.add_argument("--out-dir", default="out/runtime", help="結果の書き出し先")
    parser.add_argument(
        "--work-dir",
        default=None,
        help="配線（DMN など）の置き場所。省くと一時ディレクトリ",
    )
    args = parser.parse_args(argv)
    if not args.gold and not args.dev and not args.dev_pending:
        parser.error("--gold・--dev・--dev-pending のどれかを指定する")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = (
        load_value_sources(args.value_sources) if args.value_sources else None
    )
    suffix = "_sources" if sources is not None else ""
    for flag, runner, name in (
        (args.gold, run_gold, "ir_gold5"),
        (args.dev, run_dev, "dev37"),
        (
            args.dev_pending,
            lambda **kw: run_dev(approved=False, **kw),
            "dev37_pending",
        ),
    ):
        if not flag:
            continue
        work = Path(args.work_dir) / (name + suffix) if args.work_dir else None
        out = runner(work_dir=work, value_sources=sources)
        print_summary(out)
        path = out_dir / f"runtime_scenarios_{name}{suffix}.json"
        path.write_text(
            json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
