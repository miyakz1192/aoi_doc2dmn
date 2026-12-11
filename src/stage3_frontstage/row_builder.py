"""行の構成(前段設計書11章 v0.23)。③a 前段の第3要素。

条文・確定した Action・確定した facts(列と値)から、決定表の**行**(条件の
組み合わせ → 結論)を作り、IR の `new_decision_tables` の表1枚(最終判定)を埋める
(P45・P46)。

## 手順(11.3節)と、この実装での対応

| 手順 | 誰が | 中身 | 実装 |
| --- | --- | --- | --- |
| 1 | プログラム | facts の列と値を並べ、例外の語の有無を見る | `collect_columns` / `find_exception_words` |
| 2 | LLM | 3つの問い(値の向き・行の分け方・結論の段)に決まった形で答える | `_ask_answers` |
| 3 | プログラム | 答えを確かめる(全列に向きがある、行の列と値が facts にある、禁止の側の値を落としていない、結論が2値) | `validate_answer` |
| 4 | プログラム | 行を組み(P48)、順序を決め(P49)、既定の行を最後に置く | `build_rows` |
| 5 | プログラム | IR の整合条件(C5 など)を確かめる | `check_cells` |

LLM の呼び出しは1件あたり1回(11.3節)。

## v0.19 の改訂(第70回・Kazuhiro さんの判断)

- **P47 改訂**: 各行は `{"列名": ["値", ...]}` の形で、その行で使う**列と値**を答える。
  値は facts の `possible_values` から選ぶ。同じ列の値を行ごとに分けてよい
- **P48 改訂**: 比較型の fact(D45 で「その他」を持たない)が必要な側のときは、
  `possible_values` から必要な値を除いた残り(**補集合**)をセルに書く。比較型でない
  列が必要な側のときは、従来どおり「その他」
- **P48 再改訂【v0.20】(第72回・Kazuhiro さんの判断)**: 比較型でない列も、必要な側の
  セルは、その列の値(条文が挙げた値と「その他」)から必要な値を除いた残り(補集合)に
  する。列の値が必要な値だけなら、これまでどおり「その他」になる。きっかけは開発用
  6番(社有機器を必要な側と読むと、v0.19 では私有機器が穴になった。11.7節)
- **P47 再改訂【v0.21】(第74回・Kazuhiro さんの判断)**: **禁止の側の列で、その列を
  使う行の値を合わせても条文が挙げた値に足りない答え(値の落とし)は、読めない答え
  (`answer_invalid`)とする**。答えの形を広げたのは行ごとに値を分けるため(第21条第3項)で、
  値を全体から落とすことを許すためではない。列をどの行にも入れない答え
  (`column_dropped`)は禁止が広がる向きなので、これまでどおり外れとして扱う。
  きっかけは開発用3番・11番(条文が挙げた値を落として穴になった。11.8節)
- **P53 改訂**: **規則だけの版を既定**にする(11.4節)。LLM の答えが規則だけの版と
  違えば `row_rule_deviation`(疑い)を立てて人に回す。`row_direction_mixed` は廃止。
  典型の条文では規則だけの版のほうが正しかった(第68回)ので、LLM の答えは
  「この条文は典型でない」という**提案**として扱う(第1要素の P33 と同じ考え方)

## この実装で判断したこと(設計書に書かれていない点)

- **読めない答え・`possible_values` に無い値を含む答えは捨て、規則だけの版の表を
  出力する**(P53 改訂)。`answer_invalid` を Trace に残し、`row_rule_deviation` を
  立てる。第69回 K113(禁止の側に倒す)を置き換えた
- **制限的な行の条件がすべて「-」になったときは、その行を落とす**(K112)。すべて「-」の
  制限的な行は、どの組み合わせでも禁止になる行で、既定の行(D47)の意味を壊す。
  落としたことは Trace に残し、列が使われないので `row_fact_unused` が立つ
- **決定表・判定の ID と名前、reason_code はプログラムで作る**(評価には使わない)。
  正解 IR の付け方(`dt_*`・`decision_*`・`id_r_*`・`not_prohibited_combination`)に
  合わせ、英語の名前を作れない部分は件の鍵(gold_id)から機械的に組む
- **プロンプトの例に開発用の条文・値を使わない**(第52回 K81・第64回まで同じ)。
  11.2節 P47(b) の例(第21条第3項)は正解 IR 5件の1件なので、プロンプトでは中立な
  作り話の例に差し替える
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional, Protocol

from src.stage3_generate.ir_schema import ReviewGates

# P7 と同じ。再現性のため温度は 0.0、k=1。
TEMPERATURE = 0.0

#: 予約語「その他」(D45)。passthrough の fact だけが持つ。
OTHER_VALUE = "その他"
#: 行で使わない列のセル(ワイルドカード)。
WILDCARD = "-"

DECISION_FORBIDDEN = "禁止"
DECISION_ESCALATE = "エスカレーション"
DECISION_ALLOW = "許可"

#: 結論の段(P47(c))。制限的な行に付く2値。
LEVELS: tuple[str, ...] = (DECISION_FORBIDDEN, DECISION_ESCALATE)
#: 制限的な結論(P52 の「穴」はこれが許可になること)。
RESTRICTIVE: tuple[str, ...] = (DECISION_FORBIDDEN, DECISION_ESCALATE)

#: P53: 例外の語。これがあれば row_exception_detected(疑い)を立てる。
EXCEPTION_WORDS: tuple[str, ...] = ("除き", "ただし", "この限りでない")

#: 11.8節【v0.21】: 必要な側を示す言い方の手がかり。**この並びは保留評価の前に固定した。
#: 結果を見て足したり減らしたりしない**(第74回 HANDOFF の文のとおり)。
CUE_WORDS: tuple[str, ...] = ("のみ", "だけ", "場合は", "場合には", "できない", "以外")
#: 11.8節【v0.21】: 否定・禁止の語。1つも無ければ「典型でない」と判定する
NEGATION_WORDS: tuple[str, ...] = ("ない", "禁止", "ならない", "不可")

DIRECTION_FORBIDDEN = "forbidden"
DIRECTION_REQUIRED = "required"
DIRECTIONS: tuple[str, ...] = (DIRECTION_FORBIDDEN, DIRECTION_REQUIRED)

#: 既定の行の reason_code(正解 IR と同じ語)。
DEFAULT_REASON = "not_prohibited_combination"


class JsonLlm(Protocol):
    """JSON を返す LLM(単体テストでは固定の応答を返す実装に差し替える)。"""

    def complete_json(self, prompt: str, *, temperature: float) -> dict: ...


# --------------------------------------------------------------------------
# 手順1: facts の列と値を並べる
# --------------------------------------------------------------------------


@dataclass
class FactColumn:
    """決定表の列1つ分(第2要素が確定させた fact。P46)。"""

    variable: str
    values: list[str] = field(default_factory=list)
    primitive: str = "passthrough"
    quotes: list[str] = field(default_factory=list)
    kind: str = ""
    #: 比較型の取れる値すべて(D59。登録簿の possible_values)
    all_values: list[str] = field(default_factory=list)

    @property
    def is_comparison(self) -> bool:
        return self.primitive != "passthrough"

    @property
    def has_other(self) -> bool:
        """予約語「その他」を持つか(D45。比較型は持たない)。"""
        return not self.is_comparison

    def allowed_values(self) -> list[str]:
        """行の答えに書いてよい値(P47 改訂【v0.19】)。

        条文が挙げた値と、比較型の取れる値すべて(D59)。passthrough は予約語
        「その他」も書いてよい(D45「決定表のセルには書いてよい」)。
        """
        out = [v for v in self.values]
        for value in self.all_values:
            if value not in out:
                out.append(value)
        if self.has_other and OTHER_VALUE not in out:
            out.append(OTHER_VALUE)
        return out

    def domain(self) -> list[str]:
        """評価で流す値(P51)。

        passthrough は条文が挙げた値＋「その他」。比較型は取れる値すべて。
        """
        if self.is_comparison:
            return list(self.all_values or self.values)
        out = [v for v in self.values]
        if OTHER_VALUE not in out:
            out.append(OTHER_VALUE)
        return out

    def to_json(self) -> dict:
        return {
            "variable": self.variable,
            "values": list(self.values),
            "primitive": self.primitive,
            "quotes": list(self.quotes),
            "kind": self.kind,
            "all_values": list(self.all_values),
            "domain": self.domain(),
        }


def word_cue_atypical(clause_text: str) -> dict:
    """語の手がかりで「典型でない」を見分ける(11.8節【v0.21】。**参考指標**)。

    条文本文(`clause_text`。**context は見ない**)に手がかりの語(`CUE_WORDS`)の
    どれかがある、**または**、否定・禁止の語(`NEGATION_WORDS`)が1つも無いとき、
    「典型でない」と判定する。

    **ゲートにはしない**(人に回る件数には入れない)。LLM を使わない見分けが LLM の
    見分けに負けないかを並べて測るための記録である(第74回 パートB)。語の並びは
    開発用の件を見て作ったので、**開発用での成績は参考**にとどめる。
    """
    text = clause_text or ""
    cues = [w for w in CUE_WORDS if w in text]
    negations = [w for w in NEGATION_WORDS if w in text]
    return {
        "atypical": bool(cues) or not negations,
        "cues": cues,
        "negations": negations,
    }


def find_exception_words(clause_text: str, context: Optional[list[dict]] = None) -> list[str]:
    """条文に例外の語があるか(手順1・P50・P53)。"""
    text = clause_text or ""
    for entry in context or []:
        text += "\n" + str(entry.get("text") or entry.get("value") or "")
    return [w for w in EXCEPTION_WORDS if w in text]


# --------------------------------------------------------------------------
# 手順2 の答え(P47)
# --------------------------------------------------------------------------


@dataclass
class RowAnswer:
    """LLM の3つの答え(P47 改訂【v0.19】)。正解データもこの形で持つ(P54)。

    `rows` は行ごとに `{列名: [値, ...]}`。その行で使う列と、その行で使う値を書く。
    """

    columns: dict[str, str] = field(default_factory=dict)
    rows: list[dict[str, list[str]]] = field(default_factory=list)
    level: str = DECISION_FORBIDDEN
    rationale: str = ""
    #: 第68回までの形(行が列名の並び)を読んだか(生データの数え直し用)
    from_v018_format: bool = False

    def to_json(self) -> dict:
        return {
            "columns": dict(self.columns),
            "rows": [{k: list(v) for k, v in r.items()} for r in self.rows],
            "level": self.level,
            "rationale": self.rationale,
            "from_v018_format": self.from_v018_format,
        }

    @classmethod
    def from_json(
        cls, payload: dict, columns: Optional[list["FactColumn"]] = None
    ) -> "RowAnswer":
        """答えを読む。

        第68回までの形(`rows` が列名の並び)も読む。その形では「禁止の側の列は
        その列の値の並び(OR)をセルに書く」(v0.18 の P48)なので、**列が挙げた値
        すべて**を書いたものとして読み替える。`columns` を渡さないと値が分からない
        ので、その場合は空の並びにする。
        """
        by_name = {c.variable: c for c in (columns or [])}
        rows: list[dict[str, list[str]]] = []
        old_format = False
        for row in payload.get("rows") or []:
            if isinstance(row, dict):
                parsed: dict[str, list[str]] = {}
                for key, values in row.items():
                    if isinstance(values, str):
                        values = [values]
                    elif not isinstance(values, (list, tuple)):
                        values = []
                    parsed[str(key)] = [str(v) for v in values]
                rows.append(parsed)
                continue
            # 第68回までの形: 列名の並び
            old_format = True
            names = [row] if isinstance(row, str) else list(row or [])
            rows.append(
                {
                    str(n): list(by_name[str(n)].values) if str(n) in by_name else []
                    for n in names
                }
            )
        columns_answer = {
            str(key): str(value)
            for key, value in (payload.get("columns") or {}).items()
        }
        return cls(
            columns=columns_answer,
            rows=rows,
            level=str(payload.get("level") or ""),
            rationale=str(payload.get("rationale") or ""),
            from_v018_format=old_format,
        )


def read_direction(answer: str) -> Optional[str]:
    """向きの答えを2値のどちらかに読む(手順3)。読めなければ None。

    両方の語が入っている答え(「forbidden/required」など)も読めない扱いにする
    (P53 の row_direction_mixed)。
    """
    text = (answer or "").strip().lower()
    hits = [d for d in DIRECTIONS if d in text]
    if len(hits) == 1:
        return hits[0]
    # 日本語で答えた場合も読む
    ja = [
        d
        for d, words in (
            (DIRECTION_FORBIDDEN, ("禁止の側", "禁止側")),
            (DIRECTION_REQUIRED, ("必要な側", "必要側")),
        )
        if any(w in (answer or "") for w in words)
    ]
    if len(ja) == 1 and not hits:
        return ja[0]
    return None


#: 外れの種類の説明(Trace と報告で使う)。
DEVIATION_LABELS: dict[str, str] = {
    "required_column": "必要な側の列がある",
    "multi_row": "行を2つ以上に分けた",
    "value_subset": "ある行で列の値を一部に絞った",
    "column_dropped": "ある列をどの行にも入れなかった",
    "escalation": "結論をエスカレーションにした",
    "answer_invalid": "答えが読めない(規則だけの版に落とした)",
}

#: 規則だけの版からの外れの種類(P53 改訂【v0.19】)。
DEVIATION_KINDS: tuple[str, ...] = (
    "required_column",
    "multi_row",
    "value_subset",
    "column_dropped",
    "escalation",
    "answer_invalid",
)


@dataclass
class ValidatedAnswer:
    """手順3 の結果(P53 改訂【v0.19】)。"""

    directions: dict[str, str] = field(default_factory=dict)
    rows: list[dict[str, list[str]]] = field(default_factory=list)
    level: str = DECISION_FORBIDDEN
    #: 規則だけの版からの外れ(DEVIATION_KINDS の部分集合)
    deviations: list[str] = field(default_factory=list)
    #: 答えを捨てて規則だけの版に落としたか
    fell_back_to_rule_only: bool = False
    #: 捨てた理由(読めない向き・無い列・possible_values に無い値・読めない結論)
    invalid_reasons: list[str] = field(default_factory=list)
    unreadable_directions: list[str] = field(default_factory=list)
    missing_directions: list[str] = field(default_factory=list)
    unknown_row_columns: list[str] = field(default_factory=list)
    unknown_row_values: list[dict] = field(default_factory=list)
    #: 値の落とし(P47 再改訂【v0.21】)。禁止の側の列で、条文が挙げた値に足りない
    value_drops: list[dict] = field(default_factory=list)
    invalid_level: str = ""

    def to_json(self) -> dict:
        return {
            "directions": dict(self.directions),
            "rows": [{k: list(v) for k, v in r.items()} for r in self.rows],
            "level": self.level,
            "deviations": list(self.deviations),
            "fell_back_to_rule_only": self.fell_back_to_rule_only,
            "invalid_reasons": list(self.invalid_reasons),
            "unreadable_directions": list(self.unreadable_directions),
            "missing_directions": list(self.missing_directions),
            "unknown_row_columns": list(self.unknown_row_columns),
            "unknown_row_values": [dict(v) for v in self.unknown_row_values],
            "value_drops": [dict(v) for v in self.value_drops],
            "invalid_level": self.invalid_level,
        }


def read_answer(answer: RowAnswer, columns: list[FactColumn]) -> ValidatedAnswer:
    """答えを確かめる(手順3)。読めない点があれば `invalid_reasons` に残す。

    - 全列に向きがあるか(P47(a))
    - 行に割り当てた列と**値**が facts の `possible_values` にあるか(P47 改訂)
    - **禁止の側の列で、その列を使う行の値を合わせて、条文が挙げた値をすべて覆うか**
      (P47 再改訂【v0.21】。覆わない=値の落とし)
    - 結論が2値のどちらか(P47(c))
    """
    names = [c.variable for c in columns]
    by_name = {c.variable: c for c in columns}
    out = ValidatedAnswer()
    for name in names:
        if name not in answer.columns:
            out.missing_directions.append(name)
            continue
        read = read_direction(answer.columns[name])
        if read is None:
            out.unreadable_directions.append(name)
            continue
        out.directions[name] = read
    if out.missing_directions:
        out.invalid_reasons.append(
            f"向きの欄が無い列: {'・'.join(out.missing_directions)}"
        )
    if out.unreadable_directions:
        out.invalid_reasons.append(
            f"向きが読めない列: {'・'.join(out.unreadable_directions)}"
        )

    for row in answer.rows:
        kept: dict[str, list[str]] = {}
        for name, values in row.items():
            name = str(name).strip()
            if name not in names:
                out.unknown_row_columns.append(name)
                continue
            allowed = by_name[name].allowed_values()
            good = [v for v in values if v in allowed]
            bad = [v for v in values if v not in allowed]
            for value in bad:
                out.unknown_row_values.append({"variable": name, "value": value})
            if not values:
                out.unknown_row_values.append({"variable": name, "value": ""})
            elif good:
                kept[name] = good
        if kept:
            out.rows.append(kept)
    if out.unknown_row_columns:
        out.invalid_reasons.append(
            f"facts に無い列を行に入れた: {'・'.join(out.unknown_row_columns)}"
        )
    if out.unknown_row_values:
        shown = "・".join(
            f"{v['variable']}={v['value'] or '(値なし)'}"
            for v in out.unknown_row_values
        )
        out.invalid_reasons.append(f"possible_values に無い値: {shown}")
    if not out.rows:
        out.invalid_reasons.append("行が1つも読めなかった")

    # P47 再改訂【v0.21】: 禁止の側の列の値の落としを探す。
    # どの行にも入れなかった列(column_dropped)は、禁止が広がる向きなので当てない。
    # 必要な側の列にも当てない(セルは補集合になるので、値を絞るのが普通の形)。
    for name in names:
        if out.directions.get(name) != DIRECTION_FORBIDDEN:
            continue
        written: list[str] = []
        for row in out.rows:
            for value in row.get(name, []):
                if value not in written:
                    written.append(value)
        if not written:
            continue
        dropped = [v for v in by_name[name].values if v not in written]
        if dropped:
            out.value_drops.append(
                {"variable": name, "written": written, "dropped": dropped}
            )
    if out.value_drops:
        shown = "／".join(
            f"{d['variable']}＝{'・'.join(d['dropped'])}" for d in out.value_drops
        )
        out.invalid_reasons.append(f"値の落とし: {shown}")

    if answer.level in LEVELS:
        out.level = answer.level
    else:
        out.invalid_level = answer.level
        out.level = DECISION_FORBIDDEN
        out.invalid_reasons.append(f"結論の段が2値でない: {answer.level or '(空)'}")
    return out


def deviation_kinds(
    validated: ValidatedAnswer, columns: list[FactColumn]
) -> list[str]:
    """規則だけの版(全列が禁止の側・全値・1行・禁止)との違いを数える(P53 改訂)。"""
    out: list[str] = []
    by_name = {c.variable: c for c in columns}
    if any(d == DIRECTION_REQUIRED for d in validated.directions.values()):
        out.append("required_column")
    if len(validated.rows) >= 2:
        out.append("multi_row")
    subset = False
    for row in validated.rows:
        for name, values in row.items():
            full = by_name[name].values
            if set(values) != set(full):
                subset = True
    if subset:
        out.append("value_subset")
    used = {name for row in validated.rows for name in row}
    if any(c.variable not in used for c in columns):
        out.append("column_dropped")
    if validated.level == DECISION_ESCALATE:
        out.append("escalation")
    return out


def validate_answer(
    answer: RowAnswer, columns: list[FactColumn]
) -> tuple[ValidatedAnswer, RowAnswer]:
    """手順3(P53 改訂【v0.19】)。確かめて、外れの種類を数える。

    読めない点があれば**答えを捨てて規則だけの版に落とし**、`answer_invalid` を
    立てる。返り値は (確かめた結果, 実際に使った答え)。
    """
    validated = read_answer(answer, columns)
    used = answer
    if validated.invalid_reasons:
        first = validated
        used = rule_only_answer(columns)
        validated = read_answer(used, columns)
        # 捨てた答えの診断は残す(人が何が読めなかったかを見るため)
        validated.invalid_reasons = list(first.invalid_reasons)
        validated.unreadable_directions = list(first.unreadable_directions)
        validated.missing_directions = list(first.missing_directions)
        validated.unknown_row_columns = list(first.unknown_row_columns)
        validated.unknown_row_values = [dict(v) for v in first.unknown_row_values]
        # K128 の延長: 値の落としで捨てた答えでも、落ちた値の診断は残す
        validated.value_drops = [dict(v) for v in first.value_drops]
        validated.invalid_level = first.invalid_level
        validated.fell_back_to_rule_only = True
        validated.deviations = ["answer_invalid"]
        return validated, used
    validated.deviations = deviation_kinds(validated, columns)
    return validated, used


# --------------------------------------------------------------------------
# 手順4: 行を組む(P48・P49)
# --------------------------------------------------------------------------


def format_cell(values: list[str]) -> str:
    """セルの文字列(正解 IR と同じ形)。2値以上は `"A","B"` の形で OR にする。"""
    if len(values) == 1:
        return values[0]
    return ",".join(f'"{v}"' for v in values)


def parse_cell(cell: str) -> Optional[list[str]]:
    """セルの文字列を値の並びに戻す。ワイルドカードは None。

    `"A","B"` と `A` の両方、登録簿の `"A"` の形も読む。
    """
    text = (cell or "").strip()
    if text in (WILDCARD, "", "*"):
        return None
    if '"' in text:
        out: list[str] = []
        current = ""
        inside = False
        for ch in text:
            if ch == '"':
                if inside:
                    out.append(current)
                    current = ""
                inside = not inside
            elif inside:
                current += ch
        if out:
            return out
    return [p.strip() for p in text.split(",") if p.strip()]


def table_identity(key: str, action_name: str) -> dict:
    """決定表・判定の ID と名前(評価には使わない。プログラムで機械的に作る)。"""
    slug = "".join(ch if (ch.isascii() and (ch.isalnum() or ch == "_")) else "_" for ch in key)
    slug = slug.strip("_") or "clause"
    return {
        "decision_table_id": f"dt_{slug}",
        "decision_id": f"decision_{slug}",
        "decision_name": f"{action_name}可否判定" if action_name else "可否判定",
        "row_prefix": f"id_r_{slug}",
    }


@dataclass
class BuiltRow:
    """組んだ行1つ分。"""

    conditions: dict[str, str]
    decision: str
    reason_code: str
    kind: str  # "restrictive" / "default"
    used_columns: list[str] = field(default_factory=list)


def build_rows(
    validated: ValidatedAnswer, columns: list[FactColumn]
) -> tuple[list[BuiltRow], dict]:
    """手順4: 答えから行を組む(P48 再改訂【v0.20】)。順序は P49。既定の行は最後(D47)。

    - 禁止の側の列: その行に書かれた値の並び(OR)をセルに書く
    - 必要な側の列: **その列の値(`domain()`。passthrough は条文の値＋「その他」、
      比較型は取れる値すべて)から、行に書かれた必要な値を除いた残り(補集合)**。
      列の値が必要な値だけなら、残りは「その他」になる(v0.19 までの D45 と同じ)
    - その行に無い列: 「-」

    返り値の2つ目は Trace 用の記録。
    """
    names = [c.variable for c in columns]
    by_name = {c.variable: c for c in columns}
    notes: dict = {
        "complement_cells": [],
        "dropped_values": [],
        "all_wildcard_rows_dropped": 0,
    }
    built: list[BuiltRow] = []
    for index_row, spec in enumerate(validated.rows, start=1):
        conditions: dict[str, str] = {}
        used: list[str] = []
        for name in names:
            column = by_name[name]
            if name not in spec:
                conditions[name] = WILDCARD
                continue
            direction = validated.directions.get(name, DIRECTION_FORBIDDEN)
            values = [v for v in spec[name] if v]
            if not values:
                conditions[name] = WILDCARD
                continue
            # 第71回 Q2: 絞って落とした値をレビューで見せる
            dropped = [v for v in column.values if v not in values]
            if dropped:
                notes["dropped_values"].append(
                    {
                        "row": index_row,
                        "variable": name,
                        "written": list(values),
                        "dropped": dropped,
                    }
                )
            if direction == DIRECTION_FORBIDDEN:
                conditions[name] = format_cell(values)
                used.append(name)
            else:
                # P48 再改訂【v0.20】: 必要な側は、どの列でも
                # その列の値から必要な値を除いた残り(補集合)
                complement = [v for v in column.domain() if v not in values]
                if not complement:
                    conditions[name] = WILDCARD
                    continue
                conditions[name] = format_cell(complement)
                used.append(name)
                notes["complement_cells"].append(
                    {"variable": name, "required": list(values), "cell": complement}
                )
        if not used:
            # すべて「-」の制限的な行は、どの組み合わせでも禁止になる(K112)
            notes["all_wildcard_rows_dropped"] += 1
            continue
        built.append(
            BuiltRow(
                conditions=conditions,
                decision=validated.level,
                reason_code="",
                kind="restrictive",
                used_columns=used,
            )
        )

    # P49: 禁止 → エスカレーション → 既定の行
    order = {DECISION_FORBIDDEN: 0, DECISION_ESCALATE: 1}
    built.sort(key=lambda r: order.get(r.decision, 2))
    for index, row in enumerate(built, start=1):
        row.reason_code = (
            f"prohibited_combination_{index}"
            if row.decision == DECISION_FORBIDDEN
            else f"escalation_combination_{index}"
        )
    built.append(
        BuiltRow(
            conditions={name: WILDCARD for name in names},
            decision=DECISION_ALLOW,
            reason_code=DEFAULT_REASON,
            kind="default",
            used_columns=[],
        )
    )
    return built, notes


def check_cells(rows: list[BuiltRow], columns: list[FactColumn]) -> list[dict]:
    """手順5: セルの値が possible_values(「その他」を含む)にあるか(C5)。"""
    by_name = {c.variable: c for c in columns}
    out: list[dict] = []
    for index, row in enumerate(rows, start=1):
        for name, cell in row.conditions.items():
            values = parse_cell(cell)
            if values is None:
                continue
            allowed = set(by_name[name].values)
            if by_name[name].has_other:
                allowed.add(OTHER_VALUE)
            allowed |= set(by_name[name].all_values)
            for value in values:
                if value not in allowed:
                    out.append({"position": index, "variable": name, "value": value})
    return out


def to_decision_table(
    rows: list[BuiltRow], columns: list[FactColumn], identity: dict
) -> dict:
    """IR の `new_decision_tables` の表1枚の形にする。"""
    knowledge = (
        ["ks_action_request"] if any(not c.is_comparison for c in columns) else []
    )
    return {
        "decision_table_id": identity["decision_table_id"],
        "decision_id": identity["decision_id"],
        "decision_name": identity["decision_name"],
        "input_columns": [c.variable for c in columns],
        "knowledge_sources": knowledge,
        "rule_rows": [
            {
                "row_id": f"{identity['row_prefix']}_{index}",
                "decision_table_id": identity["decision_table_id"],
                "position": index,
                "conditions": dict(row.conditions),
                "outputs": {
                    "decision": row.decision,
                    "reason_code": row.reason_code,
                },
            }
            for index, row in enumerate(rows, start=1)
        ],
    }


# --------------------------------------------------------------------------
# ゲート(P53)
# --------------------------------------------------------------------------


def raise_gates(
    rows: list[BuiltRow],
    columns: list[FactColumn],
    validated: ValidatedAnswer,
    exception_words: list[str],
    word_cue: Optional[dict] = None,
) -> tuple[ReviewGates, list[str]]:
    """P53 の6つのゲートを立てる。立てた理由の記録も返す。

    `word_cue` は `word_cue_atypical()` の返り値(11.8節)。渡すと
    `row_word_cue_atypical` を **LLM の答えとは独立に**立てる(P53 再改訂【v0.23】。
    第80回の判断(C)=併用)。渡さなければ立てない(過去の記録を読み直すときのため)。
    """
    gates = ReviewGates()
    why: list[str] = []
    used = {name for row in rows if row.kind == "restrictive" for name in row.used_columns}
    unused = [c.variable for c in columns if c.variable not in used]
    if unused:
        gates.row_fact_unused = True
        why.append(f"制限的な行に使われていない列: {'・'.join(unused)}")
    if validated.deviations:
        gates.row_rule_deviation = True
        why.append(
            "規則だけの版と違う: "
            + "・".join(DEVIATION_LABELS.get(k, k) for k in validated.deviations)
        )
        if validated.fell_back_to_rule_only:
            why.append("答えを捨てて規則だけの版に落とした: " + "／".join(validated.invalid_reasons))
    if exception_words:
        gates.row_exception_detected = True
        why.append(f"例外の語: {'・'.join(exception_words)}")
    restrictive = [r for r in rows if r.kind == "restrictive"]
    if len(restrictive) >= 2:
        gates.row_multi_norm = True
        why.append(f"制限的な行が{len(restrictive)}行")
    if validated.level == DECISION_ESCALATE:
        gates.row_escalation = True
        why.append("結論の段をエスカレーションにした")
    # P53 再改訂【v0.23】: 語の手がかり(11.8節)。LLM の答えとは独立に立てる
    if word_cue and word_cue.get("atypical"):
        gates.row_word_cue_atypical = True
        cues = word_cue.get("cues") or []
        if cues:
            why.append(f"語の手がかり: {'・'.join(cues)}")
        else:
            why.append("語の手がかり: 否定・禁止の語が1つも無い")
    return gates, why


# --------------------------------------------------------------------------
# 記録と結果
# --------------------------------------------------------------------------


@dataclass
class RowBuildTrace:
    """レビューと評価のための記録(IR には入れない)。"""

    temperature: float = TEMPERATURE
    columns: list[FactColumn] = field(default_factory=list)
    exception_words: list[str] = field(default_factory=list)
    word_cue: dict = field(default_factory=dict)
    answer: RowAnswer = field(default_factory=RowAnswer)
    raw_answer: dict = field(default_factory=dict)
    validated: ValidatedAnswer = field(default_factory=ValidatedAnswer)
    build_notes: dict = field(default_factory=dict)
    cell_violations: list[dict] = field(default_factory=list)
    gate_reasons: list[str] = field(default_factory=list)
    rule_only: bool = False
    elapsed_seconds: float = 0.0
    llm_calls: int = 0

    def to_json(self) -> dict:
        return {
            "temperature": self.temperature,
            "columns": [c.to_json() for c in self.columns],
            "exception_words": list(self.exception_words),
            "word_cue": dict(self.word_cue),
            "answer": self.answer.to_json(),
            "raw_answer": dict(self.raw_answer),
            "validated": self.validated.to_json(),
            "build_notes": dict(self.build_notes),
            "cell_violations": [dict(v) for v in self.cell_violations],
            "gate_reasons": list(self.gate_reasons),
            "rule_only": self.rule_only,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "llm_calls": self.llm_calls,
        }


@dataclass
class RowBuildResult:
    """第3要素の出力。IR の `new_decision_tables` の表1枚と、記録・ゲート。"""

    table: dict
    trace: RowBuildTrace
    gates: ReviewGates

    def to_json(self) -> dict:
        return {
            "table": dict(self.table),
            "trace": self.trace.to_json(),
            "gates": self.gates.gate_names(),
            "gate_reasons": self.gates.reasons(),
        }


# --------------------------------------------------------------------------
# プロンプト(手順2)
# --------------------------------------------------------------------------

#: オラクル(偽の LLM)と単体テストが手順を見分けるための印。**プロンプトを直すときは、
#: この印を本文に必ず残すこと**(第55回に一度壊した)。読み込み時に下の assert で確かめる。
ROW_PROMPT_MARKER = "3つの問い**にだけ"

ROW_PROMPT = """あなたは業務規程の条文から、決定表の**行**(どの条件の組み合わせのときに
どの結論になるか)を設計するアシスタントです。表の形はこちらのプログラムが組みます。
あなたは次の**3つの問い**にだけ答えてください。

