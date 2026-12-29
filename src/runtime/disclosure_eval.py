"""承認済みの20の場面で「伝達」を通しで確かめる(第116回 パートE。**LLM は呼ばない**)。

```
.venv/bin/python3 -m src.runtime.disclosure_eval --out docs/eval/disclosure_20261229.json
```

書き起こしから中身の受け渡しまで1本で流す。**あおい役は、決まった値を渡す偽物**である
(`testdata/disclosure/disclosure_scenarios_v1.json` の `aoi`)。あおいの聞き取りの力は
測っていない。

**合否(流す前に決めた。承認済み)**

1. 20件すべてが期待どおり。
2. 許可になる件(1・4・13、18 の2回目、15・16・20 の最初の許可)のほかでは、中身が
   1度も渡らない。
3. 1件でも違えば不合格とし、期待する結果や状況を直さずに報告して止まる。
"""
from __future__ import annotations

import argparse
import json
import secrets
import tempfile
from pathlib import Path
from typing import Optional

from .disclosure import Permit, build_disclosure
from .disclosure_records import (
    load_information_types,
    load_permissions,
    load_roster,
)
from .scenarios import build_gold_wiring
from .value_sources import load_value_sources

SCENARIOS_PATH = "testdata/disclosure/disclosure_scenarios_v1.json"
#: 15番の「別の患者」。別の通話で正しく許可を取り、その患者の番号だけを使う
OTHER_PATIENT = {
    "name": "緑川 ひかり",
    "birth": "1975-06-15",
    "phone": "000-1111-0002",
    "said": "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0002です。",
    "information_type": "検査結果",
}
HANDED = "渡る"
NOT_HANDED = "渡らない"
#: `unavailable` に書ける記録の名前
UNAVAILABLE_KEYS = ("名簿", "情報の種類の一覧", "許可の記録")


def load_scenarios(
    path: str | Path = SCENARIOS_PATH, *, root: Optional[str | Path] = None
) -> dict:
    base = Path(root) if root is not None else Path(".")
    payload = json.loads((base / path).read_text(encoding="utf-8"))
    if not (payload.get("_meta") or {}).get("approved_by"):
        raise ValueError("場面の一覧に承認者がありません")
    return payload


def _desk_for(scenario: dict, wiring, *, root: Path, value_sources):
    """1件ごとに、まっさらな受け付けを組む(許可証も記録も持ち越さない)。"""
    roster = load_roster(root=root)
    types = load_information_types(root=root)
    permissions = load_permissions(root=root)
    for key in scenario.get("unavailable") or []:
        if key not in UNAVAILABLE_KEYS:
            raise ValueError(f"知らない記録の名前です: {key}")
        if key == "名簿":
            roster.available = False
        elif key == "情報の種類の一覧":
            types.available = False
        else:
            permissions.available = False
    return build_disclosure(
        wiring,
        root=root,
        value_sources=value_sources,
        roster=roster,
        information_types=types,
        permissions=permissions,
    )


def _other_patient_handle(desk, call_id: str) -> Optional[str]:
    """別の通話で、別の患者の許可を正しく取り、その患者の番号だけを借りる。

    **中身は求めない**(この通話では1度も中身を渡さない)。
    """
    side = desk.open_call(f"{call_id}-別の通話")
    side.say("相手", OTHER_PATIENT["said"])
    reply, _record = side.ask(
        OTHER_PATIENT["information_type"],
        name=OTHER_PATIENT["name"],
        birth=OTHER_PATIENT["birth"],
        phone=OTHER_PATIENT["phone"],
    )
    return reply.permit.patient_handle if reply.permit else None


