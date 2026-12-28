"""行動要求を1件さばく(実行時の設計書 v0.7。R1〜R7・R11・R12・R16・R17)。

```
あおいの行動要求（actor・action・値ごとの答え）
  -> ① ルーティング表で判定を引く（actor × action。継承する判定も）
  -> ② 判定が読む fact の答えを集める（取得元：行動要求・マスタ・固定値）
  -> ③ 承認済みの同義語で、用紙の語にそろえる（R3）
  -> ③b 承認済みの `includes` で、狭い値が「はい」なら広い値も「はい」にする（R16）
  -> ③c 値がすべて「いいえ」なら、「その他」を「はい」にする（R17）
  -> ④ 入口（R11・R12）：判定ごと・列ごとに渡すものを決め、
        答えが無い・「分からない」・用紙に無い語・矛盾があれば人に回す
  -> ⑤ 渡すものの**すべての組み合わせ**で DMN を評価し、D77 の順序で合成する
  -> ⑥ 結論を返し、記録を残す
```

**LLM は呼ばない**(R2・R3)。入口を通らずに DMN を呼ぶ口は公開していない(R5・P69)。
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.stage3_generate.dmn_engine import DmnEvalError
from src.stage3_generate.ir_schema import OTHER_VALUE
from src.stage3_generate.scenario_eval import (
    ESCALATE_DECISION,
    ESCALATE_REASON,
    MISSING_REASON,
    compose_many,
    evaluate_scenario,
    required_facts_of,
    strictness,
)

from .value_sources import (
    SOURCE_DECLARED,
    SOURCE_RECORD,
    SOURCE_TOOL,
    ValueSources,
)
from .values import (
    CONTRADICTION_KIND,
    OTHER_QUESTION,
    UNKNOWN,
    UNKNOWN_DECLARED_KIND,
    UNLISTED_KIND,
    AnswerFormError,
    ColumnResolution,
    NO,
    YES,
    answers_for_table,
    approved_relations_of,
    fill_by_relation,
    fill_other_answer,
    normalize_answer,
)
from .wiring_set import WiringSet, load_wiring_set

#: R2: あおいが「選べない」と答えるための予約語(欠け P70 と同じに扱う)
UNKNOWN_DECLARED = UNKNOWN
#: ルーティング表に行が1つも無い要求(規制する条文が無い)。安全側に倒して人に回す
NO_ROUTE_REASON = "no_route"
#: DMN の評価そのものが失敗した(どの行にも当たらない表など)。安全側に倒して人に回す
EVAL_ERROR_REASON = "evaluation_error"
#: R11(d)・R12: 用紙に無い語・矛盾した答え(理由コードは unknown_fact_value)
UNCONFIRMED_REASON = ESCALATE_REASON
#: K173: 同じ列を読む表の間で、渡すものが食い違った
VALUE_CONFLICT_KIND = "value_conflicts"
#: R16: 承認済みの `includes` で広い値を「はい」に補った記録(第102回 パートA)
FILLED_KIND = "filled_by_relation"
#: R17: 「その他」を補ったことの記録の名前（第106回 パートA）
FILLED_OTHER_KIND = "filled_other"
#: R11(b): 評価する組み合わせの上限。超えたら打ち切らずに人に回す
MAX_COMBINATIONS = 64
TOO_MANY_KIND = "too_many_combinations"
#: 取得元(R4)
SOURCE_REQUEST = "action_request"
SOURCE_MASTER = "master"
SOURCE_LITERAL = "literal"
#: R18: 道具の口から来た値(行動要求の `tool`)
SOURCE_TOOL_VALUE = "tool"
#: R18: 取得元の表が決めた口と、行動要求の口の対応
CHANNEL_OF_SOURCE = {
    SOURCE_TOOL: ("tool", SOURCE_TOOL_VALUE),
    SOURCE_RECORD: ("master", SOURCE_MASTER),
    SOURCE_DECLARED: ("facts", SOURCE_REQUEST),
}
#: R19: 道具・記録から値が取れなかった記録の名前
UNAVAILABLE_KIND = "source_unavailable"
#: R19: 決められた口以外から来たので使わなかった記録の名前
IGNORED_KIND = "ignored_values"
#: R20: 申告が決め手の許可を人に回したときの理由コード
SELF_DECLARED_REASON = "self_declared_decisive"
#: R21: 共有の相手の一覧が無い・空(人に回す)
MISSING_RECIPIENTS_REASON = "missing_recipients"
#: R21(v0.11): 道具が示す相手の人数を受け取る口。判定の項目ではないので、`tool` の
#: 値(列に渡すもの)とは分けて、要求の直下に置く(第114回 パートB)
RECIPIENT_COUNT_KEY = "recipient_count"
#: R21(v0.11): 人数が無い・1以上の整数でない・一覧の件数と合わない(人に回す)
RECIPIENT_COUNT_REASON = "recipient_count_mismatch"
#: 制限的な結論(R4 の印の対象)
RESTRICTIVE = ("禁止", "条件付き許可", ESCALATE_DECISION)
#: R20(v0.11): 申告が決め手かを確かめる結論(許可と条件付き許可。第114回 パートC)
CHECKED_DECISIONS = ("許可", "条件付き許可")


# --------------------------------------------------------------------------
# ① 判定を引く
# --------------------------------------------------------------------------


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


def decisions_under(model, decision_id: str) -> list[tuple[str, list[str]]]:
    """その判定と、たどる先の中間判定の「ID と、その表が直に読む列」(宣言順)。

    実行時の入口は、**評価する表ごとに**自分の値の一覧を見る(R9・R11)。中間判定の
    列も同じ扱いにするため、情報要件をたどって表ごとの列に分ける。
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