条文(参照: {clause_ref}):
\"\"\"{clause_text}\"\"\"
{context_block}
この条文が規制している行為: 「{action_name}」（条文中の語句: 「{action_surface}」）

決定表の列(すでに確定しています。**増やしたり減らしたり、値を書き換えたりしない**):
{column_block}

## 問い1: 値の向き(columns)

列ごとに、次の文を作って、はい／いいえで考えてから答えてください。

  「その列の値が、上に挙げた値**そのもの**だったとき、条文はこの行為を禁止するか」

- **はい** → `forbidden`(禁止の側)
- **いいえ**（その値で**ない**ときに禁止する） → `required`(必要な側)。条文がその値に
  するよう求めている場合です（例:「暗号化する」「施錠する」）

気をつけること。

1. 答えるのは、**上に挙げた値そのもの**についてです。条文の言い方（「〜できない」
   「〜ない場合」）につられて、値の**反対の状態**について答えないでください。
   たとえば列の値が「本人確認済み」で、条文が「本人確認ができない場合は交付して
   はならない」と書いているときは、値が「本人確認済み」のときは禁止しないので
   `required` です
2. 条文が禁止している行為の**対象**（何を・何に）や、**どんな立場・どんな場所・
   どんな権限で**を表す列は、ほとんど `forbidden` です。その値のときに禁止される
   から、条文がその語を挙げているためです

