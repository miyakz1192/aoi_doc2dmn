"""通則編 3-5 の文を、いまの前段にそのまま流す試し(第132回 パートA・B。付録1)。

## これは何か

`src/stage3_frontstage/` は**いっさい変えずに**、`Frontstage.run_clause` を外から
呼ぶ(第132回 HANDOFF の指摘2)。測るのは**第1要素(行為の取り出し)と第2要素
(条件の取り出し)**である。第3要素は、結論を「禁止」「エスカレーション」と既定の
「許可」でしか出せない(前段設計書 P47(c)・P48・P49)ので、手書きの2枚と同じ表は
形の上で作れない。その事実は記録するだけで、前段は直さない(戻る判断2)。

## 単位(付録1.1)

主は1文ずつの12件(U01〜U12)、比べはまとめた2件(W1・W2)である。文は
`testdata/sources/ppc_guidelines_tsusoku_3-5.md` の該当の文から、空白だけを除いて
作る(第128回と同じ)。**手書きの IR 2枚は、本物の LLM で流す口では読まない。**

## 2つの口

| 口 | LLM | 手書きの IR 2枚 |
| --- | --- | --- |
| `fake_llm()` | 手書きの IR から答えを作る偽の LLM | **読む**(パートA で筋を確かめるため) |
| `real_llm()` | `OllamaJsonLlm`(qwen2.5:14b-instruct) | **読まない**(テストで確かめる) |

## 採点(付録1.4。承認済み)

採点は機械で行う。見るのは第2要素が取り出した**値**だけで、引用(`quote`)は見ない。
1つの値で当てられる枠は1つ、1つの枠に当たる値も1つ(最大マッチング)。どの枠にも
割り当てられなかった値は「余分な取り出し」として数と中身を報告する。
**採点は保存した結果ファイルから数え直せる**(LLM を呼ばずに同じ数が出る)。

## 実行

    # 偽の LLM で筋を確かめる(Ollama 不要)
    .venv/bin/python3 -m src.trials.ppc_3_5_frontstage --fake

    # 本物の LLM で流す(流す前に mem_guard.check を呼ぶ)
    .venv/bin/python3 -m src.trials.ppc_3_5_frontstage --real

    # 保存した結果から採点を数え直す(LLM を呼ばない)
    .venv/bin/python3 -m src.trials.ppc_3_5_frontstage --score out/trials/ppc_3_5
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.common import mem_guard
from src.stage3_frontstage.fact_extractor import (
    CONDITION_PROMPT_MARKER,
    PROPOSAL_PROMPT_MARKER as FACT_PROPOSAL_MARKER,
    REUSE_PROMPT_MARKER,
    OllamaJsonLlm,
)
from src.stage3_frontstage.row_builder import ROW_PROMPT_MARKER
from src.stage3_frontstage.run_frontstage import (
    DEFAULT_AXIS1,
    DEFAULT_AXIS2,
    ClauseInput,
    Frontstage,
    FrontstageResult,
)
from src.stage3_generate.ir_schema import clause_ir_from_json
from src.stage3_generate.registry import Registry
from src.stage3_generate.wiring_generator import generate_wiring_bundle

ROOT = Path(__file__).resolve().parents[2]
SOURCE_MD = "testdata/sources/ppc_guidelines_tsusoku_3-5.md"
REGISTRY_PATH = "registry/registry.json"
DMN_DIR = "registry/dmn"
OUT_DIR = "out/trials/ppc_3_5"

#: 第1要素のプロンプトには印が無いので、出力の欄の名前で見分ける
SURFACE_PROMPT_MARKER = '{"candidates"'
SYNONYM_PROMPT_MARKER = '{"synonym_of"'
ACTION_PROPOSAL_MARKER = "新しい Action の名前・定義・段の案"

#: 付録1.6: 合わせて4時間を超えたら、その単位が終わったところで止める
TIME_BUDGET_SECONDS = 4 * 60 * 60


# --------------------------------------------------------------------------
# 単位(付録1.1)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Unit:
    """流す単位1つ。"""

    unit_id: str
    sentences: tuple[str, ...]
    #: 手書きの2枚のどちらに当たる文か(採点には使わない。報告の見出しにだけ使う)
    table: str

    @property
    def is_whole(self) -> bool:
        """まとめた2件(W1・W2)か。区分(付録1.5)には数えない。"""
        return len(self.sentences) > 1


REPORT_SENTENCES: tuple[str, ...] = ("S041", "S043", "S044", "S045", "S046", "S078")
DUTY_SENTENCES: tuple[str, ...] = ("S079", "S081", "S082", "S083", "S116", "S129")

UNITS: tuple[Unit, ...] = (
    tuple(
        Unit(f"U{index:02d}", (sentence,), "要否")
        for index, sentence in enumerate(REPORT_SENTENCES, start=1)
    )
    + tuple(
        Unit(f"U{index:02d}", (sentence,), "義務者")
        for index, sentence in enumerate(DUTY_SENTENCES, start=7)
    )
    + (
        Unit("W1", REPORT_SENTENCES, "要否"),
        Unit("W2", DUTY_SENTENCES, "義務者"),
    )
)

UNITS_BY_ID: dict[str, Unit] = {u.unit_id: u for u in UNITS}

#: 1文ずつの12件(区分を決めるのはこの12件だけ。付録1.5)
SINGLE_UNIT_IDS: tuple[str, ...] = tuple(u.unit_id for u in UNITS if not u.is_whole)


def load_sentences(root: str | Path = ROOT) -> dict[str, str]:
    """書き起こしから文を読む。空白だけを除く(第128回と同じ)。"""
    path = Path(root) / SOURCE_MD
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        found = re.match(r"^- \*\*(S\d{3})\*\*\s*(.*)$", line.strip())
        if found:
            out[found.group(1)] = re.sub(r"\s+", "", found.group(2))
    return out


def unit_text(unit: Unit, sentences: dict[str, str]) -> str:
    missing = [s for s in unit.sentences if s not in sentences]
    if missing:
        raise KeyError(f"{unit.unit_id}: 書き起こしに文がありません {missing}")
    return "".join(sentences[s] for s in unit.sentences)


def axis_payload(label: str) -> dict:
    """軸1・軸2 は**前段の既定の値**を使う(パートA の1)。

    ②(分類)はこの試しでは流さないので、確からしさは 1.0 にする。②のゲート
    (確からしさ・逐語・語彙)は、この回で測る第1要素・第2要素の誤りではないためである
    (`run_frontstage.axis_payload` がラベルだけの件に当てているのと同じ扱い)。
    """
    return {
        "label": label,
        "confidence": 1.0,
        "rationale": "第132回の試し（②は流さず、前段の既定のラベルを置いた）",
        "evidence_quote": "",
        "quote_verified": True,
    }


def clause_input(unit: Unit, sentences: dict[str, str]) -> ClauseInput:
    """単位1つを前段の入力にする。正解は入れない(P63)。"""
    return ClauseInput(
        clause_id=f"ppc_3_5_{unit.unit_id}",
        clause_ref=(
            "個人情報保護法ガイドライン（通則編）3-5"
            f"（{'・'.join(unit.sentences)}）"
        ),
        clause_text=unit_text(unit, sentences),
        # 手書きの IR と同じ(U12 はこの回では決めない。HANDOFF パートA の1)
        actor="あおい",
        axis1=axis_payload(DEFAULT_AXIS1),
        axis2=axis_payload(DEFAULT_AXIS2),
    )


# --------------------------------------------------------------------------
# 採点の表(付録1.4。承認済み。S1)
# --------------------------------------------------------------------------

#: 単位 -> 枠の並び。枠は「どれか1つを含めばよい」語句の組である
FRAMES: dict[str, tuple[tuple[str, ...], ...]] = {
    "U01": (("委託",), ("通知",)),
    "U02": (("要配慮個人情報",),),
    "U03": (("財産的被害",),),
    "U04": (("不正の目的",),),
    "U05": (("千人", "1,000人", "1000人"),),
    "U06": (("高度な暗号化", "秘匿化", "必要な措置"),),
    "U07": (),
    "U08": (("委託",),),
    "U09": (),
    "U10": (("委託先",), ("通知",)),
    "U11": (("委託先",), ("通知",)),
    "U12": (("委託先",), ("通知",)),
    # W1 は U01〜U06 の枠を合わせた7、W2 は語句の重なりを除いた3
    "W1": (
        ("委託",),
        ("通知",),
        ("要配慮個人情報",),
        ("財産的被害",),
        ("不正の目的",),
        ("千人", "1,000人", "1000人"),
        ("高度な暗号化", "秘匿化", "必要な措置"),
    ),
    "W2": (("委託",), ("委託先",), ("通知",)),
}

#: 1文ずつの12件の枠の合計(付録1.4)
TOTAL_FRAMES = sum(len(FRAMES[u]) for u in SINGLE_UNIT_IDS)


def frame_label(frame: tuple[str, ...]) -> str:
    return "［" + "・".join(frame) + "］"


def max_matching(
    values: list[str], frames: tuple[tuple[str, ...], ...]
) -> list[tuple[int, int]]:
    """値と枠の最大マッチング(1つの値で当てられる枠は1つ。付録1.4)。

    値の並び順に増加道を探す(Kuhn)。同じ数の当たり方が何通りあっても、値の順・枠の順で
    先のものを選ぶので、答えは1つに決まる。
    """
    edges: list[list[int]] = [
        [fi for fi, frame in enumerate(frames) if any(w in value for w in frame)]
        for value in values
    ]
    frame_to_value: dict[int, int] = {}

    def try_assign(vi: int, seen: set[int]) -> bool:
        for fi in edges[vi]:
            if fi in seen:
                continue
            seen.add(fi)
            if fi not in frame_to_value or try_assign(frame_to_value[fi], seen):
                frame_to_value[fi] = vi
                return True
        return False

    for vi in range(len(values)):
        try_assign(vi, set())
    return sorted((vi, fi) for fi, vi in frame_to_value.items())


def score_values(unit_id: str, values: list[str]) -> dict:
    """取り出した値を採点する(付録1.4)。LLM は呼ばない。"""
    frames = FRAMES[unit_id]
    pairs = max_matching(values, frames)
    matched_values = {vi for vi, _ in pairs}
    return {
        "単位": unit_id,
        "枠": len(frames),
        "当たり": len(pairs),
        "当たった値と枠": [
            {"値": values[vi], "枠": frame_label(frames[fi])} for vi, fi in pairs
        ],
        "余分な取り出し": [
            value for vi, value in enumerate(values) if vi not in matched_values
        ],
        "取り出した値": list(values),
    }


def condition_values(result_json: dict) -> list[str]:
    """保存した結果から、第2要素が取り出した条件の**値**だけを取り出す。

    引用(`quote`)は見ない(付録1.4)。
    """
    trace = (
        result_json.get("elements", {}).get("element2", {}).get("trace", {})
    )
    out: list[str] = []
    for condition in trace.get("conditions") or []:
        value = str(condition.get("value") or "")
        if value:
            out.append(value)
    return out


# --------------------------------------------------------------------------
# 偽の LLM(手書きの IR 2枚から答えを作る。**この口だけ**が2枚を読む)
# --------------------------------------------------------------------------

#: 偽の答えを作るためだけに読むファイル(パートA の2)
HANDWRITTEN_IR_FILES: tuple[str, ...] = (
    "testdata/procedure/ppc_3_5_report.json",
    "testdata/procedure/ppc_3_5_duty.json",
)

#: 偽の答えが行為の語句に使う候補(条文本文にある語を選ぶ)
FAKE_SURFACE_WORDS: tuple[str, ...] = ("報告", "通知", "委託", "免除", "漏えい")


def _clause_text_in_prompt(prompt: str) -> str:
    found = re.search(r'"""(.*?)"""', prompt, flags=re.S)
    return found.group(1) if found else ""


def _longest_prefix_in(value: str, text: str, least: int = 2) -> str:
    """値の先頭から、条文本文にそのまま現れる一番長い部分を返す(無ければ空)。"""
    for end in range(len(value), least - 1, -1):
        if value[:end] in text:
            return value[:end]
    return ""


class HandwrittenAnswerLlm:
    """手書きの IR 2枚から答えを作る偽の LLM(パートA。Ollama 不要)。

    **本物の LLM で流す口では作らない。**筋(4つの要素が最後まで通るか・型と配線の
    生成器を通るか)を確かめるためだけのものなので、答えの良し悪しは測らない。
    """

    def __init__(self, facts: list[dict]) -> None:
        #: [{"variable": ..., "possible_values": [...]}, ...]
        self.facts = facts
        self.prompts: list[str] = []
        self.variable_of: dict[str, str] = {}

    @classmethod
    def load(cls, root: str | Path = ROOT) -> "HandwrittenAnswerLlm":
        facts: list[dict] = []
        for name in HANDWRITTEN_IR_FILES:
            payload = json.loads((Path(root) / name).read_text(encoding="utf-8"))
            for fact in payload["ir"]["facts"]["new_facts"]:
                facts.append(
                    {
                        "variable": fact["variable"],
                        "possible_values": list(fact.get("possible_values") or []),
                    }
                )
        return cls(facts)

    # ---- 口 ----

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        self.prompts.append(prompt)
        if SURFACE_PROMPT_MARKER in prompt:
            return self._surface(prompt)
        if SYNONYM_PROMPT_MARKER in prompt:
            return {"synonym_of": "該当なし", "reason": "偽の答え(台帳に同義の行為は無い)"}
        if ACTION_PROPOSAL_MARKER in prompt:
            return self._action_proposal(prompt)
        if CONDITION_PROMPT_MARKER in prompt:
            return self._conditions(prompt)
        if REUSE_PROMPT_MARKER in prompt:
            return self._reuse(prompt)
        if FACT_PROPOSAL_MARKER in prompt:
            return self._fact_proposal(prompt)
        if ROW_PROMPT_MARKER in prompt:
            return self._rows(prompt)
        raise AssertionError("偽の LLM: 見分けられないプロンプトです")

    # ---- 第1要素 ----

    def _surface_word(self, prompt: str) -> str:
        text = _clause_text_in_prompt(prompt)
        for word in FAKE_SURFACE_WORDS:
            if word in text:
                return word
        return text[:2]

    def _surface(self, prompt: str) -> dict:
        word = self._surface_word(prompt)
        return {
            "candidates": [{"surface": word, "core_verb": word}],
            "rationale": "偽の答え(条文本文にある行為の語を1つ選んだ)",
        }

    def _action_proposal(self, prompt: str) -> dict:
        word = self._surface_word(prompt)
        return {
            "name": word,
            "definition": f"{word}すること",
            "kind": "concrete",
            "parent": None,
            "basis_quotes": [word],
        }

    # ---- 第2要素 ----

    def _conditions(self, prompt: str) -> dict:
        text = _clause_text_in_prompt(prompt)
        conditions: list[dict] = []
        for fact in self.facts:
            for value in fact["possible_values"]:
                part = _longest_prefix_in(value, text)
                if not part:
                    continue
                if any(c["value"] == part for c in conditions):
                    continue
                conditions.append({"quote": part, "value": part, "kind": "状態"})
                self.variable_of.setdefault(part, fact["variable"])
        return {
            "conditions": conditions,
            "rationale": "偽の答え(手書きの IR の値のうち、条文本文にある部分だけ)",
        }

    @staticmethod
    def _values_in_block(prompt: str) -> list[str]:
        block = prompt.split("条件の値")[-1]
        out: list[str] = []
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("- "):
                out.append(line[2:].strip())
            elif out and not line:
                break
        return out

    def _reuse(self, prompt: str) -> dict:
        return {
            "assignments": [
                {"value": value, "fact": "該当なし", "reason": "偽の答え"}
                for value in self._values_in_block(prompt)
            ]
        }

    def _fact_proposal(self, prompt: str) -> dict:
        grouped: dict[str, list[str]] = {}
        for value in self._values_in_block(prompt):
            variable = self.variable_of.get(value, "trial_fact")
            grouped.setdefault(variable, []).append(value)
        return {
            "facts": [
                {
                    "variable": variable,
                    "primitive": "passthrough",
                    "values": values,
                    "other_value_note": "この列に挙げた値ではない状態",
                    "comparison_kind": None,
                }
                for variable, values in grouped.items()
            ],
            "rationale": "偽の答え(手書きの IR の列の名前でまとめた)",
        }

    # ---- 第3要素 ----

    @staticmethod
    def _columns_in_prompt(prompt: str) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for line in prompt.splitlines():
            found = re.match(r"^- ([A-Za-z_][A-Za-z0-9_]*): 値 (.+)$", line.strip())
            if not found:
                continue
            values = re.findall(r"「(.*?)」", found.group(2).split("／種類")[0])
            out[found.group(1)] = values
        return out

    def _rows(self, prompt: str) -> dict:
        columns = self._columns_in_prompt(prompt)
        return {
            "columns": {name: "forbidden" for name in columns},
            "rows": [{name: list(values) for name, values in columns.items()}],
            "level": "禁止",
            "rationale": "偽の答え(規則だけの版と同じ。全列を禁止の側にして1行にする)",
        }


def fake_llm(root: str | Path = ROOT) -> HandwrittenAnswerLlm:
    """偽の LLM を作る(手書きの IR 2枚を読む**唯一の**口)。"""
    return HandwrittenAnswerLlm.load(root)


def real_llm(model: Optional[str] = None, *, verbose: bool = True) -> OllamaJsonLlm:
    """本物の LLM を作る。**流す前に `mem_guard.check` を呼ぶ**(K193・K83・K84)。

    手書きの IR 2枚・`testdata/procedure/` のファイルは読まない(パートA の3)。
    """
    mem_guard.check(model, verbose=verbose)
    return OllamaJsonLlm(model=model)


# --------------------------------------------------------------------------
# 型と配線の生成器に通す(パートA の5)
# --------------------------------------------------------------------------


def check_wiring(
    ir_payload: dict,
    *,
    root: str | Path = ROOT,
    registry_path: str | Path = REGISTRY_PATH,
    dmn_dir: str | Path = DMN_DIR,
    work_dir: Optional[str | Path] = None,
) -> dict:
    """作った IR を型(`clause_ir_from_json`)と配線の生成器に通す。

    登録簿は**一時の写し**に作る(`registry/` には反映しない。D43 と同じ持ち回り)。
    """
    root = Path(root)
    out: dict = {"型": False, "生成器": False, "止めた検査": None}
    try:
        ir = clause_ir_from_json(ir_payload)
        out["型"] = True
    except Exception as exc:
        out["止めた検査"] = f"型 {type(exc).__name__}: {exc}"
        return out
    work = Path(work_dir or tempfile.mkdtemp(prefix="trial_ppc_3_5_"))
    work_dmn = work / "dmn"
    if not work_dmn.exists():
        source = root / dmn_dir
        if source.exists():
            shutil.copytree(source, work_dmn)
        else:  # pragma: no cover - 通常は registry/dmn がある
            work_dmn.mkdir(parents=True)
    try:
        bundle = generate_wiring_bundle(
            ir, registry=Registry.load(root / registry_path), dmn_dir=work_dmn
        )
        out["生成器"] = True
        out["判定"] = [r["decision_id"] for r in bundle.routing_table["routes"]]
    except Exception as exc:
        out["止めた検査"] = f"生成器 {type(exc).__name__}: {exc}"
    return out


# --------------------------------------------------------------------------
# 流す
# --------------------------------------------------------------------------


@dataclass
class UnitRun:
    """単位1つの結果。"""

    unit: Unit
    clause_ref: str
    letters: int
    result: Optional[FrontstageResult] = None
    error: Optional[str] = None
    wiring: dict = field(default_factory=dict)
    elapsed_seconds: float = 0.0

    def to_json(self) -> dict:
        return {
            "単位": self.unit.unit_id,
            "文": list(self.unit.sentences),
            "属する表": self.unit.table,
            "clause_ref": self.clause_ref,
            "字数": self.letters,
            "error": self.error,
            "配線": dict(self.wiring),
            "秒": round(self.elapsed_seconds, 1),
            "result": self.result.to_json() if self.result is not None else None,
        }


def run_units(
    units: tuple[Unit, ...] = UNITS,
    *,
    llm,
    root: str | Path = ROOT,
    registry_path: str | Path = REGISTRY_PATH,
    out_dir: Optional[str | Path] = None,
    verbose: bool = True,
    time_budget_seconds: Optional[float] = TIME_BUDGET_SECONDS,
    wiring: bool = True,
) -> dict:
    """単位ごとに、まっさらな登録簿から `run_clause` を呼ぶ(教え込みはしない)。"""
    root = Path(root)
    sentences = load_sentences(root)
    runs: list[UnitRun] = []
    started = time.monotonic()
    stopped: Optional[str] = None
    for unit in units:
        clause = clause_input(unit, sentences)
        run = UnitRun(
            unit=unit, clause_ref=clause.clause_ref, letters=len(clause.clause_text)
        )
        if verbose:
            print(f"[{unit.unit_id}] {clause.clause_ref}（{run.letters}字）...", flush=True)
        began = time.monotonic()
        # 単位ごとに登録簿を読み直す(条文の間の教え込みはしない。パートA の1)
        registry = Registry.load(root / registry_path)
        stage = Frontstage(registry, llm=llm)
        try:
            run.result = stage.run_clause(clause)
        except Exception as exc:
            run.error = f"{type(exc).__name__}: {exc}"
            if verbose:
                print(f"      [ERROR] {run.error}", flush=True)
        run.elapsed_seconds = time.monotonic() - began
        if run.result is not None and wiring:
            run.wiring = check_wiring(
                run.result.ir_payload, root=root, registry_path=registry_path
            )
        runs.append(run)
        if verbose and run.result is not None:
            print(
                f"      行為 {run.result.action_name}"
                f"／条件 {len(run.result.facts.trace.conditions)}"
                f"／ゲート {'・'.join(run.result.gates.gate_names()) or 'なし'}"
                f"／配線 {run.wiring.get('生成器')}"
                f"／{run.elapsed_seconds:.0f}秒",
                flush=True,
            )
        if out_dir is not None:
            save_run(run, out_dir)
        if (
            time_budget_seconds is not None
            and time.monotonic() - started > time_budget_seconds
            and unit is not units[-1]
        ):
            stopped = (
                f"付録1.6 の上限({time_budget_seconds / 3600:.0f}時間)を超えたので"
                f"{unit.unit_id} で止めた"
            )
            if verbose:
                print(f"      [STOP] {stopped}", flush=True)
            break
    out = {
        "流した単位": [r.unit.unit_id for r in runs],
        "止めた理由": stopped,
        "秒": round(time.monotonic() - started, 1),
        "単位": [r.to_json() for r in runs],
    }
    if out_dir is not None:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "summary.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return out


def save_run(run: UnitRun, out_dir: str | Path) -> Path:
    path = Path(out_dir)
    path.mkdir(parents=True, exist_ok=True)
    target = path / f"{run.unit.unit_id}.json"
    target.write_text(
        json.dumps(run.to_json(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


# --------------------------------------------------------------------------
# 判定の表(付録1.4・1.5)。保存した結果から数え直す
# --------------------------------------------------------------------------


def score_run(run_json: dict) -> dict:
    """保存した単位1件の結果を採点する(LLM を呼ばない)。"""
    unit_id = run_json["単位"]
    result = run_json.get("result")
    row: dict = {
        "単位": unit_id,
        "字数": run_json.get("字数"),
        "error": run_json.get("error"),
        "行為": None,
        "行為の語句": None,
        "第1要素の候補": [],
        "ゲート": [],
        "人に回る": None,
        "型": run_json.get("配線", {}).get("型"),
        "生成器": run_json.get("配線", {}).get("生成器"),
        "止めた検査": run_json.get("配線", {}).get("止めた検査"),
        "呼び出し": {},
        "秒": run_json.get("秒"),
        "結論": None,
    }
    if result is None:
        row.update(score_values(unit_id, []))
        row["単位"] = unit_id
        return row
    element1 = result["elements"]["element1"]
    action = element1.get("action") or {}
    row["行為"] = action.get("normalized")
    row["行為の語句"] = action.get("surface")
    row["第1要素の候補"] = [
        c.get("surface")
        for c in ((element1.get("trace", {}).get("run") or {}).get("candidates") or [])
    ]
    row["ゲート"] = list(result.get("gates") or [])
    row["人に回る"] = result.get("human_review_status")
    row["呼び出し"] = dict(result.get("llm_calls") or {})
    table = result["elements"]["element3"].get("table") or {}
    # 第3要素が出した結論の語彙(P47(c) を確かめるために記録する)
    row["結論"] = [
        (r.get("outputs") or {}).get("decision") for r in table.get("rule_rows") or []
    ]
    scored = score_values(unit_id, condition_values(result))
    scored.pop("単位")
    row.update(scored)
    return row


def score_dir(out_dir: str | Path) -> dict:
    """保存した結果の置き場所から、判定の表を組む(付録1.4・1.5)。"""
    path = Path(out_dir)
    rows: list[dict] = []
    for unit in UNITS:
        target = path / f"{unit.unit_id}.json"
        if not target.exists():
            continue
        rows.append(score_run(json.loads(target.read_text(encoding="utf-8"))))
    singles = [r for r in rows if r["単位"] in SINGLE_UNIT_IDS]
    passed = [r for r in singles if r["型"] and r["生成器"]]
    hits = sum(r["当たり"] for r in singles)
    return {
        "行": rows,
        "まとめ": {
            "1文ずつの件数": len(singles),
            "型と生成器を通った件数": len(passed),
            "枠": sum(r["枠"] for r in singles),
            "当たり": hits,
            "余分な取り出し": sum(len(r["余分な取り出し"]) for r in singles),
            "区分": verdict(len(passed), hits, len(singles)),
        },
    }


def verdict(passed: int, hits: int, items: int = 12) -> str:
    """付録1.5 の区分(1文ずつの12件で決める)。"""
    if passed >= items and hits >= 12:
        return "成功"
    if passed >= 8 and hits >= 8:
        return "部分的な成功"
    return "失敗"


def print_table(scored: dict) -> None:
    print("\n==== 判定の表（付録1.4） ====")
    for row in scored["行"]:
        print(
            f"[{row['単位']}] {row['字数']}字／行為 {row['行為']}"
            f"（語句 {row['行為の語句']}）"
            f"／枠 {row['当たり']}/{row['枠']}"
            f"／余分 {len(row['余分な取り出し'])}"
            f"／型 {row['型']}・生成器 {row['生成器']}"
            f"／ゲート {'・'.join(row['ゲート']) or 'なし'}"
            f"／{row['秒']}秒"
        )
        if row["当たった値と枠"]:
            for hit in row["当たった値と枠"]:
                print(f"      当たり {hit['枠']} ← 「{hit['値']}」")
        if row["余分な取り出し"]:
            print(f"      余分 {'・'.join(row['余分な取り出し'])}")
        if row["止めた検査"]:
            print(f"      止めた検査 {row['止めた検査']}")
    summary = scored["まとめ"]
    print(
        f"\n型と生成器を通った件 {summary['型と生成器を通った件数']}/{summary['1文ずつの件数']}"
        f"／枠 {summary['当たり']}/{summary['枠']}"
        f"／余分な取り出し {summary['余分な取り出し']}"
        f"／**区分: {summary['区分']}**"
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fake", action="store_true", help="偽の LLM で流す")
    parser.add_argument("--real", action="store_true", help="本物の LLM で流す")
    parser.add_argument("--score", default=None, help="保存した結果から数え直す")
    parser.add_argument("--model", default=None, help="Ollama のモデル(既定は 14b)")
    parser.add_argument("--out", default=None, help="結果の置き場所")
    parser.add_argument("--units", default=None, help="流す単位(例: U01,U02)")
    parser.add_argument(
        "--budget",
        type=float,
        default=TIME_BUDGET_SECONDS,
        help="合わせての上限(秒。付録1.6)",
    )
    args = parser.parse_args(argv)
    if args.score:
        print_table(score_dir(args.score))
        return 0
    if not (args.fake or args.real):
        parser.error("--fake / --real / --score のどれかを指定する")
    units = UNITS
    if args.units:
        wanted = [u.strip() for u in args.units.split(",") if u.strip()]
        units = tuple(UNITS_BY_ID[u] for u in wanted)
    out_dir = args.out or (f"{OUT_DIR}_fake" if args.fake else OUT_DIR)
    llm = fake_llm() if args.fake else real_llm(args.model)
    out = run_units(
        units, llm=llm, out_dir=out_dir, time_budget_seconds=args.budget
    )
    print(f"\n結果: {out_dir}（{out['秒']}秒）")
    if out["止めた理由"]:
        print(f"止めた理由: {out['止めた理由']}")
    print_table(score_dir(out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