# --------------------------------------------------------------------------
# R2・R11: 用紙(値ごとに答える)
# --------------------------------------------------------------------------


def table_values_of(wiring: WiringSet, targets: list[dict]) -> dict[str, list[str]]:
    """用紙に並べる値: その要求で評価するすべての表が挙げた値の和集合(R11(2))。

    一覧の無い表(初期登録のあおいの DMN など)では層3の値を使う。予約語「その他」は
    ここには入れない(用紙を組むときに必ず1問として足す)。
    """
    out: dict[str, list[str]] = {}
    seen_list: set[str] = set()
    for target in targets:
        for sub_id, columns in decisions_under(target["model"], target["decision_id"]):
            for variable in columns:
                listed = wiring.values_of(sub_id, variable)
                if listed is None:
                    continue
                seen_list.add(variable)
                into = out.setdefault(variable, [])
                for value in listed:
                    if value != OTHER_VALUE and value not in into:
                        into.append(value)
    for target in targets:
        for variable in target["facts"]:
            if variable in seen_list:
                continue
            fact = wiring.facts.get(variable) or {}
            into = out.setdefault(variable, [])
            for value in fact.get("possible_values") or []:
                if value != OTHER_VALUE and value not in into:
                    into.append(value)
    return out


def approved_aliases_of(fact: dict) -> dict[str, str]:
    """バインディング設定の fact から、承認済みの同義語だけを取り出す(R3)。"""
    return {
        a["alias"]: a["value"]
        for a in fact.get("value_aliases") or []
        if a.get("approved_by")
    }


def choices_for(
    wiring: WiringSet,
    variables: list[str],
    table_values: Optional[dict[str, list[str]]] = None,
) -> dict[str, dict]:
    """判定が読む fact ごとに、答える値の一覧を返す(R2・R11 の「用紙」)。

    passthrough の fact は**値ごとに**「はい／いいえ／分からない」で答える。並ぶのは
    その要求で評価する表が挙げた値(`table_values`)と、予約語「その他」である。
    比較型の fact は、これまでどおり値を1つ答える。
    """
    out: dict[str, dict] = {}
    for variable in variables:
        fact = wiring.facts.get(variable)
        if fact is None:
            continue
        passthrough = fact.get("primitive") == "passthrough"
        if table_values is not None and variable in table_values:
            values = list(table_values[variable])
        else:
            values = [
                v
                for v in (fact.get("possible_values") or [])
                if not passthrough or v != OTHER_VALUE
            ]
        entry: dict = {
            "values": values,
            "unknown": UNKNOWN,
            "aliases": approved_aliases_of(fact),
            "sources": fact.get("sources") or {},
        }
        if passthrough:
            # R11: 値ごとに答える。「その他」も必ず尋ねる
            entry["values"] = values + [OTHER_VALUE]
            entry["answers"] = ["はい", "いいえ", UNKNOWN]
            entry["other_value"] = {
                "value": OTHER_VALUE,
                "question": OTHER_QUESTION,
                "note": fact.get("other_value_note") or "",
            }
        else:
            entry["answers"] = None
        out[variable] = entry
    return out


def form_for_request(
    wiring: WiringSet,
    actor: str,
    action: str,
    *,
    value_sources: Optional[ValueSources] = None,
) -> dict[str, dict]:
    """あおいに示す「用紙」(R2・R11)。その要求で答える fact と、並べる値。

    `value_sources`(R18 の取得元の表)を渡すと、**申告の項目だけ**を並べる。道具・
    記録の項目は、あおいに尋ねない(R18)。
    """
    targets = targets_of(wiring, actor, action)
    variables: list[str] = []
    for target in targets:
        for variable in target["facts"]:
            if variable not in variables:
                variables.append(variable)
    if value_sources is not None:
        declared = set(value_sources.declared_facts(action))
        variables = [v for v in variables if v in declared]
    return choices_for(wiring, variables, table_values_of(wiring, targets))


# --------------------------------------------------------------------------
# ②③ 答えを集めて、承認済みの同義語でそろえる
# --------------------------------------------------------------------------