## 問い2: 行の分け方(rows)

この条文は、**1つの条件の組み合わせ**を規制していますか。それとも**別々の組み合わせ**を
いくつか規制していますか。行は1つずつ、**その行で使う列と、その行で使う値**を
`{{"列の名前": ["値", ...]}}` の形で書いてください。

- 1つなら、`rows` は行を1つだけにして、使う列と、その列の値をすべて入れます
- いくつかなら、組み合わせごとに行を作り、その組み合わせで使う列と値だけを入れます。
  **同じ列の値を行ごとに分けてもかまいません**
- `required` の列が2つ以上あるときは、**1列ずつ別の行**にしてください。どれか1つが
  欠けただけで規範に当たるためです
- **値は、上に挙げた値の中から選んでください。**書き換えたり、新しい値を作ったり
  しないでください

たとえば「犬を連れて入ってはならない。自転車は所有者が押して入ってはならない」
のように、**別々の組み合わせをそれぞれ禁止している**条文で、列が
`持ち込み物`（値「犬」「自転車」）と `持ち込む人`（値「所有者」）のときは、
次のように**2行**になります。

{{"columns": {{"持ち込み物": "forbidden", "持ち込む人": "forbidden"}},
 "rows": [{{"持ち込み物": ["犬"]}},
          {{"持ち込み物": ["自転車"], "持ち込む人": ["所有者"]}}],
 "level": "禁止", "rationale": "..."}}

