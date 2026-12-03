"""層3(fact 台帳)を前段から読み書きする型(前段設計書10章・P37・P42)。

事実の抽出(第2要素)は、**層3に登録済みの fact の値と完全に一致するか**で既存の fact を
使うかを決める(P37)。LLM には「どの fact と同じ列か」を聞くが、その答えでは寄せない。
この module は、その「値の一致」をプログラムで確かめるための台帳である。

第1要素の `action_ledger.py` と同じ作りにしてある(登録簿が規範で、評価では正解を足し
ながら育てる。P42)。違いは次の2点。

| 点 | Action 台帳 | fact 台帳(層3) |
| --- | --- | --- |
| 寄せる根拠 | 中心の動詞の一致(P27) | **値の完全一致**(P37) |
| 置き場所 | 登録簿の `action_ledger` | 登録簿の `fact_registry`(層3。D2) |

## 値を比べるときに除く値

- **予約語「その他」**(D45)は、条文が挙げた値ではなく「知っている状態だが条文の値では
  ない」ことを表す構造上の語なので、一致の相手から外す。条文から抜き出した語句が
  「その他」に一致することは、意味の上であり得ない
- 比較型(exact_match など)の `possible_values` はプリミティブの定義から決まる
  (D59)。P37 は一致の相手を **passthrough の fact** と定めているので、比較型は
  `match_value()` の相手にしない。ただし、値が比較型の fact の値と同じだったことは
  `duplicate_check()` が拾い、`fact_possible_duplicate`(疑い)で人に見せる
  (P41。あおいの初期登録では「一致」を3つの比較型の fact が共有しており、値だけでは
  どの fact かが決まらない)
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Optional

from src.stage3_generate.ir_schema import (
    OTHER_VALUE,
    FactDef,
    derived_possible_values,
)
from src.stage3_generate.registry import action_ancestors

# 「該当なし」の選択(P5 と同じ扱い)。手順3b の答えの選択肢に入れる。
NO_MATCH = "該当なし"

# 新規候補の名前が既存の fact に近いかのしきい値(P41。第53回 要判断3【v0.14】)。
# fact の名前は英語の snake_case なので、**名前を語に割った語の集合の重なり**
# (Jaccard 係数)で見る。2語＋2語で語が1つ重なると 1/3 になるので、しきい値は 1/3。
#
# 文字列の比(difflib)は、語の境目を見ないため、意味の違う名前を近いと判定した。
# recipient_authorization と usage_authorization は比 0.76 で「近い」になるが、
# 重なるのは接尾辞 authorization だけで、指すものは提供先の許可と使用の許可で違う。
# そこで**接尾辞だけの一致は近いと見ない**(第53回 要判断3)。
FACT_NAME_OVERLAP_THRESHOLD = 1 / 3
#: 互換のために残す名前(`to_json` の `threshold` が指すもの)
FACT_NAME_RATIO_THRESHOLD = FACT_NAME_OVERLAP_THRESHOLD


def fact_name_words(name: str) -> list[str]:
    """fact の名前(snake_case)を語に割る。"""
    return [w for w in str(name).lower().split("_") if w]


def fact_name_overlap(a: str, b: str) -> float:
    """名前を語に割った語の集合の重なり(Jaccard 係数。0〜1)。"""
    wa, wb = set(fact_name_words(a)), set(fact_name_words(b))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def shared_words_are_suffix_only(a: str, b: str) -> bool:
    """重なる語が「どちらの名前でも最後の語」1つだけか(接尾辞だけの一致)。"""
    wa, wb = fact_name_words(a), fact_name_words(b)
    if not wa or not wb:
        return False
    shared = set(wa) & set(wb)
    if len(shared) != 1:
        return False
    word = next(iter(shared))
    return wa[-1] == word and wb[-1] == word and len(wa) > 1 and len(wb) > 1


def fact_names_are_close(a: str, b: str) -> bool:
    """名前が近いか(語の集合の重なりで見る。接尾辞だけの一致は近いと見ない)。"""
    if fact_name_overlap(a, b) < FACT_NAME_OVERLAP_THRESHOLD:
        return False
    return not shared_words_are_suffix_only(a, b)


def fact_name_ratio(a: str, b: str) -> float:
    """名前の近さの数値(語の集合の重なり)。記録に残すために使う。"""
    return fact_name_overlap(a, b)


@dataclass
class FactEntry:
    """層3の1件(IR v2 設計書4.3節の出力の形)。

    登録簿の `fact_registry` のエントリをそのまま持つ。比較型の `possible_values` は
    プリミティブの定義から導いた値が入っている(D59・D70)。
    """

    variable: str
    primitive: str
    possible_values: list[str] = field(default_factory=list)
    other_value_note: Optional[str] = None
    sources: dict = field(default_factory=dict)
    comparison_kind: Optional[str] = None
    approved_by: Optional[str] = None
    defined_by: str = ""
    provenance: dict = field(default_factory=dict)

    @property
    def is_passthrough(self) -> bool:
        return self.primitive == "passthrough"

    def clause_values(self) -> list[str]:
        """条文の語句と比べる値(予約語「その他」を除く。D45)。"""
        return [v for v in self.possible_values if v != OTHER_VALUE]

    def to_json(self) -> dict:
        out = {
            "variable": self.variable,
            "primitive": self.primitive,
            "possible_values": list(self.possible_values),
            "sources": dict(self.sources),
            "comparison_kind": self.comparison_kind,
            "approved_by": self.approved_by,
            "other_value_note": self.other_value_note,
            "defined_by": self.defined_by,
            "provenance": dict(self.provenance),
        }
        return out

    @classmethod
    def from_json(cls, payload: dict) -> "FactEntry":
        return cls(
            variable=payload["variable"],
            primitive=payload["primitive"],
            possible_values=list(payload.get("possible_values") or []),
            other_value_note=payload.get("other_value_note"),
            sources=dict(payload.get("sources") or {}),
            comparison_kind=payload.get("comparison_kind"),
            approved_by=payload.get("approved_by"),
            defined_by=payload.get("defined_by", ""),
            provenance=dict(payload.get("provenance") or {}),
        )

    @classmethod
    def from_fact_def(cls, fact: FactDef, *, clause_ref: str = "") -> "FactEntry":
        """IR の `new_facts` の1件を層3のエントリにする(配線ジェネレータと同じ形)。"""
        payload = fact.to_json()
        entry = cls.from_json(payload)
        entry.defined_by = clause_ref
        entry.provenance = {"origin": "regulation_clause", "clause_ref": clause_ref}
        return entry


@dataclass
class FactDuplicateCheck:
    """新規候補の fact が既存の fact に近いか(P41 の fact_possible_duplicate)。

    見るのは3つで、1つでも当たれば近いとする(ゲートを1つのスコアに混ぜない思想)。

    1. 名前が既存の fact と同じ(`collides`)
    2. 名前を語に割った語の集合の重なりがしきい値を超える(接尾辞だけの一致は除く)
    3. 候補の値が既存の fact の値と同じものを含む(**比較型も見る**)
    """

    variable: str
    closest: Optional[str] = None
    name_ratio: float = 0.0
    collides: bool = False
    shared_values: list[dict] = field(default_factory=list)
    reason: str = ""
    # 手順3a が「別の行為の fact」として寄せなかった fact の名前(Q1)
    out_of_scope_facts: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return bool(self.collides or self.shared_values or self.reason)

    @property
    def scope_check_only(self) -> bool:
        """近いと見た理由が「別の行為の fact と値が一致した」ことだけか(Q1)。

        P37 改訂【v0.13】で寄せ先を同じ行為の fact に限ったので、別の行為の fact と
        値が一致した値は新規候補に入る。その候補は必ず「候補の値が既存の fact の値と
        同じ」で近いと判定されるが、これは**寄せ先の確認**であって誤報ではない
        (第52回 Q1)。

        名前の類似も同じことを指すことがある(「使用の許可」の列に寄せなかったので
        「提供先の許可」を作る、という場面では名前も似る)。そこで、近いと見た相手が
        **寄せなかった fact そのもの**であるときだけ別枠にし、名前の衝突や、寄せなかった
        fact 以外との一致が混ざっていれば誤報の側に残す(迷ったら重い側)。
        """
        if not self.flagged or self.collides:
            return False
        if not self.shared_values:
            return False
        if not all(s.get("out_of_scope") for s in self.shared_values):
            return False
        if (
            self.closest is not None
            and fact_names_are_close(self.variable, self.closest)
            and self.closest not in self.out_of_scope_facts
        ):
            return False
        return True

    def to_json(self) -> dict:
        return {
            "variable": self.variable,
            "closest": self.closest,
            "name_ratio": round(self.name_ratio, 3),
            "collides": self.collides,
            "shared_values": [dict(s) for s in self.shared_values],
            "out_of_scope_facts": list(self.out_of_scope_facts),
            "flagged": self.flagged,
            "scope_check_only": self.scope_check_only,
            "reason": self.reason,
            "threshold": FACT_NAME_RATIO_THRESHOLD,
        }


@dataclass
class FactWiring:
    """層1・層2の配線から「その行為の決定表が使っている fact」を求める(P37 改訂)。

    P37 改訂【v0.13】は、手順3a で寄せる相手を **同じ行為(Action)の既存の決定表が
    入力列に使っている passthrough の fact** に限る。汎用の値(「許可なし」「一致」)は
    複数の列に出てくるので、値だけでは列が決まらず、正解どおりに入れても重大な誤りに
    なった(第49回)。寄せ先を絞る根拠は、**LLM に聞かず登録簿の配線から求める**。

    どの表がその行為のものかは、層1の `entry_points`(D16)で決まる。中間判定は
    `entry_points` が空なので、呼び口の表が `depends_on_decisions` でたどる先として
    集める(本人確認判定・情報分類判定は「送信」の判定の一部である)。

    抽象的な Action(提供など)の表が使う fact は、子の Action の条文では**寄せる相手に
    含めない**(第50回 HANDOFF パートA2)。含めないことで出た取りこぼしは
    `ancestor_facts()` で数える。
    """

    tables: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    action_ledger: list[dict] = field(default_factory=list)

    @classmethod
    def from_registry(cls, registry) -> "FactWiring":
        return cls(
            tables=[dict(t) for t in registry.decision_tables],
            rows=[dict(r) for r in registry.rule_rows],
            action_ledger=[dict(a) for a in registry.action_ledger],
        )

    # ---- 更新(教師あり。P42) ----

    def add_table(self, table: dict) -> None:
        self.tables.append(dict(table))

    def add_row(self, row: dict) -> None:
        self.rows.append(dict(row))

    # ---- 検索 ----

    def table_ids_of_action(self, action: str) -> list[str]:
        """その行為の決定表(呼び口の表と、それがたどる中間判定)の id。"""
        if not action:
            return []
        by_decision = {
            t.get("decision_id"): t for t in self.tables if t.get("decision_id")
        }
        ids: list[str] = []
        frontier: list[dict] = []
        for table in self.tables:
            for point in table.get("entry_points") or []:
                if point.get("action") == action:
                    frontier.append(table)
                    break
        while frontier:
            table = frontier.pop(0)
            tid = table.get("decision_table_id")
            if tid in ids:
                continue
            if tid:
                ids.append(tid)
            for decision_id in table.get("depends_on_decisions") or []:
                nxt = by_decision.get(decision_id)
                if nxt is not None:
                    frontier.append(nxt)
        return ids

    def facts_of_tables(self, table_ids: list[str]) -> list[str]:
        """その決定表が入力に使っている fact の名前(層1の列と層2の行の両方)。

        「情報分類判定.sensitivity」のようなドット参照は別の判定の出力なので除く。
        """
        out: list[str] = []
        for tid in table_ids:
            for table in self.tables:
                if table.get("decision_table_id") != tid:
                    continue
                for name in table.get("input_columns") or []:
                    if "." in name or name in out:
                        continue
                    out.append(name)
        for row in self.rows:
            if row.get("decision_table_id") not in table_ids:
                continue
            for name in (row.get("conditions") or {}):
                if "." in name or name in out:
                    continue
                out.append(name)
        return out

    def facts_of_action(self, action: str) -> list[str]:
        """その行為の決定表が使っている fact(手順3a で寄せてよい相手)。"""
        return self.facts_of_tables(self.table_ids_of_action(action))

    def actions_of_fact(self, variable: str) -> list[str]:
        """その fact を入力に使っている決定表の呼び口の行為(宣言順)。"""
        owners: list[str] = []
        for table in self.tables:
            ids = [table.get("decision_table_id")]
            names = self.facts_of_tables([i for i in ids if i])
            if variable not in names:
                continue
            for point in table.get("entry_points") or []:
                action = point.get("action")
                if action and action not in owners:
                    owners.append(action)
        # 中間判定(entry_points が空)の fact は、その表をたどる呼び口の行為のもの
        if not owners:
            for table in self.tables:
                for point in table.get("entry_points") or []:
                    action = point.get("action")
                    if not action or action in owners:
                        continue
                    if variable in self.facts_of_action(action):
                        owners.append(action)
        return owners

    def ancestor_facts(self, action: str) -> list[str]:
        """祖先(抽象的な Action)の決定表が使っている fact(寄せる相手には含めない)。"""
        out: list[str] = []
        for ancestor in action_ancestors(self.action_ledger, action):
            for name in self.facts_of_action(ancestor):
                if name not in out:
                    out.append(name)
        return out


@dataclass
class ValueMatch:
    """手順3a の記録: 1つの値が層3の passthrough の fact と一致したか(P37 改訂)。

    `matches` は**同じ行為の決定表が使っている** passthrough の fact の一致である。
    値は一致したが別の行為の fact だったものは `out_of_scope` に入り、寄せずに
    手順3b の提案に回る(P37 改訂【v0.13】)。
    """

    value: str
    matches: list[str] = field(default_factory=list)
    reason: str = ""
    # 値は一致したが、この行為の決定表が使っていない fact(寄せない)
    out_of_scope: list[dict] = field(default_factory=list)
    # 寄せる相手の範囲(その行為の決定表が使っている passthrough の fact)
    scope: Optional[list[str]] = None

    @property
    def chosen(self) -> Optional[str]:
        """一致が1つならその fact、2つ以上なら宣言順の1つ目(手順3a)。"""
        return self.matches[0] if self.matches else None

    @property
    def ambiguous(self) -> bool:
        """一致が2つ以上(1つ目に寄せたうえで人に回す)。"""
        return len(self.matches) > 1

    @property
    def ancestor_only(self) -> bool:
        """寄せなかった一致が、すべて祖先(抽象的な Action)の fact だったか。"""
        return bool(self.out_of_scope) and all(
            o.get("ancestor") for o in self.out_of_scope
        )

    def to_json(self) -> dict:
        return {
            "value": self.value,
            "matches": list(self.matches),
            "chosen": self.chosen,
            "ambiguous": self.ambiguous,
            "reason": self.reason,
            "out_of_scope": [dict(o) for o in self.out_of_scope],
            "scope": None if self.scope is None else list(self.scope),
        }


@dataclass
class FactLedger:
    """層3(fact 台帳)。宣言順(登録順)を保つ。

    `wiring` があるとき、手順3a は**その行為の決定表が使っている fact** だけを
    寄せる相手にする(P37 改訂【v0.13】)。`wiring` が無いときは層3の passthrough の
    fact すべてが相手である(v0.12 の P37。単体テストの素の台帳)。
    """

    entries: list[FactEntry] = field(default_factory=list)
    wiring: Optional[FactWiring] = None

    # ---- 入出力 ----

    @classmethod
    def from_json(cls, payload: list[dict]) -> "FactLedger":
        return cls(entries=[FactEntry.from_json(e) for e in payload])

    @classmethod
    def from_registry(cls, registry) -> "FactLedger":
        """登録簿から層3と配線をまとめて読む(P37 改訂の寄せ先を使う形)。"""
        return cls(
            entries=[FactEntry.from_json(e) for e in registry.fact_registry],
            wiring=FactWiring.from_registry(registry),
        )

    def to_json(self) -> list[dict]:
        return [e.to_json() for e in self.entries]

    def copy(self) -> "FactLedger":
        out = FactLedger.from_json(self.to_json())
        out.wiring = self.wiring
        return out

    # ---- 検索 ----

    def names(self) -> list[str]:
        return [e.variable for e in self.entries]

    def find(self, variable: str) -> Optional[FactEntry]:
        for entry in self.entries:
            if entry.variable == variable:
                return entry
        return None

    def passthrough_entries(self) -> list[FactEntry]:
        return [e for e in self.entries if e.is_passthrough]

    def comparison_entries(self) -> list[FactEntry]:
        return [e for e in self.entries if not e.is_passthrough]

    # ---- 手順3a: 値の完全一致(P37) ----

    def action_scope(self, action: Optional[str]) -> Optional[list[str]]:
        """手順3a で寄せてよい fact の範囲(P37 改訂)。

        配線が無い、または行為の名前が渡されないときは `None`(範囲を絞らない)。
        """
        if self.wiring is None or not action:
            return None
        return self.wiring.facts_of_action(action)

    def match_value(self, value: str, *, action: Optional[str] = None) -> ValueMatch:
        """正規化した値が、層3の **passthrough** の fact の値と完全一致するか(P37)。

        P37 改訂【v0.13】: 寄せる相手は、**その行為(`action`)の既存の決定表が入力に
        使っている** passthrough の fact に限る。値は一致したが別の行為の fact だった
        ものは `out_of_scope` に記録し、寄せずに手順3b の提案に回す。

        一致が1つならその fact を使う(referenced_facts)。2つ以上なら宣言順の1つ目に
        寄せたうえで人に回す(`fact_possible_duplicate`)。一致が無ければ手順3b へ。
        """
        if not value:
            return ValueMatch(value=value, matches=[], reason="値が空(抜き出しに失敗)")
        hits = [
            e.variable for e in self.passthrough_entries() if value in e.clause_values()
        ]
        scope = self.action_scope(action)
        if scope is None:
            matches, out_of_scope = hits, []
        else:
            matches = [h for h in hits if h in scope]
            ancestors = (
                self.wiring.ancestor_facts(action or "")
                if self.wiring is not None
                else []
            )
            out_of_scope = [
                {
                    "fact": h,
                    "actions": (
                        self.wiring.actions_of_fact(h) if self.wiring is not None else []
                    ),
                    "ancestor": h in ancestors,
                }
                for h in hits
                if h not in scope
            ]
        if len(matches) == 1:
            reason = f"値 {value!r} が {matches[0]!r} の値と完全一致"
        elif len(matches) > 1:
            reason = (
                f"値 {value!r} が2つ以上の fact の値と一致({'、'.join(matches)})ので"
                "1つ目に寄せて人に回す"
            )
        else:
            reason = f"値 {value!r} と完全一致する値が層3の passthrough の fact に無い"
        if out_of_scope:
            shown = "、".join(
                f"{o['fact']}（行為: {'・'.join(o['actions']) or '不明'}）"
                for o in out_of_scope
            )
            reason += (
                f"／値は一致したが別の行為の fact なので寄せない({shown})。"
                "手順3b の提案に回す(P37 改訂)"
            )
        return ValueMatch(
            value=value,
            matches=matches,
            reason=reason,
            out_of_scope=out_of_scope,
            scope=scope,
        )

    def comparison_value_matches(self, value: str) -> list[str]:
        """その値を持つ**比較型**の fact(P37 の一致の相手ではない。記録と疑い用)。"""
        if not value:
            return []
        return [
            e.variable
            for e in self.comparison_entries()
            if value in (e.possible_values or list(derived_possible_values(e.primitive) or ()))
        ]

    # ---- 更新(教師あり。P42) ----

    def add(self, entry: FactEntry) -> FactEntry:
        if self.find(entry.variable) is not None:
            raise ValueError(f"fact {entry.variable!r} はすでに層3にあります")
        self.entries.append(entry)
        return entry

    def add_fact_def(self, fact: FactDef, *, clause_ref: str = "") -> FactEntry:
        return self.add(FactEntry.from_fact_def(fact, clause_ref=clause_ref))

    def add_values(self, variable: str, values: list[str]) -> list[str]:
        """既存の fact に値を足す(D14 の value_additions)。足した値を返す。"""
        entry = self.find(variable)
        if entry is None:
            raise KeyError(variable)
        added = []
        for value in values:
            if value in entry.possible_values:
                continue
            # 予約語「その他」は末尾に置く(D45)ので、その手前に入れる
            if entry.possible_values and entry.possible_values[-1] == OTHER_VALUE:
                entry.possible_values.insert(len(entry.possible_values) - 1, value)
            else:
                entry.possible_values.append(value)
            added.append(value)
        return added

    # ---- P41: 近さの判定 ----

    def duplicate_check(
        self,
        variable: str,
        values: list[str],
        *,
        out_of_scope_pairs: Optional[set[tuple[str, str]]] = None,
    ) -> FactDuplicateCheck:
        """新規候補の fact が既存の fact に近いか(P41)。

        `out_of_scope_pairs` は、手順3a で**値は一致したが別の行為の fact だったので
        寄せなかった** (fact, 値) の組(P37 改訂)。この組で近いと判定された値には
        印を付け、誤報ではなく「寄せ先の確認」として数えられるようにする(Q1)。
        """
        pairs = out_of_scope_pairs or set()
        check = FactDuplicateCheck(
            variable=variable, out_of_scope_facts=sorted({f for f, _v in pairs})
        )
        reasons: list[str] = []
        if self.find(variable) is not None:
            check.collides = True
            check.closest = variable
            check.name_ratio = 1.0
            reasons.append(f"名前 {variable!r} が既存の fact と同じ")
        best: tuple[float, str] = (0.0, "")
        for entry in self.entries:
            ratio = fact_name_ratio(variable, entry.variable)
            if ratio > best[0]:
                best = (ratio, entry.variable)
        if not check.collides and best[1]:
            check.closest = best[1]
            check.name_ratio = best[0]
            if fact_names_are_close(variable, best[1]):
                reasons.append(
                    f"名前の語の重なり {best[0]:.2f} >= "
                    f"{FACT_NAME_OVERLAP_THRESHOLD:.2f}(既存の {best[1]!r})"
                )
        for value in values:
            for entry in self.entries:
                pool = (
                    entry.clause_values()
                    if entry.is_passthrough
                    else list(entry.possible_values)
                )
                if value in pool:
                    check.shared_values.append(
                        {
                            "value": value,
                            "fact": entry.variable,
                            "primitive": entry.primitive,
                            # Q1: 手順3a が「別の行為の fact」として寄せなかった一致
                            "out_of_scope": (entry.variable, value) in pairs,
                        }
                    )
        if check.shared_values:
            shown = "、".join(
                f"{s['value']}={s['fact']}" for s in check.shared_values[:3]
            )
            reasons.append(f"候補の値が既存の fact の値と同じ({shown})")
        check.reason = "／".join(reasons)
        return check

    # ---- LLM へ渡す形 ----

    def prompt_block(self) -> str:
        """手順3b・手順4 に渡す層3の一覧(名前・型・値だけ。W1 の教訓)。

        定義の文は渡さない。第1要素では、定義を読ませると LLM が「一番近い既存」を
        必ず選び、寄せてはいけない場面でも寄せた(W1・10.1.1節)。ここでは寄せるかどうかは
        プログラムが値の一致で決める(P37)ので、LLM には名前と値だけを見せる。
        """
        if not self.entries:
            return "（層3に fact はありません）"
        lines = []
        for i, entry in enumerate(self.entries, 1):
            kind = "区分の値" if entry.is_passthrough else f"比較({entry.primitive})"
            values = "、".join(entry.possible_values) or "（まだ無い）"
            lines.append(f"{i}. {entry.variable}（{kind}）\n   取りうる値: {values}")
        return "\n".join(lines)