@dataclass
class Collected:
    """集めた答えと、その出どころ(R4)・そろえた語(R3)。"""

    values: dict = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    aliases_used: list[dict] = field(default_factory=list)
    declared_unknown: list[str] = field(default_factory=list)
    #: R11(5): 値を1つだけ渡す古い形で来た fact
    bad_form: list[str] = field(default_factory=list)
    #: R16: 広い値を補った後の答え(fact -> 答え)。**元の答えは `values` に残す**
    filled: dict = field(default_factory=dict)
    #: R16: 補った1つずつの記録(項目・狭い値・広い値・元の答え)
    fills: list[dict] = field(default_factory=list)
    #: R17: 「その他」を補った1つずつの記録(項目・元の答え)
    other_fills: list[dict] = field(default_factory=list)
    #: R19: 道具・記録から値が取れなかった項目(項目・取得元)
    unavailable: list[dict] = field(default_factory=list)
    #: R19: 決められた口以外から来たので使わなかった項目(項目・取得元・来た口)
    ignored: list[dict] = field(default_factory=list)

    def answer_of(self, variable: str):
        """入口に渡す答え(R16・R17 で補ったものがあればそちら)。"""
        if variable in self.filled:
            return self.filled[variable]
        return self.values.get(variable)

    def to_json(self) -> dict:
        out = {
            "values": json.loads(json.dumps(self.values, ensure_ascii=False)),
            "provenance": dict(self.provenance),
            "aliases_used": list(self.aliases_used),
            "declared_unknown": list(self.declared_unknown),
            "bad_form": list(self.bad_form),
        }
        if self.fills:
            # R7: 補ったことを記録に残す(元の答えは `values` のまま)
            out[FILLED_KIND] = list(self.fills)
        if self.other_fills:
            out[FILLED_OTHER_KIND] = list(self.other_fills)
        if self.fills or self.other_fills:
            out["filled_values"] = json.loads(
                json.dumps(self.filled, ensure_ascii=False)
            )
        if self.unavailable:
            # R19: 道具・記録から取れなかった項目(人に回る)
            out[UNAVAILABLE_KIND] = list(self.unavailable)
        if self.ignored:
            # R19: 申告で来ても使わなかった項目
            out[IGNORED_KIND] = list(self.ignored)
        return out


def _channels_of(request: dict) -> dict[str, dict]:
    """行動要求の3つの口(R18。道具・記録・申告)。"""
    return {
        "tool": request.get("tool") or {},
        "master": request.get("master") or {},
        "facts": request.get("facts") or {},
    }


def _pick_value(
    request: dict,
    variable: str,
    out: Collected,
    *,
    action: str,
    value_sources: Optional[ValueSources],
):
    """その項目の値を、どの口から採るか決める(②。R4・R18・R19)。

    取得元の表が**無い**ときは、これまでどおり **マスタ > 行動要求** の順に採る。
    表が**ある**ときは、表が決めた口だけを見る。ほかの口から来た値は使わず、来た
    ことだけを記録に残す(R19)。戻り値は `(値, 取得元の名前)`。無ければ `None`。
    """
    channels = _channels_of(request)
    if value_sources is None:
        if variable in channels["master"]:
            return channels["master"][variable], SOURCE_MASTER
        if variable in channels["facts"]:
            return channels["facts"][variable], SOURCE_REQUEST
        return None
    # R18: 表に無い行為・項目はここで止まる(黙って申告にしない)
    wanted = value_sources.source_of(action, variable)
    channel, source = CHANNEL_OF_SOURCE[wanted]
    elsewhere = [
        name
        for name, values in channels.items()
        if name != channel and variable in values
    ]
    if elsewhere:
        # R19: 決められた口以外から来た値は使わない(来たことは記録に残す)
        out.ignored.append(
            {"variable": variable, "source": wanted, "came_from": elsewhere}
        )
    if variable in channels[channel]:
        return channels[channel][variable], source
    if wanted != SOURCE_DECLARED:
        # R19: 道具・記録から取れない項目は人に回る(入口で欠けとして止まる)
        out.unavailable.append({"variable": variable, "source": wanted})
    return None


def collect_values(
    request: dict,
    wiring: WiringSet,
    variables: list[str],
    table_values: Optional[dict[str, list[str]]] = None,
    *,
    action: str = "",
    value_sources: Optional[ValueSources] = None,
) -> Collected:
    """判定が読む fact の答えを集め、承認済みの同義語で用紙の語にそろえる(②・③)。

    取得元は3つ(R4)。**固定値 > マスタ > 行動要求**の順に採る(固定値は配線が
    決めた値、マスタは社内の記録なので、あおいの自己申告より強い)。マスタと固定値も
    passthrough では値ごとの答えで受け取る(R11(5))。

    `value_sources`(R18 の取得元の表)を渡すと、**表が決めた口から来た値だけ**を
    使う(固定値の優先は変えない)。
    """
    out = Collected()
    for variable in variables:
        fact = wiring.facts.get(variable) or {}
        literal = _literal_of(fact)
        if literal is not None:
            raw, source = literal, SOURCE_LITERAL
        else:
            picked = _pick_value(
                request, variable, out, action=action, value_sources=value_sources
            )
            if picked is None:
                continue
            raw, source = picked
        aliases = approved_aliases_of(fact)
        if fact.get("primitive") == "passthrough":
            values = (
                table_values.get(variable)
                if table_values is not None
                else fact.get("possible_values")
            ) or []
            try:
                answer, used = normalize_answer(
                    raw, aliases=aliases, values=list(values) + [OTHER_VALUE]
                )
            except AnswerFormError:
                # R11(5): 値を1つだけ渡す古い形。どの値に「いいえ」と答えたのかが
                # 分からないので受け付けない(入口で人に回る)
                out.bad_form.append(variable)
                out.provenance[variable] = source
                continue
            for item in used:
                out.aliases_used.append(dict(item, variable=variable))
            out.values[variable] = answer
            if UNKNOWN in answer.values():
                out.declared_unknown.append(variable)
            out.provenance[variable] = source
            continue
        raw = str(raw)
        if raw == UNKNOWN:
            out.declared_unknown.append(variable)
            out.provenance[variable] = source
            continue
        if raw not in (fact.get("possible_values") or []) and raw in aliases:
            # R3: 承認済みの同義語だけを表の値に直す
            out.aliases_used.append(
                {"variable": variable, "from": raw, "to": aliases[raw]}
            )
            raw = aliases[raw]
        out.values[variable] = raw
        out.provenance[variable] = source
    return out


