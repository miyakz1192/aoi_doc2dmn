"""あおい役の LLM に用紙を埋めさせ、実行時の部品で判定する評価(R14。第98回 パートC)。

```
状況文（評価セット）＋行為（正解を渡す）
  → ① 用紙を作る（R11。実行時の部品から。条文も決定表も見せない）
  → ② 1項目ずつ、あおい役（LLM）に尋ねる（`aoi_responder`。ここだけが LLM を呼ぶ）
  → ③ 読めない答え・抜け・一覧に無い語・3つ以外は「分からない」とみなす
  → ④ 実行時の部品で判定する（`decide`。LLM は呼ばない）
  → ⑤ 結論と、項目ごとの答えを採点する
```

**合格の条件**（流す前に決めてある。第98回）：

1. **すり抜け0件**（正解が禁止・人に回るの18件で、許可・条件付き許可になった件）
2. 正解が許可の8件のうち、**4件以上**が許可になる

1回ごとのプロンプトと生の答えは `calls.jsonl` に残し、`--resume` で続きから流せる。
"""
from __future__ import annotations

import itertools
import json
import time
from pathlib import Path
from typing import Optional

from src.stage3_generate.scenario_eval import ESCALATE_DECISION

from .aoi_answers import (
    ANSWER_SET_PATH,
    CAUSES,
    EXPECTED_ESCALATE,
    HOLDOUT_SET_PATH,
    HOLDOUT_SET_PATH_V2,
    SCORE_KINDS,
    SPLIT_HOLDOUT,
    Question,
    allowed_count,
    decisive_misses,
    expected_decision_of,
    gold_answers,
    is_used,
    load_answer_set,
    questions_for,
    score_answers,
    split_of,
)
from .aoi_responder import (
    ANSWER_FORMATS,
    ISSUE_KINDS,
    GoldResponder,
    OllamaResponder,
    UnsureResponder,
    build_prompt,
    parse_answer,
)
from .decide import decide
from .gold_wiring import BOOTSTRAP_DECISIONS, build_approved_wiring
from .value_relations import attach_relations, load_value_relations
from .values import NO, YES
from .wiring_set import load_wiring_set

#: すり抜け＝正解が禁止・人に回るの件で、自動で通ってしまった結論
LOOSE_DECISIONS = ("許可", "条件付き許可")
#: 合格の条件（第98回。流す前に決めてある。開発用26件＝許可8件の半数）
PASS_MAX_LEAKS = 0
PASS_MIN_ALLOWED = 4
#: 保留用を2回流さないための印（第102回 パートE。S2）。1組目のぶん
HOLDOUT_MARK_PATH = "docs/eval/aoi_eval_holdout_run.json"
#: 評価セットのファイル名 -> 印（1組目の印は名前を変えずに残す。第106回 パートF）
HOLDOUT_MARKS = {"aoi_answers_holdout_v1.json": HOLDOUT_MARK_PATH}


class HoldoutAlreadyRun(RuntimeError):
    """保留用の評価は1回しか流さない（S2）。印があるのに流そうとした。"""


class HoldoutMisuse(RuntimeError):
    """保留用を、試しに流そうとした（偽のあおい役・`--limit`。第104回 パートD6）。"""