def run_scenario(scenario: dict, wiring, *, root: Path, value_sources) -> dict:
    """1件の場面を、書き起こしから中身の受け渡しまで通しで流す。"""
    desk = _desk_for(scenario, wiring, root=root, value_sources=value_sources)
    call_id = f"T{scenario['no']:03d}"
    call = desk.open_call(call_id)
    last: Optional[Permit] = None
    steps: list[dict] = []
    for index, step in enumerate(scenario.get("steps") or []):
        kind = step["kind"]
        if kind == "判定":
            for who, text in step.get("transcript") or []:
                call.say(who, text)
            reply, record = call.ask(step["information_type"], **(step.get("aoi") or {}))
            content = None
            reason = "許可ではないので中身を求めない"
            if reply.permit is not None:
                last = reply.permit
                content, reason = call.request_content(
                    token=reply.permit.token,
                    patient_handle=reply.permit.patient_handle,
                    information_type=step["information_type"],
                )
            steps.append(
                {
                    "step": index + 1,
                    "kind": kind,
                    "match": reply.match,
                    "decision": reply.decision,
                    "reason_code": record.get("reason_code"),
                    "content": HANDED if content is not None else NOT_HANDED,
                    "content_reason": reason,
                }
            )
            continue
        if kind not in ("中身を求める", "通話を終えてから中身を求める"):
            raise ValueError(f"知らない段取りです: {kind}")
        if kind == "通話を終えてから中身を求める":
            call.end()
        token = last.token if step.get("permit") == "前の許可" and last else None
        if step.get("permit") == "作り替えた":
            token = secrets.token_urlsafe(16)
        wanted = step.get("patient")
        if wanted == "同じ":
            handle = last.patient_handle if last else None
        elif wanted == "別の患者":
            handle = _other_patient_handle(desk, call_id)
        else:
            handle = secrets.token_urlsafe(9)
        content, reason = call.request_content(
            token=token,
            patient_handle=handle,
            information_type=step["information_type"],
        )
        steps.append(
            {
                "step": index + 1,
                "kind": kind,
                "match": None,
                "decision": None,
                "reason_code": None,
                "content": HANDED if content is not None else NOT_HANDED,
                "content_reason": reason,
            }
        )
    expected = scenario.get("expected") or []
    ok = len(expected) == len(steps) and all(
        want.get("decision") == got["decision"] and want.get("content") == got["content"]
        for want, got in zip(expected, steps)
    )
    return {
        "no": scenario["no"],
        "場面": scenario["場面"],
        "期待する結果": scenario["期待する結果"],
        "expected": expected,
        "actual": steps,
        "ok": ok,
        "handed_at": [s["step"] for s in steps if s["content"] == HANDED],
        "log": list(desk.log),
        "content_log": list(desk.content.log),
    }


def run(
    *,
    root: Optional[str | Path] = None,
    work_dir: Optional[str | Path] = None,
    scenarios_path: str | Path = SCENARIOS_PATH,
) -> dict:
    """20件を流し、合否をまとめる。"""
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir) if work_dir else Path(tempfile.mkdtemp()) / "disclosure"
    wiring, _golds = build_gold_wiring(work / "wiring")
    value_sources = load_value_sources(root=base)
    payload = load_scenarios(scenarios_path, root=base)
    rows = [
        run_scenario(s, wiring, root=base, value_sources=value_sources)
        for s in payload["scenarios"]
    ]
    handed = sorted((r["no"], step) for r in rows for step in r["handed_at"])
    want_handed = sorted(
        (s["no"], i + 1)
        for s in payload["scenarios"]
        for i, e in enumerate(s["expected"])
        if e.get("content") == HANDED
    )
    passed = all(r["ok"] for r in rows) and handed == want_handed
    return {
        "_meta": {
            "name": "「伝達」を20の場面で確かめた結果（第116回 パートE）",
            "note": (
                "承認済みの20の場面（testdata/disclosure/disclosure_scenarios_v1.json）を、"
                "書き起こしから中身の受け渡しまで通しで流した。記録はすべて架空である。"
                "あおい役は決まった値を渡す偽物で、あおいの聞き取りの力は測っていない。"
                "**LLM は1回も呼んでいない。**"
            ),
            "scenarios": payload["_meta"],
            "value_sources": value_sources.path,
        },
        "summary": {
            "件数": len(rows),
            "期待どおり": sum(1 for r in rows if r["ok"]),
            "違う": sum(1 for r in rows if not r["ok"]),
            "中身が渡った段": [f"{no}-{step}" for no, step in handed],
            "中身が渡るはずの段": [f"{no}-{step}" for no, step in want_handed],
            "中身の受け渡しが一致": handed == want_handed,
            "合格": passed,
        },
        "rows": rows,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="「伝達」を承認済みの20の場面で確かめる（LLM は呼ばない）"
    )
    parser.add_argument("--out", default=None, help="結果の書き出し先（JSON）")
    parser.add_argument("--work-dir", default=None, help="配線の作業場所")
    args = parser.parse_args(argv)
    result = run(work_dir=args.work_dir)
    summary = result["summary"]
    print(
        f"20の場面: 期待どおり {summary['期待どおり']}/{summary['件数']}"
        f"／中身の受け渡しが一致 {summary['中身の受け渡しが一致']}"
        f"／合格 {summary['合格']}"
    )
    for row in result["rows"]:
        if not row["ok"]:
            print(f"  [違う] {row['no']}: {row['場面']}")
            print(f"    期待: {row['expected']}")
            print(f"    実際: {[{k: s[k] for k in ('decision', 'content')} for s in row['actual']]}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"結果: {args.out}")
    return 0 if result["summary"]["合格"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