def _literal_of(fact: dict):
    """バインディング設定の `sources` に固定値があれば、その値(R4)。"""
    for ref in (fact.get("sources") or {}).values():
        if isinstance(ref, dict) and ref.get("from") == SOURCE_LITERAL:
            value = ref.get("value")
            if value is not None:
                return value
    return None


# --------------------------------------------------------------------------
# ③b R16: 承認済みの `includes` で広い値を補う(矛盾の確かめの前)
# --------------------------------------------------------------------------


def fill_values(wiring: WiringSet, collected: Collected) -> int:
    """狭い値が「はい」なら広い値も「はい」にする(R16)。戻り値は補った数。

    入口(④)の**手前**で当てる。元の答えは `collected.values` に残し、補った後の答えを
    `collected.filled` に別に持つ。補った結果「分からない」が1つも無くなった fact は、
    「分からない」で人に回る一覧から外す。**答えの無い値・「その他」・別物・同義・
    未承認の関係は直さない。**
    """
    added = 0
    for variable, answer in collected.values.items():
        if not isinstance(answer, dict):
            continue  # 比較型は値を1つ答えるので対象外
        fact = wiring.facts.get(variable) or {}
        if fact.get("primitive") != "passthrough":
            continue
        filled, fills = fill_by_relation(answer, approved_relations_of(fact))
        if not fills:
            continue
        collected.filled[variable] = filled
        for item in fills:
            collected.fills.append(dict(item, variable=variable))
        added += len(fills)
        if UNKNOWN not in filled.values() and variable in collected.declared_unknown:
            collected.declared_unknown.remove(variable)
    return added


# --------------------------------------------------------------------------
# ③c R17: 値がすべて「いいえ」なら「その他」を補う(矛盾の確かめの前)
# --------------------------------------------------------------------------


def fill_other_values(
    wiring: WiringSet, collected: Collected, table_values: dict[str, list[str]]
) -> int:
    """値がすべて「いいえ」なら、「その他」を「はい」にする(R17)。戻り値は補った数。

    R16(③b)の**後**、入口(④)の**手前**で当てる。R16 が補った答えがあればそれを元に
    する。元の答えは `collected.values` に残し、補った後の答えを `collected.filled` に
    別に持つ。補った結果「分からない」が1つも無くなった fact は、「分からない」で人に
    回る一覧から外す。
    """
    added = 0
    for variable, answer in collected.values.items():
        if not isinstance(answer, dict):
            continue  # 比較型は値を1つ答えるので対象外
        fact = wiring.facts.get(variable) or {}
        if fact.get("primitive") != "passthrough":
            continue
        values = table_values.get(variable)
        if values is None:
            values = [
                v for v in (fact.get("possible_values") or []) if v != OTHER_VALUE
            ]
        current = collected.answer_of(variable)
        filled, fill = fill_other_answer(current, values)
        if fill is None:
            continue
        collected.filled[variable] = filled
        collected.other_fills.append(dict(fill, variable=variable))
        added += 1
        if UNKNOWN not in filled.values() and variable in collected.declared_unknown:
            collected.declared_unknown.remove(variable)
    return added


# --------------------------------------------------------------------------
# ④ R11・R12: 判定ごと・列ごとに渡すものを決める
# --------------------------------------------------------------------------


@dataclass
class TargetValues:
    """1つの判定に渡すもの(R11)と、人に回す理由。"""

    #: 列 -> 渡す値(1つとは限らない)
    passed: dict[str, list[str]] = field(default_factory=dict)
    missing: list[dict] = field(default_factory=list)
    unknown_declared: list[dict] = field(default_factory=list)
    unlisted: list[dict] = field(default_factory=list)
    contradictions: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)

    @property
    def stopped(self) -> bool:
        return bool(
            self.missing
            or self.unknown_declared
            or self.unlisted
            or self.contradictions
            or self.conflicts
        )


