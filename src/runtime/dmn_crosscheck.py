"""自作エンジンと Drools/Kogito の DMN エンジンで、同じ要求の結論を突き合わせる(R6)。

実行時の設計書 v0.1 の R6 は「DMN の評価は、まず自作エンジン、次に Kogito で同じ結果に
なることを確かめる」と決めている。Kogito の DMN の実行部は **Drools の `kie-dmn-core`**
なので、同じ版のエンジンを小さな Java の道具(`tools/dmn_crosscheck/`)から呼び、
結論(`decision`・`reason_code`)を突き合わせる。

1. シナリオの結果(`out/runtime/runtime_scenarios_*.json`)から、**実際に DMN まで
   進んだ**判定(入口で止まらなかったもの)を取り出す
2. 判定ごとに「DMN ファイル・判定の名前・渡した値・自作エンジンの結論」を並べた
   `cases.json` を書く
3. Java の道具に流し、結論を突き合わせる

Java と Maven が無い環境では 2 までで止まる(`--cases-only`)。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Optional

from src.stage3_generate.dmn_engine import DmnModel


def build_cases(result_path: str | Path, wiring_dir: str | Path) -> list[dict]:
    """シナリオの結果から、DMN まで進んだ判定の突き合わせ材料を作る。"""
    payload = json.loads(Path(result_path).read_text(encoding="utf-8"))
    wiring = Path(wiring_dir)
    names: dict[str, dict[str, str]] = {}

    def decision_name(dmn_model: str, decision_id: str) -> Optional[str]:
        if dmn_model not in names:
            path = wiring / f"{dmn_model}.dmn"
            if not path.exists():
                names[dmn_model] = {}
            else:
                model = DmnModel(str(path))
                names[dmn_model] = {
                    did: dec.name for did, dec in model.decisions.items()
                }
        return names[dmn_model].get(decision_id)

    cases: list[dict] = []
    for item in payload.get("records", []):
        record = item["record"]
        facts = (record.get("collected") or {}).get("values") or {}
        for evaluated in record.get("decisions", []):
            result = evaluated.get("result") or {}
            if "_matched_rule" not in result:
                continue  # 入口で止まった(人に回った)ので DMN は呼んでいない
            name = decision_name(evaluated["dmn_model"], evaluated["decision_id"])
            if name is None:
                continue
            # R9: 突き合わせるのは**直した後の値**(その判定に渡した値)にする
            passed = dict(facts)
            for adjustment in evaluated.get("values_adjusted") or []:
                passed[adjustment["variable"]] = adjustment["to"]
            cases.append(
                {
                    "dmn": str((wiring / f"{evaluated['dmn_model']}.dmn").resolve()),
                    "decision": name,
                    "decision_id": evaluated["decision_id"],
                    "request_id": record.get("request_id"),
                    "facts": {k: str(v) for k, v in passed.items()},
                    "ours": {
                        "decision": result.get("decision"),
                        "reason_code": result.get("reason_code"),
                    },
                }
            )
    return cases


def compare(cases: list[dict], theirs_path: str | Path) -> dict:
    """Java の道具の出力と突き合わせる。"""
    rows = json.loads(Path(theirs_path).read_text(encoding="utf-8"))
    same = 0
    mismatches: list[dict] = []
    errors: list[dict] = []
    for row in rows:
        case, got = row["case"], row["result"]
        if "error" in got:
            errors.append({"request_id": case.get("request_id"), "error": got["error"]})
            continue
        ours = case["ours"]
        if got.get("decision") == ours["decision"] and got.get("reason_code") == ours[
            "reason_code"
        ]:
            same += 1
        else:
            mismatches.append(
                {
                    "request_id": case.get("request_id"),
                    "decision_id": case.get("decision_id"),
                    "ours": ours,
                    "theirs": {
                        "decision": got.get("decision"),
                        "reason_code": got.get("reason_code"),
                    },
                }
            )
    return {
        "cases": len(cases),
        "compared": len(rows),
        "same": same,
        "mismatches": mismatches,
        "errors": errors[:10],
        "error_count": len(errors),
    }


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="自作エンジンと Drools/Kogito の DMN エンジンを突き合わせる（R6）"
    )
    parser.add_argument("result", help="シナリオの結果 JSON")
    parser.add_argument("wiring", help="その結果を出した配線（DMN）の置き場所")
    parser.add_argument("--out-dir", default="out/runtime", help="書き出し先")
    parser.add_argument(
        "--tool-dir",
        default="tools/dmn_crosscheck",
        help="Java の道具の置き場所（pom.xml のある所）",
    )
    parser.add_argument(
        "--cases-only", action="store_true", help="cases.json を書くだけ（Java を呼ばない）"
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.result).stem
    cases = build_cases(args.result, args.wiring)
    cases_path = out_dir / f"crosscheck_cases_{stem}.json"
    cases_path.write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"突き合わせる判定: {len(cases)}件 -> {cases_path}")
    if args.cases_only:
        return 0

    tool = Path(args.tool_dir)
    classpath = tool / "target" / "classpath.txt"
    if not classpath.exists():
        print(f"クラスパスがありません（{tool}/README.md のとおり mvn を流す）")
        return 1
    theirs_path = out_dir / f"crosscheck_theirs_{stem}.json"
    proc = subprocess.run(
        [
            "java",
            "-cp",
            f"{tool / 'target' / 'classes'}:{classpath.read_text().strip()}",
            "Crosscheck",
            str(cases_path),
            str(theirs_path),
        ],
        capture_output=True,
        text=True,
    )
    print(proc.stdout.strip() or proc.stderr.strip()[-500:])
    if proc.returncode != 0:
        return proc.returncode
    out = compare(cases, theirs_path)
    print(
        f"一致: {out['same']}/{out['compared']}件（食い違い {len(out['mismatches'])}件／"
        f"エラー {out['error_count']}件）"
    )
    for row in out["mismatches"][:10]:
        print(f"  食い違い {row['request_id']} {row['decision_id']}: "
              f"自作 {row['ours']} / Drools {row['theirs']}")
    for row in out["errors"][:5]:
        print(f"  エラー {row['request_id']}: {row['error'][:120]}")
    path = out_dir / f"crosscheck_{stem}.json"
    path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