列の名前は、上に挙げた名前をそのまま使ってください。

## 問い3: 結論の段(level)

その組み合わせに当たったときの結論は `禁止`(してはならない)ですか、
`エスカレーション`(人の確認に回す)ですか。条文が禁止しているなら `禁止` です。

出力は必ず次のJSON形式のみで返してください(前後に他のテキストを含めないこと):
{{"columns": {{"列の名前": "forbidden または required"}},
 "rows": [{{"その行で使う列の名前": ["その行で使う値", "..."]}}],
 "level": "禁止 または エスカレーション",
 "rationale": "なぜそう答えたかを日本語で1〜3文"}}
"""

assert ROW_PROMPT_MARKER in ROW_PROMPT


def _context_block(context: Optional[list[dict]]) -> str:
    """出典付きの context をプロンプトに入れる(IR v2 1.4節)。"""
    if not context:
        return ""
    lines = []
    for entry in context:
        text = entry.get("text") or entry.get("value") or entry.get("item", "")
        where = entry.get("where") or entry.get("source", "不明")
        lines.append(f"- {text}（出典: {where}）")
    return "\n出典付きの補足情報:\n" + "\n".join(lines) + "\n"


def _column_block(columns: list[FactColumn]) -> str:
    lines = []
    for column in columns:
        values = "・".join(f"「{v}」" for v in column.values) or "（値なし）"
        kind = f"／種類: {column.kind}" if column.kind else ""
        lines.append(f"- {column.variable}: 値 {values}{kind}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# 本体
# --------------------------------------------------------------------------


def rule_only_answer(columns: list[FactColumn]) -> RowAnswer:
    """規則だけの版(11.4節)。**全列が禁止の側・全値・1行・禁止**。LLM を使わない。

    v0.19 からは、この答えが**既定**である(P53 改訂)。LLM の答えがこれと違えば
    `row_rule_deviation`(疑い)を立てて人に回す。
    """
    return RowAnswer(
        columns={c.variable: DIRECTION_FORBIDDEN for c in columns},
        rows=[{c.variable: list(c.values) for c in columns}],
        level=DECISION_FORBIDDEN,
        rationale="規則だけの版(11.4節)。全列を禁止の側として、全値を1行にする",
    )


class RowBuilder:
    """第3要素「行の構成」の本体(11.3節)。"""

    def __init__(self, llm: Optional[JsonLlm] = None, *, temperature: float = TEMPERATURE) -> None:
        self.llm = llm
        self.temperature = temperature

    def _ask_answers(
        self,
        *,
        clause_ref: str,
        clause_text: str,
        action_name: str,
        action_surface: str,
        columns: list[FactColumn],
        context: Optional[list[dict]],
    ) -> tuple[RowAnswer, dict]:
        prompt = ROW_PROMPT.format(
            clause_ref=clause_ref,
            clause_text=clause_text,
            context_block=_context_block(context),
            action_name=action_name,
            action_surface=action_surface,
            column_block=_column_block(columns),
        )
        raw = self.llm.complete_json(prompt, temperature=self.temperature) or {}
        return RowAnswer.from_json(raw, columns), raw

    def build(
        self,
        *,
        key: str,
        clause_ref: str,
        clause_text: str,
        action_name: str,
        action_surface: str,
        columns: list[FactColumn],
        context: Optional[list[dict]] = None,
        answer: Optional[RowAnswer] = None,
        rule_only: bool = False,
    ) -> RowBuildResult:
        """1条文分の表1枚を作る。

        `answer` を渡すとその答えで組む(正解の答えの確かめ・パートC)。
        `rule_only=True` なら規則だけの版(11.4節)で組む。どちらも LLM を呼ばない。
        """
        started = time.monotonic()
        calls = 0
        raw: dict = {}
        # 手順1
        exception_words = find_exception_words(clause_text, context)
        # 語の手がかり(11.8節)。条文本文だけを見る。LLM を呼ぶかどうかに関わらず計算する
        word_cue = word_cue_atypical(clause_text)
        if rule_only:
            given = rule_only_answer(columns)
        elif answer is not None:
            given = answer
        else:
            # 手順2
            given, raw = self._ask_answers(
                clause_ref=clause_ref,
                clause_text=clause_text,
                action_name=action_name,
                action_surface=action_surface,
                columns=columns,
                context=context,
            )
            calls = 1
        # 手順3(P53 改訂: 規則だけの版と比べ、読めない答えは捨てる)
        validated, given = validate_answer(given, columns)
        # 手順4
        rows, notes = build_rows(validated, columns)
        # 手順5
        violations = check_cells(rows, columns)
        gates, why = raise_gates(rows, columns, validated, exception_words, word_cue)
        identity = table_identity(key, action_name)
        table = to_decision_table(rows, columns, identity)
        trace = RowBuildTrace(
            temperature=self.temperature,
            columns=list(columns),
            exception_words=exception_words,
            word_cue=word_cue,
            answer=given,
            raw_answer=raw,
            validated=validated,
            build_notes=notes,
            cell_violations=violations,
            gate_reasons=why,
            rule_only=rule_only,
            elapsed_seconds=time.monotonic() - started,
            llm_calls=calls,
        )
        return RowBuildResult(table=table, trace=trace, gates=gates)
