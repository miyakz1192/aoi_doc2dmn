"""行の構成(前段設計書11章 v0.18)。③a 前段の第3要素。

条文・確定した Action・確定した facts(列と値)から、決定表の**行**(条件の
組み合わせ → 結論)を作り、IR の `new_decision_tables` の表1枚(最終判定)を埋める
(P45・P46)。

## 手順(11.3節)と、この実装での対応

| 手順 | 誰が | 中身 | 実装 |
| --- | --- | --- | --- |
| 1 | プログラム | facts の列と値を並べ、例外の語の有無を見る | `collect_columns` / `find_exception_words` |
| 2 | LLM | 3つの問い(値の向き・行の分け方・結論の段)に決まった形で答える | `_ask_answers` |
| 3 | プログラム | 答えを確かめる(全列に向きがある、行の列が facts にある、結論が2値) | `validate_answer` |
| 4 | プログラム | 行を組み(P48)、順序を決め(P49)、既定の行を最後に置く | `build_rows` |
| 5 | プログラム | IR の整合条件(C5 など)を確かめる | `check_cells` |

LLM の呼び出しは1件あたり1回(11.3節)。

## この実装で判断したこと(設計書に書かれていない点)

- **必要な側の列が比較型だったとき**(RU3): D45 で比較型の fact は「その他」を
  持たないので、P48 の「セルを「その他」にする」が書けない。**値を作らず**、その列を
  その行から外し、`required_cell_unavailable` を Trace に残して `row_fact_unused`
  (疑い)で人に回す。比較型の取れる値の補集合をセルに書くのは D45・P48 を変える
  ことなので、要判断として報告する(S4)
- **向きが読めない答え**は、その列を禁止の側として組み、`row_direction_mixed` を
  立てる。向きの欄が無い列も同じ扱いにする(P53 のゲートは5つで、増やさない)
- **制限的な行の条件がすべて「-」になったときは、その行を落とす**。すべて「-」の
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
    """LLM の3つの答え(P47)。正解データもこの形で持つ(P54)。"""

    columns: dict[str, str] = field(default_factory=dict)
    rows: list[list[str]] = field(default_factory=list)
    level: str = DECISION_FORBIDDEN
    rationale: str = ""

    def to_json(self) -> dict:
        return {
            "columns": dict(self.columns),
            "rows": [list(r) for r in self.rows],
            "level": self.level,
            "rationale": self.rationale,
        }

    @classmethod
    def from_json(cls, payload: dict) -> "RowAnswer":
        rows_raw = payload.get("rows") or []
        rows: list[list[str]] = []
        for row in rows_raw:
            if isinstance(row, str):
                rows.append([row])
            elif isinstance(row, (list, tuple)):
                rows.append([str(c) for c in row])
        columns = {}
        for key, value in (payload.get("columns") or {}).items():
            columns[str(key)] = str(value)
        return cls(
            columns=columns,
            rows=rows,
            level=str(payload.get("level") or ""),
            rationale=str(payload.get("rationale") or ""),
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


@dataclass
class ValidatedAnswer:
    """手順3 の結果。"""

    directions: dict[str, str] = field(default_factory=dict)
    rows: list[list[str]] = field(default_factory=list)
    level: str = DECISION_FORBIDDEN
    unreadable_directions: list[str] = field(default_factory=list)
    missing_directions: list[str] = field(default_factory=list)
    unknown_row_columns: list[str] = field(default_factory=list)
    empty_rows_dropped: int = 0
    invalid_level: str = ""
    rows_filled_from_all_columns: bool = False

    def to_json(self) -> dict:
        return {
            "directions": dict(self.directions),
            "rows": [list(r) for r in self.rows],
            "level": self.level,
            "unreadable_directions": list(self.unreadable_directions),
            "missing_directions": list(self.missing_directions),
            "unknown_row_columns": list(self.unknown_row_columns),
            "empty_rows_dropped": self.empty_rows_dropped,
            "invalid_level": self.invalid_level,
            "rows_filled_from_all_columns": self.rows_filled_from_all_columns,
        }


def validate_answer(answer: RowAnswer, columns: list[FactColumn]) -> ValidatedAnswer:
    """手順3: 答えを確かめる(11.3節)。

    - 全列に向きがあるか。読めない答え・欄の無い列は禁止の側に倒し、記録する
    - 行に割り当てた列が facts にあるか。無い列は落として記録する
    - 結論が2値のどちらか。違えば禁止に倒して記録する
    """
    names = [c.variable for c in columns]
    out = ValidatedAnswer()
    for name in names:
        if name not in answer.columns:
            out.missing_directions.append(name)
            out.directions[name] = DIRECTION_FORBIDDEN
            continue
        read = read_direction(answer.columns[name])
        if read is None:
            out.unreadable_directions.append(name)
            out.directions[name] = DIRECTION_FORBIDDEN
        else:
            out.directions[name] = read

    for row in answer.rows:
        kept: list[str] = []
        for cell in row:
            name = str(cell).strip()
            if name in names:
                if name not in kept:
                    kept.append(name)
            else:
                out.unknown_row_columns.append(name)
        if kept:
            out.rows.append(kept)
        else:
            out.empty_rows_dropped += 1
    if not out.rows:
        # 行が1つも残らなければ、全列を1行にする(P47(b) の「1つの組み合わせ」)
        out.rows = [list(names)]
        out.rows_filled_from_all_columns = True

    if answer.level in LEVELS:
        out.level = answer.level
    else:
        out.invalid_level = answer.level
        out.level = DECISION_FORBIDDEN
    return out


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
    """手順4: 答えから行を組む(P48)。順序は P49。既定の行を最後に置く(D47)。

    返り値の2つ目は Trace 用の記録。
    """
    names = [c.variable for c in columns]
    by_name = {c.variable: c for c in columns}
    notes: dict = {
        "required_cell_unavailable": [],
        "all_wildcard_rows_dropped": 0,
    }
    built: list[BuiltRow] = []
    for spec in validated.rows:
        conditions: dict[str, str] = {}
        used: list[str] = []
        for name in names:
            column = by_name[name]
            if name not in spec:
                conditions[name] = WILDCARD
                continue
            direction = validated.directions.get(name, DIRECTION_FORBIDDEN)
            if direction == DIRECTION_FORBIDDEN:
                values = [v for v in column.values if v]
                if not values:
                    conditions[name] = WILDCARD
                    continue
                conditions[name] = format_cell(values)
                used.append(name)
            else:
                # P48: 必要な側の値は、セルを「その他」にする(D45)
                if column.has_other:
                    conditions[name] = OTHER_VALUE
                    used.append(name)
                else:
                    # RU3: 比較型は「その他」を持たない(D45)。値を作らずに外す
                    conditions[name] = WILDCARD
                    notes["required_cell_unavailable"].append(name)
        if not used:
            # すべて「-」の制限的な行は、どの組み合わせでも禁止になる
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
) -> tuple[ReviewGates, list[str]]:
    """P53 の5つのゲートを立てる。立てた理由の記録も返す。"""
    gates = ReviewGates()
    why: list[str] = []
    used = {name for row in rows if row.kind == "restrictive" for name in row.used_columns}
    unused = [c.variable for c in columns if c.variable not in used]
    if unused:
        gates.row_fact_unused = True
        why.append(f"制限的な行に使われていない列: {'・'.join(unused)}")
    if validated.unreadable_directions or validated.missing_directions:
        gates.row_direction_mixed = True
        mixed = validated.unreadable_directions + validated.missing_directions
        why.append(f"値の向きが読めなかった列: {'・'.join(mixed)}")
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
いくつか規制していますか。

- 1つなら、`rows` は並びを1つだけにして、使う列の名前をすべて入れます
- いくつかなら、組み合わせごとに並びを作り、その組み合わせで使う列の名前だけを
  入れます。たとえば「犬を連れて入ってはならない。自転車を押して入ってはならない」
  のように、**別々の組み合わせをそれぞれ禁止している**条文は2つの並びになります
- `required` の列が2つ以上あるときは、**1列ずつ別の並び**にしてください。どれか1つが
  欠けただけで規範に当たるためです

列の名前は、上に挙げた名前をそのまま使ってください。

## 問い3: 結論の段(level)

その組み合わせに当たったときの結論は `禁止`(してはならない)ですか、
`エスカレーション`(人の確認に回す)ですか。条文が禁止しているなら `禁止` です。

出力は必ず次のJSON形式のみで返してください(前後に他のテキストを含めないこと):
{{"columns": {{"列の名前": "forbidden または required"}},
 "rows": [["その行で使う列の名前", "..."]],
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
    """規則だけの下限(11.4節)。全列が禁止の側・1行・禁止。LLM を使わない。"""
    return RowAnswer(
        columns={c.variable: DIRECTION_FORBIDDEN for c in columns},
        rows=[[c.variable for c in columns]],
        level=DECISION_FORBIDDEN,
        rationale="規則だけの版(11.4節)。全列を禁止の側として1行にする",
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
        return RowAnswer.from_json(raw), raw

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
        # 手順3
        validated = validate_answer(given, columns)
        # 手順4
        rows, notes = build_rows(validated, columns)
        # 手順5
        violations = check_cells(rows, columns)
        gates, why = raise_gates(rows, columns, validated, exception_words)
        identity = table_identity(key, action_name)
        table = to_decision_table(rows, columns, identity)
        trace = RowBuildTrace(
            temperature=self.temperature,
            columns=list(columns),
            exception_words=exception_words,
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