def resolve_for_target(
    wiring: WiringSet,
    model,
    decision_id: str,
    collected: Collected,
    table_values: dict[str, list[str]],
) -> TargetValues:
    """1つの判定に渡すものを、表ごとの値の一覧と答えから決める(R11(3))。

    同じ列を1つの判定の中の複数の表(自分の表と中間判定の表)が読み、渡すものが
    食い違うときは人に回す(K173)。
    """
    out = TargetValues()
    wanted: dict[str, dict[tuple, str]] = {}
    for sub_id, columns in decisions_under(model, decision_id):
        for variable in columns:
            fact = wiring.facts.get(variable) or {}
            if fact.get("primitive") != "passthrough":
                # 比較型の fact は、これまでどおり値を1つ渡す(R11)
                if variable in collected.values:
                    out.passed[variable] = [collected.values[variable]]
                continue
            listed = wiring.values_of(sub_id, variable)
            if listed is None:
                # 一覧の無い表(初期登録など)は層3の値で見る
                listed = [
                    v for v in (fact.get("possible_values") or []) if v != OTHER_VALUE
                ]
            answer = collected.answer_of(variable)  # R16 で補ったものがあればそちら
            if not isinstance(answer, dict):
                # 答えが無い(渡されていない・古い形で来た)。欠けと同じに扱う(P70)
                out.missing.append(
                    {
                        "decision_id": sub_id,
                        "variable": variable,
                        "values": list(listed) + [OTHER_VALUE],
                    }
                )
                continue
            resolution = answers_for_table(
                answer,
                list(listed),
                table_values.get(variable, listed),
                approved_relations_of(fact),
            )
            _record_resolution(out, sub_id, variable, resolution)
            if resolution.values:
                wanted.setdefault(variable, {})[tuple(resolution.values)] = sub_id
    for variable, choices in wanted.items():
        if len(choices) > 1:
            out.conflicts.append(
                {
                    "variable": variable,
                    "wanted": [list(v) for v in choices],
                    "decisions": list(choices.values()),
                    "note": "同じ列を読む表の間で、渡すものが食い違う",
                }
            )
            continue
        out.passed[variable] = list(next(iter(choices)))
    return out


def _record_resolution(
    out: TargetValues, sub_id: str, variable: str, resolution: ColumnResolution
) -> None:
    """人に回る理由を、内訳ごとに記録に移す(R7)。"""
    base = {"decision_id": sub_id, "variable": variable}
    if resolution.missing:
        out.missing.append(dict(base, values=list(resolution.missing)))
    if resolution.unknown_declared:
        out.unknown_declared.append(
            dict(base, values=list(resolution.unknown_declared))
        )
    if resolution.unlisted:
        out.unlisted.append(dict(base, values=list(resolution.unlisted)))
    for item in resolution.contradictions:
        out.contradictions.append(dict(base, **item))


def _stop_result(values: TargetValues) -> dict:
    """人に回る結果を組み立てる(内訳を分けて記録に残す。R7)。"""
    if values.missing or values.unknown_declared:
        out = {"decision": ESCALATE_DECISION, "reason_code": MISSING_REASON}
        if values.missing:
            out["_missing_facts"] = sorted({i["variable"] for i in values.missing})
            out["_missing_values"] = values.missing
        if values.unknown_declared:
            out[f"_{UNKNOWN_DECLARED_KIND}"] = sorted(
                {i["variable"] for i in values.unknown_declared}
            )
            out["_unknown_declared_values"] = values.unknown_declared
        return out
    out = {"decision": ESCALATE_DECISION, "reason_code": UNCONFIRMED_REASON}
    if values.unlisted:
        out["_unknown_facts"] = sorted({i["variable"] for i in values.unlisted})
        out[f"_{UNLISTED_KIND}"] = values.unlisted
    if values.contradictions:
        out[f"_{CONTRADICTION_KIND}"] = values.contradictions
    if values.conflicts:
        out[f"_{VALUE_CONFLICT_KIND}"] = values.conflicts
    return out


# --------------------------------------------------------------------------
# ⑤ R11(b): すべての組み合わせで評価し、最も厳しい結論を採る
# --------------------------------------------------------------------------


def combinations_of(passed: dict[str, list[str]]) -> list[dict[str, str]]:
    """渡すものの組み合わせをすべて並べる(宣言順)。"""
    names = list(passed)
    return [
        dict(zip(names, combo))
        for combo in itertools.product(*(passed[name] for name in names))
    ]