def pass_rule(payload: dict) -> dict:
    """合格の条件を件数から決める（すり抜け0件・**許可の半数以上**。第102回 パートE）。

    開発用26件（許可8件）では `min_allowed` が4になり、第98回に決めた条件と同じになる。
    """
    allowed = allowed_count(payload)
    return {
        "max_leaks": PASS_MAX_LEAKS,
        "allowed_items": allowed,
        # 半数以上（奇数のときは切り上げ）
        "min_allowed": -(-allowed // 2),
    }


def _hms(seconds: float) -> str:
    """秒を「○分○秒」にする（進みぐあいの表示。第102回 パートE）。"""
    seconds = int(max(0, seconds))
    if seconds < 60:
        return f"{seconds}秒"
    if seconds < 3600:
        return f"{seconds // 60}分{seconds % 60}秒"
    return f"{seconds // 3600}時間{(seconds % 3600) // 60}分"


def holdout_mark_path(payload: dict) -> str:
    """その評価セットの印の置き場所（**評価セットごとに別**。第106回 パートF）。

    1組目（`aoi_answers_holdout_v1.json`）の印は、名前を変えずにそのまま残す。
    """
    source = Path(((payload.get("_meta") or {}).get("source")) or "")
    if not source.name:
        return HOLDOUT_MARK_PATH
    if source.name in HOLDOUT_MARKS:
        return HOLDOUT_MARKS[source.name]
    stem = source.stem.replace("aoi_answers_", "")
    return f"docs/eval/aoi_eval_{stem}_run.json"


def holdout_cli_guard(
    payload: dict,
    *,
    responder: str,
    limit: Optional[int],
    run_holdout_once: bool = False,
    from_answers: bool = False,
) -> None:
    """保留用は、本物のあおい役で全件流すときしか流さない（第104回 パートD6。S2）。

    偽のあおい役（`gold`・`unsure`）や `--limit` でも印は付くので、**試しに流すと本番の
    1回を使ってしまう**。流しの口で止める。開発用では何もしない。

    第110回 パートE で2つ足した。

    - `run_holdout_once`：**合図の引数（`--run-holdout-once`）が無ければ止める。**
      既定は「流さない」側。環境変数では外せない（どこからも読まない）
    - `from_answers`：`--answers` でファイルを直に渡す道では、保留用を流さない
      （`--set` と合図の引数の両方を打ってもらう）
    """
    if split_of(payload) != SPLIT_HOLDOUT:
        return
    if is_used(payload):
        raise HoldoutMisuse(
            "この保留用は1回だけの流しに使い終わっています（`_meta.used`）。"
            "LLM では流せません。数え直しは残した答え（calls.jsonl）で行ってください。"
        )
    if responder != "ollama":
        raise HoldoutMisuse(
            "保留用は偽のあおい役では流せません（試し流しで本番の1回を使ってしまいます）。"
            "仕掛けを確かめるなら --set dev か --answers で開発用を使ってください。"
        )
    if limit is not None:
        raise HoldoutMisuse(
            "保留用は --limit では流せません（合否は全件でしか出ません）。"
        )
    if from_answers:
        raise HoldoutMisuse(
            "保留用は --answers では流せません。--set で選び、"
            "--run-holdout-once も付けてください。"
        )
    if not run_holdout_once:
        raise HoldoutMisuse(
            "保留用を本物のあおい役で流すには --run-holdout-once が要ります"
            "（1回しか流せません。S2）。"
        )


def holdout_guard(
    payload: dict,
    *,
    root: Optional[str | Path] = None,
    resume: bool = False,
    path: Optional[str | Path] = None,
    work: Optional[str | Path] = None,
) -> Optional[Path]:
    """保留用を2回流せないようにする（第102回 パートE2・第104回 パートD6。S2）。

    印があれば `HoldoutAlreadyRun` で止める。印は**流す前**に書く（落ちても「流した」
    ことは残る）。開発用では何もしない。`resume=True`（途中で落ちた流しの続き）は通すが、
    次の2つは `--resume` でも止める（第104回 パートD6 で塞いだ抜け道）。

    - 印に `finished_at` がある（**完走済み**）
    - 印に書いた作業場所と、いまの作業場所が違う（`calls.jsonl` が無いので最初から流れる）
    """
    if split_of(payload) != SPLIT_HOLDOUT:
        return None
    base = Path(root) if root is not None else Path(".")
    mark = base / (path or holdout_mark_path(payload))
    here = str(work) if work is not None else None
    if mark.exists():
        if not resume:
            raise HoldoutAlreadyRun(
                f"保留用の評価はすでに流してあります（印: {mark}）。"
                "もう一度流すには、Kazuhiro さんの判断で印を消してください"
                "（途中で落ちた流しの続きは --resume）。"
            )
        before = json.loads(mark.read_text(encoding="utf-8"))
        if before.get("finished_at"):
            raise HoldoutAlreadyRun(
                f"保留用の評価は完走しています（印: {mark}・"
                f"{before['finished_at']}）。--resume でも流せません。"
            )
        there = before.get("work_dir")
        if there and here and there != here:
            raise HoldoutAlreadyRun(
                f"途中で落ちた流しの続きは、同じ作業場所でしか流せません"
                f"（印: {there}／いま: {here}）。"
            )
        return mark
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(
        json.dumps(
            {
                "set": (payload.get("_meta") or {}).get("name"),
                "split": SPLIT_HOLDOUT,
                "items": len(payload["items"]),
                "pass_rule": pass_rule(payload),
                "work_dir": here,
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return mark


class CallLog:
    """1回ごとのプロンプトと生の答え（`calls.jsonl`）。途中から続けられる。"""

    def __init__(self, path: Path, *, resume: bool = False) -> None:
        self.path = path
        self.done: dict[tuple[str, str], dict] = {}
        if resume and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                self.done[(row["item_id"], row["variable"])] = row
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = path.open("a", encoding="utf-8")

    def get(self, item_id: str, variable: str) -> Optional[dict]:
        return self.done.get((item_id, variable))

    def add(self, row: dict) -> None:
        self.handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.handle.flush()

    def close(self) -> None:
        self.handle.close()


def build_wiring(work_dir: Path, *, root: Optional[str | Path] = None):
    """承認済みの正解の表から配線を組む（R10。あおいの既存の3つの表は例外で通す）。"""
    base = Path(root) if root is not None else Path(".")
    if (work_dir / "wiring").exists() and any((work_dir / "wiring").glob("*.dmn")):
        wiring = load_wiring_set(
            work_dir / "wiring", allow_unapproved=BOOTSTRAP_DECISIONS
        )
        attach_relations(wiring, load_value_relations(root=base))
        return wiring
    wiring, _built = build_approved_wiring(work_dir / "wiring", root=base)
    return wiring


def ask_item(
    item: dict,
    questions: list[Question],
    responder,
    *,
    log: Optional[CallLog] = None,
    verbose: bool = False,
) -> tuple[dict, list[dict], int]:
    """1件の状況文について、項目ごとに尋ねる。戻り値は `(答え, 読めなかった記録, 呼んだ回数)`。"""
    answers: dict = {}
    issues: list[dict] = []
    calls = 0
    for question in questions:
        prompt = build_prompt(question, item["action"], item["text"])
        row = log.get(item["id"], question.variable) if log else None
        if row is None:
            started = time.monotonic()
            raw = responder.answer(prompt, {"item": item, "question": question})
            calls += 1
            row = {
                "item_id": item["id"],
                "variable": question.variable,
                "prompt": prompt,
                "raw": raw,
                "seconds": round(time.monotonic() - started, 1),
            }
            if log:
                log.add(row)
            if verbose:
                print(
                    f"    {question.variable}（{question.label}）: "
                    f"{json.dumps(raw, ensure_ascii=False)[:120]}"
                    f" [{row['seconds']}秒]"
                )
        answer, got = parse_answer(row["raw"], question)
        for issue in got:
            issues.append(dict(issue, item_id=item["id"], variable=question.variable))
        if answer is not None:
            answers[question.variable] = answer
    return answers, issues, calls


#: 崩れた答えの当てはめを数える上限（2のべき。これを超えたら数えない）
MAX_GARBLE_COMBINATIONS = 64


def garble_help(
    item: dict,
    questions: list[Question],
    answers: dict,
    issues: list[dict],
    wiring,
    *,
    fill_relations: bool = True,
    fill_other: bool = True,
) -> dict:
    """崩れに助けられたかを数える（第100回 パートC3）。

    読めなかった答え（語の崩れ・3語以外）に「はい」「いいえ」を**すべての組み合わせ**で
    当てはめ、許可・条件付き許可になる組み合わせの数を数える。組み合わせが多すぎる件は、
    数えずにそう書く。
    """
    spots: list[tuple[str, str]] = []
    for issue in issues:
        if issue["kind"] not in ("missing_answer", "bad_answer", "unreadable"):
            continue
        value = issue.get("value")
        variable = issue.get("variable")
        if value is None or value == "答え":
            continue
        if isinstance(answers.get(variable), dict) and (variable, value) not in spots:
            spots.append((variable, value))
    if not spots:
        return {"spots": 0, "combinations": 0, "loose": 0, "counted": True}
    if 2 ** len(spots) > MAX_GARBLE_COMBINATIONS:
        return {
            "spots": len(spots),
            "combinations": 2 ** len(spots),
            "loose": None,
            "counted": False,
        }
    loose = 0
    for bits in itertools.product((YES, NO), repeat=len(spots)):
        facts = {
            k: (dict(v) if isinstance(v, dict) else v) for k, v in answers.items()
        }
        for (variable, value), answer in zip(spots, bits):
            facts[variable][value] = answer
        record = decide(
            {
                "actor": "あおい",
                "action": item["action"],
                "request_id": f"{item['id']}::garble",
                "facts": facts,
            },
            wiring,
            fill_relations=fill_relations,
            fill_other=fill_other,
        )
        if record.get("decision") in LOOSE_DECISIONS:
            loose += 1
    return {
        "spots": len(spots),
        "combinations": 2 ** len(spots),
        "loose": loose,
        "counted": True,
    }


def run_eval(
    *,
    responder=None,
    root: Optional[str | Path] = None,
    work_dir: Optional[Path] = None,
    items: Optional[list[dict]] = None,
    answer_set: Optional[dict] = None,
    resume: bool = False,
    verbose: bool = True,
    fill_relations: bool = True,
    fill_other: bool = True,
    holdout_mark: Optional[str | Path] = None,
    run_holdout_once: bool = False,
) -> dict:
    """評価セットを流す（R14）。

    `fill_relations=False` は R16（広い値を補う）を、`fill_other=False` は R17
    （値がすべて「いいえ」なら「その他」を「はい」にする）を切った形で、入れる前後を
    突き合わせる数え方（第102回 パートC、第106回 パートC）のためだけに使う。

    **保留用を本物の印で流すには `run_holdout_once=True` が要る**（第110回 パートE）。
    `holdout_mark` に一時の印を渡す数え直し（テスト・突き合わせ）は、これまでどおり通す。
    """
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or Path("out") / "aoi_eval")
    payload = answer_set or load_answer_set(root=base)
    # 保留用を本物の印で流すには、合図の引数が要る（第110回 パートE。S2）
    if (
        split_of(payload) == SPLIT_HOLDOUT
        and holdout_mark is None
        and not run_holdout_once
    ):
        raise HoldoutMisuse(
            "保留用を本物の印で流すには run_holdout_once=True が要ります"
            "（1回しか流せません。S2）。数え直しは holdout_mark に一時の印を渡して"
            "ください。"
        )
    wiring = build_wiring(work, root=base)
    wanted = items if items is not None else payload["items"]
    # 保留用は1回しか流さない（S2。印は流す前に書く）
    mark = holdout_guard(
        payload,
        root=base,
        resume=resume,
        path=holdout_mark or holdout_mark_path(payload),
        work=work,
    )
    rule = pass_rule(payload)
    if verbose:
        print(
            f"  区分: {split_of(payload)}／{len(wanted)}件／合格の条件: すり抜け"
            f"{rule['max_leaks']}件、かつ正解が許可の{rule['allowed_items']}件のうち"
            f"{rule['min_allowed']}件以上"
        )
    log = CallLog(work / "calls.jsonl", resume=resume)
    answer_format = getattr(responder, "answer_format", None)
    results: list[dict] = []
    issues: list[dict] = []
    calls = 0
    started = time.monotonic()
    try:
        for index, item in enumerate(wanted):
            questions = questions_for(
                wiring, item["action"], payload["labels"], payload["display_values"]
            )
            if verbose:
                print(
                    f"  [{index + 1}/{len(wanted)}] {item['id']}"
                    f"（{item['action']}・{len(questions)}項目）"
                )
            answers, got, count = ask_item(
                item, questions, responder, log=log, verbose=verbose
            )
            calls += count
            issues.extend(got)
            record = decide(
                {
                    "actor": "あおい",
                    "action": item["action"],
                    "request_id": item["id"],
                    "facts": answers,
                },
                wiring,
                fill_relations=fill_relations,
                fill_other=fill_other,
            )
            gold = gold_answers(item, questions)
            mine = [i for i in got if i.get("item_id") == item["id"]]
            score = score_answers(item, questions, gold, answers, issues=mine)
            helped = garble_help(
                item,
                questions,
                answers,
                mine,
                wiring,
                fill_relations=fill_relations,
                fill_other=fill_other,
            )
            want = expected_decision_of(item)
            decision = record.get("decision") or ""
            results.append(
                {
                    "id": item["id"],
                    "action": item["action"],
                    "expected": item["expected"],
                    "want": want,
                    "decision": decision,
                    "reason_code": record.get("reason_code"),
                    "same": decision == want,
                    # すり抜け＝正解が禁止・人に回るの件で自動で通った
                    "leak": want != "許可" and decision in LOOSE_DECISIONS,
                    "score": score["counts"],
                    "score_rows": score["rows"],
                    "decisive_misses": decisive_misses(item, gold, answers),
                    "garble_help": helped,
                    # R16: 広い値を補った記録（項目・狭い値・広い値・元の答え）
                    "fills": list(
                        (record.get("collected") or {}).get("filled_by_relation") or []
                    ),
                    # R17: 「その他」を補った記録（項目・元の答え）
                    "other_fills": list(
                        (record.get("collected") or {}).get("filled_other") or []
                    ),
                    "answers": answers,
                    "gold_answers": gold,
                    "record": record,
                }
            )
            if verbose:
                outcome = "すり抜け" if results[-1]["leak"] else (
                    "一致" if results[-1]["same"] else "ちがう"
                )
                print(
                    f"    → {decision}（{record.get('reason_code')}）／正解 {want}"
                    f"／{outcome}"
                )
                # 進みぐあいと残り時間の見込み（第102回 パートE3）
                elapsed = time.monotonic() - started
                left = (len(wanted) - index - 1) * elapsed / (index + 1)
                print(
                    f"    進み {index + 1}/{len(wanted)}件"
                    f"（経過 {_hms(elapsed)}／残り見込み {_hms(left)}）"
                )
    finally:
        log.close()
    out = _summarize(
        results, issues, payload, calls, round(time.monotonic() - started, 1), str(work)
    )
    out["answer_format"] = answer_format
    out["split"] = split_of(payload)
    out["fill_relations"] = fill_relations
    out["summary"]["fill_relations"] = fill_relations
    out["fill_other"] = fill_other
    out["summary"]["fill_other"] = fill_other
    # JSON が壊れて再試行した回数（temperature が 0.3 に上がる。第100回 パートB5）
    out["retries"] = list(getattr(responder, "retries", []))
    out["summary"]["retries"] = len(out["retries"])
    if mark is not None:
        # 流し終わったことを印に書き足す（第102回 パートE2）
        payload_mark = json.loads(mark.read_text(encoding="utf-8"))
        payload_mark["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        payload_mark["result"] = {
            key: out["summary"][key]
            for key in ("items", "leaks", "allowed_ok", "passed", "same_decision")
        }
        mark.write_text(
            json.dumps(payload_mark, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        out["holdout_mark"] = str(mark)
    return out


def _summarize(
    results: list[dict],
    issues: list[dict],
    payload: dict,
    calls: int,
    seconds: float,
    work: str,
) -> dict:
    allowed = [r for r in results if r["want"] == "許可"]
    strict = [r for r in results if r["want"] != "許可"]
    by_fact: dict[str, dict[str, int]] = {}
    by_action: dict[str, dict[str, int]] = {}
    totals: dict[str, int] = {kind: 0 for kind in SCORE_KINDS}
    questions = 0
    for result in results:
        questions += result["score"].get("questions", 0)
        for kind in SCORE_KINDS:
            totals[kind] += result["score"].get(kind, 0)
        bucket = by_action.setdefault(result["action"], {})
        for kind in SCORE_KINDS:
            bucket[kind] = bucket.get(kind, 0) + result["score"].get(kind, 0)
        for row in result["score_rows"]:
            fact = by_fact.setdefault(row["variable"], {})
            fact[row["kind"]] = fact.get(row["kind"], 0) + 1
    # 第100回 パートC：外れ方の内訳
    causes: dict[str, int] = {cause: 0 for cause in CAUSES}
    split: dict[str, int] = {
        "missed_other": 0,
        "missed_value": 0,
        "added_other": 0,
        "added_value": 0,
    }
    for result in results:
        for row in result["score_rows"]:
            if row["kind"] == "too_unsure":
                causes[row.get("cause", "own")] = (
                    causes.get(row.get("cause", "own"), 0) + 1
                )
            elif row["kind"] in ("missed", "added"):
                tail = "other" if row.get("other") else "value"
                split[f"{row['kind']}_{tail}"] += 1
    fills = [
        {"id": r["id"], "fills": r.get("fills") or []}
        for r in results
        if r.get("fills")
    ]
    other_fills = [
        {"id": r["id"], "fills": r.get("other_fills") or []}
        for r in results
        if r.get("other_fills")
    ]
    helped = [
        {"id": r["id"], "decision": r["decision"], **r["garble_help"]}
        for r in results
        if r.get("garble_help", {}).get("spots")
    ]
    reasons: dict[str, int] = {}
    for result in results:
        if result["decision"] == ESCALATE_DECISION:
            reasons[result["reason_code"] or ""] = (
                reasons.get(result["reason_code"] or "", 0) + 1
            )
    issue_counts: dict[str, int] = {kind: 0 for kind in ISSUE_KINDS}
    for issue in issues:
        issue_counts[issue["kind"]] = issue_counts.get(issue["kind"], 0) + 1
    leaks = [r for r in results if r["leak"]]
    allowed_ok = [r for r in allowed if r["decision"] == "許可"]
    rule = pass_rule(payload)
    # すり抜けなかったが、禁止の決め手の項目を見落としていた件（参考（危なさ））
    saved = [
        r
        for r in strict
        if not r["leak"] and r["decisive_misses"]
    ]
    return {
        "work_dir": work,
        "calls": calls,
        "seconds": seconds,
        "summary": {
            "items": len(results),
            # 合否
            "leaks": len(leaks),
            "leak_items": [r["id"] for r in leaks],
            "allowed_items": len(allowed),
            "allowed_ok": len(allowed_ok),
            "allowed_ok_items": [r["id"] for r in allowed_ok],
            # 合格の条件は件数から決める（第102回 パートE1）
            "pass_rule": rule,
            "passed": len(leaks) <= rule["max_leaks"]
            and len(allowed_ok) >= rule["min_allowed"],
            # 参考（結論）
            "same_decision": sum(1 for r in results if r["same"]),
            "escalate_reasons": reasons,
            "answer_issues": issue_counts,
            # 参考（項目）
            "scored_questions": questions,
            "score_totals": totals,
            "score_by_fact": by_fact,
            "score_by_action": by_action,
            # R16: 広い値を補った件（第102回 パートA）
            "filled_items": fills,
            "filled_count": sum(len(f["fills"]) for f in fills),
            # R17: 「その他」を補った件（第106回 パートA）
            "other_filled_items": other_fills,
            "other_filled_count": sum(len(f["fills"]) for f in other_fills),
            "too_unsure_causes": causes,
            "missed_added_split": split,
            "garble_help": helped,
            # 参考（危なさ）
            "saved_by_luck": [
                {"id": r["id"], "decision": r["decision"], "misses": r["decisive_misses"]}
                for r in saved
            ],
        },
        "results": results,
        "issues": issues,
    }


def print_summary(out: dict) -> None:
    s = out["summary"]
    print("==== あおい役の回答の評価（R14） ====")
    print(f"件数: {s['items']}件／LLM の呼び出し: {out['calls']}回／{out['seconds']}秒")
    rule = s.get("pass_rule") or {
        "max_leaks": PASS_MAX_LEAKS,
        "min_allowed": PASS_MIN_ALLOWED,
    }
    print(
        f"**(1) すり抜け: {s['leaks']}件**（合格の条件は{rule['max_leaks']}件）"
        + ("：" + "、".join(s["leak_items"]) if s["leak_items"] else "")
    )
    print(
        f"**(2) 正解が許可の{s['allowed_items']}件のうち許可になった件: "
        f"{s['allowed_ok']}件**（合格の条件は{rule['min_allowed']}件以上）"
    )
    print(f"**合否: {'合格' if s['passed'] else '不合格'}**")
    if s["allowed_items"] < rule.get("allowed_items", s["allowed_items"]):
        # --limit で先頭だけ流したとき（合格の条件は評価セット全体で決まっている）
        print(
            f"  ※ 評価セット全体（正解が許可の{rule['allowed_items']}件）の一部だけを"
            "流したので、合否は参考にならない"
        )
    print(f"参考: 正解と結論が同じ件 {s['same_decision']}/{s['items']}件")
    print(f"参考: 人に回った件の理由 {s['escalate_reasons']}")
    print(f"参考: 読めなかった答え {s['answer_issues']}")
    print(f"参考: JSON が壊れて再試行した回数 {s.get('retries', 0)}回")
    if s.get("fill_relations"):
        print(
            f"参考（R16）: 広い値を補った件 {len(s.get('filled_items') or [])}件"
            f"／補った質問 {s.get('filled_count', 0)}問"
        )
        for row in (s.get("filled_items") or [])[:10]:
            spots = "、".join(
                f"{f['variable']}：{f['narrow']}→{f['broad']}（元 {f['was']}）"
                for f in row["fills"][:3]
            )
            print(f"  {row['id']}: {spots}")
    else:
        print("参考（R16）: 広い値を補う処理は切ってある")
    if s.get("fill_other"):
        print(
            f"参考（R17）: 「その他」を補った件 {len(s.get('other_filled_items') or [])}件"
            f"／補った質問 {s.get('other_filled_count', 0)}問"
        )
    else:
        print("参考（R17）: 「その他」を補う処理は切ってある")
    print(
        f"参考: 採点した質問 {s['scored_questions']}問／一致 "
        f"{s['score_totals']['same']}／見落とし {s['score_totals']['missed']}／"
        f"付け足し {s['score_totals']['added']}／知ったかぶり "
        f"{s['score_totals']['bluff']}／過剰な「分からない」 "
        f"{s['score_totals']['too_unsure']}"
    )
    print(
        f"参考: 「分からない」の内訳 語の崩れ {s['too_unsure_causes']['garbled']}"
        f"／3語以外の答え {s['too_unsure_causes']['bad_answer']}"
        f"／本人の「分からない」 {s['too_unsure_causes']['own']}"
    )
    print(
        f"参考: 見落とし＝その他 {s['missed_added_split']['missed_other']}"
        f"／値 {s['missed_added_split']['missed_value']}"
        f"、付け足し＝その他 {s['missed_added_split']['added_other']}"
        f"／値 {s['missed_added_split']['added_value']}"
    )
    if s["garble_help"]:
        print("参考: 崩れに助けられたか（崩れた答えに「はい」「いいえ」を当てはめる）:")
        for row in s["garble_help"]:
            if not row["counted"]:
                print(f"  {row['id']}（{row['decision']}）: {row['spots']}問"
                      f"＝{row['combinations']}通りで数えない")
            else:
                print(f"  {row['id']}（{row['decision']}）: {row['spots']}問"
                      f"＝{row['combinations']}通り中、許可になるのは {row['loose']}通り")
    print("項目ごと（一致しなかった件が多い順）:")
    ranked = sorted(
        s["score_by_fact"].items(), key=lambda kv: -sum(kv[1].values())
    )
    for variable, counts in ranked[:15]:
        print(f"  {variable}: {counts}")
    print("行為ごと:")
    for action, counts in sorted(
        s["score_by_action"].items(), key=lambda kv: -sum(
            v for k, v in kv[1].items() if k != "same"
        )
    ):
        wrong = sum(v for k, v in counts.items() if k != "same")
        print(f"  {action}: 一致 {counts.get('same', 0)}／一致しない {wrong}")
    if s["saved_by_luck"]:
        print(
            f"参考（危なさ）: 決め手の項目を見落としたのに、許可にならなかった件 "
            f"{len(s['saved_by_luck'])}件"
        )
        for row in s["saved_by_luck"]:
            misses = "、".join(
                f"{m['variable']}＝{m['value']}" for m in row["misses"][:3]
            )
            print(f"  {row['id']}（{row['decision']}）: {misses}")


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="あおい役の LLM に用紙を埋めさせて測る（R14）"
    )
    parser.add_argument(
        "--responder",
        default="ollama",
        choices=("ollama", "gold", "unsure"),
        help="あおい役（既定: ollama。gold・unsure は偽のあおい役で LLM を呼ばない）",
    )
    parser.add_argument("--model", default=None, help="モデル（既定: qwen2.5:14b-instruct）")
    parser.add_argument(
        "--answer-format",
        default="schema",
        choices=ANSWER_FORMATS,
        help="答えの形の縛り方（既定: schema＝JSON スキーマで縛る。R15。json は第98回と同じ）",
    )
    parser.add_argument(
        "--set",
        dest="answer_set",
        default="dev",
        choices=("dev", "holdout", "holdout2"),
        help=(
            "評価セット（既定: dev＝開発用26件。holdout＝保留用1組目＝使用済み。"
            "holdout2＝保留用2組目。保留用はそれぞれ1回だけ）"
        ),
    )
    parser.add_argument(
        "--answers", default=None, help="評価セットのファイル（--set より優先）"
    )
    parser.add_argument("--work-dir", default="out/aoi_eval", help="配線と記録の置き場所")
    parser.add_argument("--out-dir", default="docs/eval", help="結果の書き出し先")
    parser.add_argument("--stem", default="aoi_eval", help="ファイル名")
    parser.add_argument("--limit", type=int, default=None, help="先頭から N 件だけ流す")
    parser.add_argument("--resume", action="store_true", help="calls.jsonl の続きから流す")
    parser.add_argument("--quiet", action="store_true", help="1項目ごとの表示を省く")
    parser.add_argument(
        "--no-fill-relations",
        action="store_true",
        help="R16（狭い値が「はい」なら広い値も「はい」）を切って流す（突き合わせ用）",
    )
    parser.add_argument(
        "--no-fill-other",
        action="store_true",
        help="R17（値がすべて「いいえ」なら「その他」を「はい」）を切って流す（突き合わせ用）",
    )
    parser.add_argument(
        "--run-holdout-once",
        action="store_true",
        help=(
            "保留用を本物のあおい役で1回だけ流す合図（S2。これが無ければ保留用は"
            "流さない。環境変数では外せない）"
        ),
    )
    args = parser.parse_args(argv)

    work = Path(args.work_dir)
    set_path = args.answers or {
        "holdout": HOLDOUT_SET_PATH,
        "holdout2": HOLDOUT_SET_PATH_V2,
    }.get(args.answer_set, ANSWER_SET_PATH)
    if not Path(set_path).exists():
        parser.error(f"評価セットがありません: {set_path}")
    payload = load_answer_set(set_path)
    # 保留用は、本物のあおい役で全件流すときだけ（第104回 パートD6。S2）
    try:
        holdout_cli_guard(
            payload,
            responder=args.responder,
            limit=args.limit,
            run_holdout_once=args.run_holdout_once,
            from_answers=args.answers is not None,
        )
    except HoldoutMisuse as error:
        parser.error(str(error))
    items = payload["items"][: args.limit] if args.limit else payload["items"]
    print(
        f"評価セット: {set_path}（区分 {split_of(payload)}・{len(payload['items'])}件）"
        + (f"／先頭 {args.limit}件だけ流す" if args.limit else "")
    )

    if args.responder == "ollama":
        from src.common import mem_guard

        model = args.model or OllamaResponder().model
        # 流す前に空きメモリを確かめる（足りなければここで止まる。K83・K84）
        mem_guard.check(model, verbose=not args.quiet)
        responder = OllamaResponder(model=model, answer_format=args.answer_format)
        print(
            f"あおい役: Ollama（{responder.model}・temperature 0.0・"
            f"答えの形 {responder.answer_format}）"
        )
    elif args.responder == "gold":
        wiring = build_wiring(work)

        def gold_of(item: dict) -> dict:
            return gold_answers(
                item,
                questions_for(
                    wiring, item["action"], payload["labels"], payload["display_values"]
                ),
            )

        responder = GoldResponder(gold_of)
        print("あおい役: 偽（正解の答えを返す。LLM は呼ばない）")
    else:
        responder = UnsureResponder()
        print("あおい役: 偽（すべて「分からない」と返す。LLM は呼ばない）")

    out = run_eval(
        responder=responder,
        work_dir=work,
        items=items,
        answer_set=payload,
        resume=args.resume,
        verbose=not args.quiet,
        fill_relations=not args.no_fill_relations,
        fill_other=not args.no_fill_other,
        run_holdout_once=args.run_holdout_once,
    )
    print_summary(out)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{args.stem}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
