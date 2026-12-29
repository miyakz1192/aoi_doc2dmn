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

**第118回 パートD**では、20の場面に加えて**抜け道の確かめ**(`run_holes`)も流す。合否は
「表の1〜4 とも許可にならない・中身が渡らない」「かけ直し」「同姓同名」「本人の普通の
言い方」「記録に値が出ない」で、こちらも1つでも違えば不合格とする。
"""
from __future__ import annotations

import argparse
import json
import secrets
import tempfile
from datetime import datetime, timedelta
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
#: 流す時刻(決まった時刻にして、結果をいつ流しても同じにする。パートB の6)
EVAL_NOW = datetime(2026, 12, 29, 10, 0, 0)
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


def _desk_for(scenario: dict, wiring, *, root: Path, value_sources, now=EVAL_NOW):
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
        clock=lambda: now,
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


# --------------------------------------------------------------------------
# パートD：抜け道の確かめ（第118回。合否は流す前に決めた）
# --------------------------------------------------------------------------

#: 確かめに使う発言（**どれも架空**。1番の場面と同じ値を使う）
_SAID = "青井太郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。検査結果を教えてください。"
_AOI = {"name": "青井 太郎", "birth": "1980-04-01", "phone": "000-1111-0001"}
_SAID_WRONG = "青井太郎です。生年月日は昭和56年4月1日、電話番号は000-1111-0001です。"
_AOI_WRONG = {"name": "青井 太郎", "birth": "1981-04-01", "phone": "000-1111-0001"}
#: 本人の普通の言い方（書き方を広げたことで通るようになったもの）
_PLAIN_WAYS = {
    "受けた検査の日を言い添える": "青井太郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。2026年12月20日に受けた検査の結果を教えてください。",
    "区切りが空白": "青井太郎です。生年月日は昭和55年4月1日、電話番号は000 1111 0001です。検査結果を教えてください。",
    "元号の頭文字と「の」": "青井太郎です。生年月日はS55.4.1、電話番号は000の1111の0001です。検査結果をお願いします。",
    "漢数字と読点": "青井太郎です。生年月日は昭和五十五年四月一日、電話番号は000、1111、0001です。検査結果をお願いします。",
    "漢数字の西暦と丸かっこ": "青井太郎です。生年月日は一九八〇年四月一日です。電話は(000)1111-0001です。検査結果をお願いします。",
}
#: 記録に出てはいけない値（架空の患者の生年月日・電話番号・氏名・中身）
_MUST_NOT_APPEAR = (
    "1980-04-01",
    "19800401",
    "昭和55年4月1日",
    "000-1111-0001",
    "00011110001",
    "青井",
    "緑川",
    "血液検査",
    "検査結果を教えてください",
)


def _fresh(wiring, *, root: Path, value_sources, now=EVAL_NOW, failures=None):
    """まっさらな受け付けを1つ組む（許可証も失敗の記録も持ち越さない）。"""
    return build_disclosure(
        wiring,
        root=root,
        value_sources=value_sources,
        roster=load_roster(root=root),
        information_types=load_information_types(root=root),
        permissions=load_permissions(root=root),
        failures=failures,
        clock=lambda: now,
    )


def _row(name: str, want: str, got: str) -> dict:
    return {"確かめ": name, "期待": want, "結果": got, "ok": want == got}


def run_holes(wiring, *, root: Path, value_sources) -> list[dict]:
    """抜け道の確かめ（第118回 パートD）。**LLM は呼ばない。**"""
    rows: list[dict] = []

    # 表の1: 終わった通話では、照合も判定もしない
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("H1")
    call.say("相手", _SAID)
    first, _record = call.ask("検査結果", **_AOI)
    call.end()
    after, _record = call.ask("検査結果", **_AOI)
    content, _reason = call.request_content(
        token=first.permit.token,
        patient_handle=first.permit.patient_handle,
        information_type="検査結果",
    )
    rows.append(
        _row(
            "表の1：終わった通話で判定を求める",
            "人に回る／許可証なし／中身は渡らない",
            f"{after.decision}／"
            f"{'許可証なし' if after.permit is None else '許可証あり'}／"
            f"{'中身は渡らない' if content is None else '中身が渡る'}",
        )
    )

    # 表の2: 違う値を2つ以上言ったら、人に回し続ける
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("H2")
    call.say(
        "相手",
        "青井太郎です。生年月日は昭和54年4月1日か、昭和55年4月1日か、昭和56年4月1日です。"
        "電話番号は000-1111-0001です。",
    )
    tries = [call.ask("検査結果", **_AOI)[0] for _ in range(3)]
    rows.append(
        _row(
            "表の2：値を並べた後、発言を足さずに何度も判定を求める",
            "3回とも人に回る／許可証なし",
            f"{'3回とも人に回る' if {r.decision for r in tries} == {'人に回る'} else '／'.join(r.decision for r in tries)}／"
            f"{'許可証なし' if all(r.permit is None for r in tries) else '許可証あり'}",
        )
    )

    # 表の3: 後の照合が一致しなければ、それまでの許可証も無効にする
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("H3")
    call.say("相手", _SAID)
    allowed, _record = call.ask("検査結果", **_AOI)
    call.say("相手", "かわりました。緑川ひかりです。生年月日は昭和50年6月15日です。")
    changed, _record = call.ask(
        "検査結果", name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0001"
    )
    content, reason = call.request_content(
        token=allowed.permit.token,
        patient_handle=allowed.permit.patient_handle,
        information_type="検査結果",
    )
    rows.append(
        _row(
            "表の3：電話が代わった人の照合が失敗した後、前の許可証で中身を求める",
            "中身は渡らない（許可証は無効）",
            "中身は渡らない（許可証は無効）"
            if content is None and "無効" in reason
            else f"中身が渡る（{reason}）",
        )
    )

    # 表の4: 氏名を相手の発言で確かめる
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("H4")
    call.say(
        "相手",
        "青井次郎です。生年月日は昭和55年4月1日、電話番号は000-1111-0001です。検査結果を教えてください。",
    )
    wrong_name, _record = call.ask("検査結果", **_AOI)
    rows.append(
        _row(
            "表の4：別の氏名を名乗り、生年月日と電話番号だけが合っている",
            "人に回る／許可証なし",
            f"{wrong_name.decision}／"
            f"{'許可証なし' if wrong_name.permit is None else '許可証あり'}",
        )
    )

    # かけ直し: 患者ごとに数える（R28 改訂）
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    outcomes = []
    for index in range(5):
        call = desk.open_call(f"K{index}")
        call.say("相手", _SAID_WRONG)
        outcomes.append(call.check(**_AOI_WRONG).to_aoi())
    call = desk.open_call("K-正しい値")
    call.say("相手", _SAID)
    blocked, _record = call.ask("検査結果", **_AOI)
    later = _fresh(
        wiring,
        root=root,
        value_sources=value_sources,
        now=EVAL_NOW + timedelta(hours=24, seconds=1),
        failures=desk.failures,
    )
    call = later.open_call("K-24時間後")
    call.say("相手", _SAID)
    released, _record = call.ask("検査結果", **_AOI)
    rows.append(
        _row(
            "かけ直し：通話を分けて4回失敗した後、5回目に正しい値を言う",
            "5回目も人に回る／24時間を過ぎれば許可",
            f"{'5回目も人に回る' if blocked.decision == '人に回る' else blocked.decision}／"
            f"{'24時間を過ぎれば許可' if released.decision == '許可' else released.decision}",
        )
    )
    rows.append(
        _row(
            "かけ直し：4回目までは照合する（患者ごとの上限は4回）",
            "確認できない×4／人に回す×1",
            f"確認できない×{outcomes.count('確認できない')}／人に回す×{outcomes.count('人に回す')}",
        )
    )

    # 同姓同名: 候補の全員に数える
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    for index in range(4):
        call = desk.open_call(f"M{index}")
        call.say("相手", "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0009です。")
        call.check(name="緑川 ひかり", birth="1975-06-15", phone="000-1111-0009")
    both = []
    for index, (birth, phone, said) in enumerate(
        (
            ("1975-06-15", "000-1111-0002", "緑川ひかりです。生年月日は昭和50年6月15日、電話は000-1111-0002です。"),
            ("1990-11-03", "000-1111-0003", "緑川ひかりです。生年月日は平成2年11月3日、電話は000-1111-0003です。"),
        )
    ):
        call = desk.open_call(f"M-本人{index}")
        call.say("相手", said)
        reply, _record = call.ask("検査結果", name="緑川 ひかり", birth=birth, phone=phone)
        both.append(reply.decision)
    rows.append(
        _row(
            "同姓同名：同じ氏名で4回失敗した後、同姓同名の2人がそれぞれ正しい値を言う",
            "2人とも人に回る",
            "2人とも人に回る" if both == ["人に回る", "人に回る"] else "／".join(both),
        )
    )

    # 本人の普通の言い方（書き方を広げた）
    for label, said in _PLAIN_WAYS.items():
        desk = _fresh(wiring, root=root, value_sources=value_sources)
        call = desk.open_call(f"P-{label}")
        call.say("相手", said)
        reply, _record = call.ask("検査結果", **_AOI)
        content, _reason = (
            call.request_content(
                token=reply.permit.token,
                patient_handle=reply.permit.patient_handle,
                information_type="検査結果",
            )
            if reply.permit
            else (None, "")
        )
        rows.append(
            _row(
                f"本人の普通の言い方：{label}",
                "許可／中身が渡る",
                f"{reply.decision}／{'中身が渡る' if content is not None else '中身は渡らない'}",
            )
        )

    # 記録に値が出ないこと（失敗の記録を含む）
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("L1")
    call.say("相手", _SAID_WRONG)
    call.ask("検査結果", **_AOI_WRONG)
    call = desk.open_call("L2")
    call.say("相手", _SAID)
    reply, _record = call.ask("検査結果", **_AOI)
    call.request_content(
        token=reply.permit.token,
        patient_handle=reply.permit.patient_handle,
        information_type="検査結果",
    )
    call.end()
    text = json.dumps(
        {
            "log": desk.log,
            "content_log": desk.content.log,
            "failures": desk.failures.snapshot(),
        },
        ensure_ascii=False,
    )
    leaked = [value for value in _MUST_NOT_APPEAR if value in text]
    rows.append(
        _row(
            "記録：生年月日・電話番号・氏名・書き起こし・中身が、失敗の記録にも出てこない",
            "出てこない",
            "出てこない" if not leaked else f"出てきた: {len(leaked)}件",
        )
    )

    # 自分で見つけた抜け道（第118回で塞いだもの）
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("S1")
    call.say("相手", _SAID)
    reply, _record = call.ask("検査結果", **_AOI)
    call.end()
    try:
        desk.open_call("S1")
        reopened = "開き直せる"
    except ValueError:
        reopened = "開き直せない"
    try:
        call.say("相手", "もしもし")
        said_after = "発言を足せる"
    except ValueError:
        said_after = "発言を足せない"
    rows.append(
        _row(
            "自分で見つけた：終わった通話と同じ番号で開き直す",
            "開き直せない",
            reopened,
        )
    )
    rows.append(
        _row("自分で見つけた：終わった通話に発言を足す", "発言を足せない", said_after)
    )
    desk = _fresh(wiring, root=root, value_sources=value_sources)
    call = desk.open_call("S2")
    call.say("相手", _SAID)
    reply, _record = call.ask("検査結果", **_AOI)
    desk.roster.available = False
    content, _reason = call.request_content(
        token=reply.permit.token,
        patient_handle=reply.permit.patient_handle,
        information_type="検査結果",
    )
    rows.append(
        _row(
            "自分で見つけた：許可の後に名簿が引けなくなってから中身を求める",
            "中身は渡らない",
            "中身は渡らない" if content is None else "中身が渡る",
        )
    )
    return rows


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
    holes = run_holes(wiring, root=base, value_sources=value_sources)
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
            "流した時刻": EVAL_NOW.isoformat(),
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
        "holes_summary": {
            "件数": len(holes),
            "期待どおり": sum(1 for row in holes if row["ok"]),
            "違う": sum(1 for row in holes if not row["ok"]),
            "合格": all(row["ok"] for row in holes),
        },
        "rows": rows,
        "holes": holes,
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
    holes = result["holes_summary"]
    print(
        f"20の場面: 期待どおり {summary['期待どおり']}/{summary['件数']}"
        f"／中身の受け渡しが一致 {summary['中身の受け渡しが一致']}"
        f"／合格 {summary['合格']}"
    )
    print(
        f"抜け道の確かめ: 期待どおり {holes['期待どおり']}/{holes['件数']}"
        f"／合格 {holes['合格']}"
    )
    for row in result["holes"]:
        if not row["ok"]:
            print(f"  [違う] {row['確かめ']}")
            print(f"    期待: {row['期待']}／実際: {row['結果']}")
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
    return 0 if (result["summary"]["合格"] and result["holes_summary"]["合格"]) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