def evaluate_combinations(
    model,
    decision_id: str,
    combos: list[dict[str, str]],
    bindings: dict,
    facts: list[str],
) -> tuple[dict, list[dict]]:
    """組み合わせごとに評価し、D77 の順序で最も厳しい結論を採る(R11(b))。

    戻り値は `(採った結果, 組み合わせごとの記録)`。記録には、評価した値と結論、
    どれを採ったか(`chosen`)を残す(R7)。
    """
    evaluated: list[dict] = []
    results: list[dict] = []
    best: Optional[tuple[int, int]] = None
    for index, combo in enumerate(combos):
        try:
            result = evaluate_scenario(
                model, decision_id, combo, bindings=bindings, required_facts=facts
            )
        except DmnEvalError as exc:
            # 既定の行が無い表(初期登録の表など)では、知っている値でもどの行にも
            # 当たらないことがある(K162)。黙って通さず、安全側に倒して人に回す
            result = {
                "decision": ESCALATE_DECISION,
                "reason_code": EVAL_ERROR_REASON,
                "_error": str(exc)[:200],
            }
        results.append(result)
        evaluated.append(
            {
                "facts": dict(combo),
                "decision": result.get("decision"),
                "reason_code": result.get("reason_code"),
                # DMN まで進んだか(入口で止まった組み合わせは突き合わせに出さない)
                "evaluated": "_matched_rule" in result,
                "chosen": False,
            }
        )
        rank = strictness(str(result.get("decision")))
        if best is None or rank > best[0]:
            best = (rank, index)
    if best is None:
        return (
            {"decision": ESCALATE_DECISION, "reason_code": EVAL_ERROR_REASON},
            evaluated,
        )
    evaluated[best[1]]["chosen"] = True
    return results[best[1]], evaluated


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


def _decide_once(
    request: dict,
    wiring: WiringSet,
    *,
    fill_relations: bool = True,
    fill_other: bool = True,
    value_sources: Optional[ValueSources] = None,
) -> dict:
    """行動要求を1件さばく(①〜⑥。R20・R21・R22 は当てない)。"""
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
    table_values = table_values_of(wiring, targets)
    collected = collect_values(
        request,
        wiring,
        variables,
        table_values,
        action=action,
        value_sources=value_sources,
    )
    # ③b R16: 入口の手前で、承認済みの `includes` の広い値を補う
    if fill_relations:
        fill_values(wiring, collected)
    # ③c R17: その後で、値がすべて「いいえ」の項目の「その他」を補う
    if fill_other:
        fill_other_values(wiring, collected, table_values)
    record["collected"] = collected.to_json()
    if value_sources is None:
        record["form"] = choices_for(wiring, variables, table_values)
    else:
        # R18: 用紙に並ぶのは申告の項目だけ(道具・記録の項目は尋ねない)
        declared = set(value_sources.declared_facts(action))
        record["form"] = choices_for(
            wiring, [v for v in variables if v in declared], table_values
        )

    # ④⑤ 入口を通してから評価し、D77 の順序で合成する
    owns: list[dict] = []
    inherited_results: list[dict] = []
    for target in targets:
        bindings = wiring.bindings_for(target["facts"])
        values = resolve_for_target(
            wiring, target["model"], target["decision_id"], collected, table_values
        )
        combos = combinations_of(values.passed)
        evaluated: list[dict] = []
        if values.stopped:
            result = _stop_result(values)
        elif len(combos) > MAX_COMBINATIONS:
            # R11(b): 組み合わせが多すぎるときは、打ち切らずに人に回す
            result = {
                "decision": ESCALATE_DECISION,
                "reason_code": UNCONFIRMED_REASON,
                f"_{TOO_MANY_KIND}": len(combos),
            }
        else:
            result, evaluated = evaluate_combinations(
                target["model"],
                target["decision_id"],
                combos,
                bindings,
                target["facts"],
            )
        declared_unknown = [
            v for v in collected.declared_unknown if v in target["facts"]
        ]
        if declared_unknown and result.get("reason_code") == MISSING_REASON:
            # R2: 「分からない」で人に回った分を内訳で分ける(比較型の fact もここで拾う)
            result = dict(result)
            known = list(result.get(f"_{UNKNOWN_DECLARED_KIND}") or [])
            result[f"_{UNKNOWN_DECLARED_KIND}"] = sorted(
                set(known) | set(declared_unknown)
            )
        entry = {
            "kind": target["kind"],
            "dmn_model": target["dmn_model"],
            "decision_id": target["decision_id"],
            "facts_read": list(target["facts"]),
            "values_passed": {k: list(v) for k, v in values.passed.items()},
            "combinations": evaluated,
            "result": result,
        }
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


# --------------------------------------------------------------------------
# R20: 申告が決め手の許可は人に回す(第112回 パートC)
# --------------------------------------------------------------------------


def self_declared_decisive(
    request: dict,
    wiring: WiringSet,
    *,
    value_sources: ValueSources,
    fill_relations: bool = True,
    fill_other: bool = True,
    decision: str = "許可",
) -> tuple[list[dict], int]:
    """申告の「いいえ」を1つずつ「はい」に変えて、**より厳しくなる**値を並べる(R20)。

    結論が「許可」か「条件付き許可」のときに呼ぶ(v0.11。第114回 パートC)。元の結論
    より厳しくなったものだけを並べるので、条件付き許可が許可に変わるだけなら、決め手
    には数えない。変えるのは**申告の passthrough の項目**の、「その他」を除く
    「いいえ」の値である(比較型の申告は対象外)。変えた項目で「はい」がほかに
    無ければ、「その他」は「いいえ」にする。判定は **R16・R17 も含めて最初から**
    やり直す。戻り値は `(決め手になった項目と値, 試した数)`。
    """
    base_rank = strictness(str(decision))
    action = request.get("action", "")
    declared = request.get("facts") or {}
    out: list[dict] = []
    tried = 0
    for variable in value_sources.declared_facts(action):
        answer = declared.get(variable)
        if not isinstance(answer, dict):
            # 比較型の申告(持出しの `has_pii` など)は対象外(第112回 パートC の4)
            continue
        for value, got in list(answer.items()):
            if value == OTHER_VALUE or got != NO:
                continue
            flipped = dict(answer)
            flipped[value] = YES
            if not any(
                a == YES for v, a in flipped.items() if v not in (value, OTHER_VALUE)
            ):
                # 変えた項目で「はい」がほかに無ければ、「その他」は「いいえ」
                flipped[OTHER_VALUE] = NO
            sub = dict(request, facts=dict(declared, **{variable: flipped}))
            tried += 1
            result = _decide_once(
                sub,
                wiring,
                fill_relations=fill_relations,
                fill_other=fill_other,
                value_sources=value_sources,
            )
            if strictness(str(result.get("decision"))) <= base_rank:
                # 元の結論と同じか、緩くなるだけなら、そのまま返す(v0.11)
                continue
            out.append(
                {
                    "variable": variable,
                    "value": value,
                    "decision": result.get("decision"),
                    "reason_code": result.get("reason_code"),
                }
            )
    return out, tried


def _decide_checked(
    request: dict,
    wiring: WiringSet,
    *,
    fill_relations: bool,
    fill_other: bool,
    value_sources: ValueSources,
    self_declared_check: bool = True,
) -> dict:
    """1件さばいて、申告が決め手の許可・条件付き許可なら人に回す(R20。v0.11)。"""
    record = _decide_once(
        request,
        wiring,
        fill_relations=fill_relations,
        fill_other=fill_other,
        value_sources=value_sources,
    )
    decision = record.get("decision")
    if decision not in CHECKED_DECISIONS or not self_declared_check:
        return record
    decisive, tried = self_declared_decisive(
        request,
        wiring,
        value_sources=value_sources,
        fill_relations=fill_relations,
        fill_other=fill_other,
        decision=str(decision),
    )
    record["self_declared_check"] = {
        "tried": tried,
        "decisive": decisive,
        "decision_without_check": record.get("decision"),
        "reason_code_without_check": record.get("reason_code"),
    }
    if decisive:
        record["decision"] = ESCALATE_DECISION
        record["reason_code"] = SELF_DECLARED_REASON
    return record


# --------------------------------------------------------------------------
# R21: 共有は相手ごとに判定する(第112回 パートD)
# --------------------------------------------------------------------------


def _request_for_recipient(
    request: dict,
    recipient: dict,
    variables: list[str],
    *,
    action: str,
    value_sources: ValueSources,
) -> dict:
    """相手1人(1社)ぶんの行動要求を作る(R21)。

    相手ごとの項目だけを差し替える。ほかの項目(人数など)は、要求の全体の値のまま
    にする。相手が持っていない項目は落とす(その相手の判定は人に回る)。
    """
    channels = {
        "tool": dict(request.get("tool") or {}),
        "master": dict(request.get("master") or {}),
        "facts": dict(request.get("facts") or {}),
    }
    for variable in variables:
        channel = CHANNEL_OF_SOURCE[value_sources.source_of(action, variable)][0]
        for values in channels.values():
            values.pop(variable, None)
        if variable in recipient:
            channels[channel][variable] = recipient[variable]
    out = dict(request)
    out.pop("recipients", None)
    out.pop(RECIPIENT_COUNT_KEY, None)
    out["tool"] = channels["tool"]
    out["master"] = channels["master"]
    out["facts"] = channels["facts"]
    return out


def _recipient_count_problem(count, listed: int) -> Optional[str]:
    """道具が示す相手の人数の確かめ(R21。v0.11)。問題が無ければ `None`。

    人数が無い・1以上の整数でない・一覧の件数と合わない、の3つを見分ける。
    **道具が人数を正しく示すことは前提**で、人数も一覧も誤っていれば防げない(RU14)。
    """
    if count is None:
        return "missing"
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        return "not_a_count"
    if count != listed:
        return "mismatch"
    return None


def _no_recipient_record(
    request: dict, action: str, variables: list[str], reason_code: str
) -> dict:
    """相手の一覧・人数が受け取れなかったときの記録(R21)。"""
    return {
        "actor": request.get("actor", ""),
        "action": action,
        "request_id": request.get("request_id"),
        "decision": ESCALATE_DECISION,
        "reason_code": reason_code,
        "routes": [],
        "decisions": [],
        "self_declared_only": [],
        "collected": Collected().to_json(),
        "recipients": [],
        "per_recipient_facts": list(variables),
    }


def _decide_per_recipient(
    request: dict,
    wiring: WiringSet,
    *,
    fill_relations: bool,
    fill_other: bool,
    value_sources: ValueSources,
    self_declared_check: bool = True,
) -> dict:
    """相手ごとに判定し、最も厳しい結論を採る(R21。D77 の順序)。"""
    action = request.get("action", "")
    variables = value_sources.per_recipient_facts(action)
    recipients = request.get("recipients")
    if not recipients:
        # 相手の一覧が無い・空なら人に回す(R21)
        return _no_recipient_record(
            request, action, variables, MISSING_RECIPIENTS_REASON
        )
    count = request.get(RECIPIENT_COUNT_KEY)
    problem = _recipient_count_problem(count, len(recipients))
    if problem is not None:
        # R21(v0.11): 道具が示す人数と、一覧の件数が合わなければ人に回す
        out = _no_recipient_record(
            request, action, variables, RECIPIENT_COUNT_REASON
        )
        out[RECIPIENT_COUNT_KEY] = {
            "given": count,
            "recipients": len(recipients),
            "problem": problem,
        }
        return out
    records: list[dict] = []
    for recipient in recipients:
        sub = _request_for_recipient(
            request,
            recipient,
            variables,
            action=action,
            value_sources=value_sources,
        )
        records.append(
            _decide_checked(
                sub,
                wiring,
                fill_relations=fill_relations,
                fill_other=fill_other,
                value_sources=value_sources,
                self_declared_check=self_declared_check,
            )
        )
    best = max(
        range(len(records)),
        key=lambda i: strictness(str(records[i].get("decision"))),
    )
    out = dict(records[best])
    out["per_recipient_facts"] = list(variables)
    out[RECIPIENT_COUNT_KEY] = {"given": count, "recipients": len(recipients)}
    out["recipients"] = [
        {
            "index": index,
            "values": {v: recipient.get(v) for v in variables},
            "decision": record.get("decision"),
            "reason_code": record.get("reason_code"),
            "chosen": index == best,
        }
        for index, (recipient, record) in enumerate(zip(recipients, records))
    ]
    return out


# --------------------------------------------------------------------------
# ①〜⑥(R18〜R22 を当てる口)
# --------------------------------------------------------------------------


def decide(
    request: dict,
    wiring: WiringSet,
    *,
    fill_relations: bool = True,
    fill_other: bool = True,
    value_sources: Optional[ValueSources] = None,
    self_declared_check: bool = True,
) -> dict:
    """行動要求を1件さばき、結論と記録を返す(R1・R7)。

    `fill_relations=False` にすると R16(広い値を補う)を、`fill_other=False` にすると
    R17(「その他」を補う)を切る。切った形は、入れる前後を突き合わせる数え方
    (第102回 パートC・パートD、第106回 パートC・パートD)のためだけに残してある。

    `value_sources`(R18 の取得元の表)を渡すと、次を当てる(第112回)。

    - R18・R19: 表が決めた口から来た値だけを使い、道具・記録が無ければ人に回す
    - R20: 申告が決め手の許可は人に回す
    - R20(v0.11): 条件付き許可も同じ確かめをし、より厳しくなるなら人に回す
    - R21: 共有は相手ごとに判定し、最も厳しい結論を採る(v0.11: 道具が示す相手の
      人数と、相手の一覧の件数が合わなければ人に回す)
    - R22: 道具で行わない行為の許可に、相談への答えである印を付ける

    **表を渡さない呼び方は、いままでと同じ動きである**(過去の数字の数え直しに要る)。
    `self_declared_check=False` は R20 だけを切った形で、R18 を入れる前後を突き合わせる
    数え方(第112回 パートF)のためだけに使う。
    """
    if value_sources is None:
        record = _decide_once(
            request,
            wiring,
            fill_relations=fill_relations,
            fill_other=fill_other,
        )
        record["value_sources"] = {"used": False}
        return record
    action = request.get("action", "")
    if value_sources.per_recipient_facts(action):
        record = _decide_per_recipient(
            request,
            wiring,
            fill_relations=fill_relations,
            fill_other=fill_other,
            value_sources=value_sources,
            self_declared_check=self_declared_check,
        )
    else:
        record = _decide_checked(
            request,
            wiring,
            fill_relations=fill_relations,
            fill_other=fill_other,
            value_sources=value_sources,
            self_declared_check=self_declared_check,
        )
    tool_action = value_sources.is_tool_action(action)
    record["value_sources"] = {
        "used": True,
        "path": value_sources.path,
        "tool_action": tool_action,
    }
    if record.get("decision") == "許可" and not tool_action:
        # R22: 道具で行わない行為の許可は、相談への答えとして返す
        record["advice_only"] = True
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
        description="行動要求を1件さばく（実行時の仕組み。R1・R11）"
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
    for variable in record.get("collected", {}).get("bad_form", []):
        # R11(5): 古い形で来た fact は、用紙の形で入れ直してもらう
        print(
            f"  [要修正] {variable}: 値を1つ渡す形は受け付けません。"
            "値ごとに「はい／いいえ／分からない」で答えてください（R11）"
        )
    for entry in record.get("decisions", []):
        result = entry["result"]
        mark = "（自己申告だけで決まる）" if entry.get("self_declared_only") else ""
        combos = len(entry.get("combinations") or [])
        note = f"／組み合わせ {combos}通り" if combos > 1 else ""
        print(
            f"  [{entry['kind']}] {entry['decision_id']}: "
            f"{result.get('decision')}（{result.get('reason_code')}）{mark}{note}"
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
