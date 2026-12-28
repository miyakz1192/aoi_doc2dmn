"""あおいの元の送信の表を、答えの組み合わせで総当たりする(第114回 パートD。**LLM は呼ばない**)。

正解 IR 5件の配線(あおいの元の表を通る配線)の「送信」が読む9項目について、答えの
組み合わせを**すべて**並べ、取得元の表の**あり・なし**で同じ結論になるかを見る。

- passthrough の項目は、値を1つだけ「はい」にする形(その他を含む)を並べる
- 比較型・分類型の項目は、取れる値を1つずつ置く
- `provided_information` の「複製物」は除く(第114回 HANDOFF 確かめたこと3 と同じ並べ方)

```
.venv/bin/python3 -m src.runtime.base_send_sweep --out out/r114/base_send_sweep.json
```

9項目はすべて「記録」なので(R18。v0.11)、表ありでは `master` の口から渡す。表なしは
これまでどおり `facts`(申告)から渡す。**結論が食い違えば、それは R18 が結論を変えた
ということである。**
"""
from __future__ import annotations

import argparse
import itertools
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Optional

from src.stage3_generate.ir_schema import OTHER_VALUE

from .decide import decide, form_for_request
from .scenarios import build_gold_wiring
from .value_sources import VALUE_SOURCES_PATH, ValueSources, load_value_sources
from .values import NO, YES

#: 総当たりする要求(あおいの元の送信の表)
ACTOR = "あおい"
ACTION = "送信"
#: 並べない値(第114回 HANDOFF 確かめたこと3)
SKIPPED_VALUES = {"provided_information": ("複製物",)}
#: 許可の件が、どれか1つ変われば許可でなくなることを確かめる項目(確かめたこと3)
DECISIVE_FACTS = ("has_medical", "identifiable", "contact_consent")


def choices_of(form: dict) -> dict[str, list]:
    """項目ごとに、置く答えを並べる(passthrough は値1つだけ「はい」の形)。"""
    out: dict[str, list] = {}
    for variable, entry in form.items():
        values = [
            v for v in entry["values"] if v not in SKIPPED_VALUES.get(variable, ())
        ]
        if entry.get("answers") is None:
            # 比較型・分類型は、値をそのまま置く
            out[variable] = list(values)
            continue
        out[variable] = [
            {v: (YES if v == chosen else NO) for v in entry["values"]}
            for chosen in values
        ]
    return out


def combinations_of(choices: dict[str, list]) -> list[dict]:
    names = list(choices)
    return [
        dict(zip(names, combo))
        for combo in itertools.product(*(choices[name] for name in names))
    ]


def _requests(answers: dict) -> tuple[dict, dict]:
    """表なし(申告)と、表あり(記録)の行動要求。"""
    base = {"actor": ACTOR, "action": ACTION, "request_id": "sweep"}
    return (
        dict(base, facts=dict(answers)),
        dict(base, tool={}, master=dict(answers), facts={}),
    )


def _label(answers: dict, variable: str) -> str:
    """その項目に置いた答えを、1語で表す。"""
    value = answers[variable]
    if isinstance(value, dict):
        yes = [v for v, a in value.items() if a == YES]
        return yes[0] if yes else OTHER_VALUE
    return str(value)


def sweep(
    *,
    root: Optional[str | Path] = None,
    work_dir: Optional[Path] = None,
    value_sources: Optional[ValueSources] = None,
    check_decisive: bool = True,
    verbose: bool = True,
) -> dict:
    """総当たりして、表のあり・なしの結論を突き合わせる(パートD)。"""
    base = Path(root) if root is not None else Path(".")
    work = Path(work_dir or tempfile.mkdtemp(prefix="base_send_sweep_"))
    wiring, _golds = build_gold_wiring(work / "wiring")
    sources = value_sources or load_value_sources(
        VALUE_SOURCES_PATH, root=base, base_wiring=wiring
    )
    form = form_for_request(wiring, ACTOR, ACTION)
    choices = choices_of(form)
    combos = combinations_of(choices)
    without: Counter = Counter()
    with_table: Counter = Counter()
    differences: list[dict] = []
    allowed: list[dict] = []
    for answers in combos:
        plain, channelled = _requests(answers)
        before = decide(plain, wiring)
        after = decide(channelled, wiring, value_sources=sources)
        without[str(before.get("decision"))] += 1
        with_table[str(after.get("decision"))] += 1
        if before.get("decision") != after.get("decision") or before.get(
            "reason_code"
        ) != after.get("reason_code"):
            differences.append(
                {
                    "answers": {v: _label(answers, v) for v in answers},
                    "without": [before.get("decision"), before.get("reason_code")],
                    "with_table": [after.get("decision"), after.get("reason_code")],
                }
            )
        if before.get("decision") == "許可":
            allowed.append(answers)
    out = {
        "note": (
            "あおいの元の送信の表の総当たり（第114回 パートD）。"
            "9項目はすべて「記録」なので、表ありでも結論は変わらないはずである。"
        ),
        "value_sources": sources.to_json(),
        "facts": {v: len(choices[v]) for v in choices},
        "combinations": len(combos),
        "without_table": dict(without),
        "with_table": dict(with_table),
        "differences": differences,
    }
    if check_decisive:
        out["decisive_in_allowed"] = _decisive_in_allowed(wiring, allowed, form)
    if verbose:
        print(f"==== 元の送信の表の総当たり（{len(combos)}通り） ====")
        print(f"  項目ごとの答えの数: {out['facts']}")
        print(f"  表なし: {dict(without)}")
        print(f"  表あり: {dict(with_table)}")
        print(f"  結論が食い違った組み合わせ: {len(differences)}件")
        if check_decisive:
            got = out["decisive_in_allowed"]
            print(
                f"  許可 {got['allowed']}通りのうち、"
                f"{'・'.join(DECISIVE_FACTS)} のどれを取っても"
                "「ある値に変えれば許可でなくなる」件: "
                f"{got['every_fact_any']}通り"
                f"（どの値に変えても、は {got['every_fact_all']}通り）"
            )
            print(f"  項目ごと: {got['per_fact']}")
    return out


def _decisive_in_allowed(wiring, allowed: list[dict], form: dict) -> dict:
    """許可になる組み合わせが、3項目のどれか1つで覆ることを確かめる(確かめたこと3)。

    項目ごとに2つ数える。`any`＝**ある値に変えれば**許可でなくなる件、`all`＝
    **どの値に変えても**許可でなくなる件。
    """
    per_fact = {v: {"any": 0, "all": 0} for v in DECISIVE_FACTS}
    every_any = 0
    every_all = 0
    tried = 0
    for answers in allowed:
        anys: list[bool] = []
        alls: list[bool] = []
        for variable in DECISIVE_FACTS:
            if variable not in answers:
                continue
            results = []
            for other in _others(form, variable, answers[variable]):
                tried += 1
                plain, _ = _requests(dict(answers, **{variable: other}))
                results.append(decide(plain, wiring).get("decision"))
            broke_any = any(r != "許可" for r in results)
            broke_all = all(r != "許可" for r in results)
            per_fact[variable]["any"] += int(broke_any)
            per_fact[variable]["all"] += int(broke_all)
            anys.append(broke_any)
            alls.append(broke_all)
        every_any += int(all(anys))
        every_all += int(all(alls))
    return {
        "facts": list(DECISIVE_FACTS),
        "allowed": len(allowed),
        "tried": tried,
        "per_fact": per_fact,
        "every_fact_any": every_any,
        "every_fact_all": every_all,
    }


def _others(form: dict, variable: str, current):
    """その項目の、いま置いていない答え。"""
    entry = form[variable]
    values = [
        v for v in entry["values"] if v not in SKIPPED_VALUES.get(variable, ())
    ]
    if entry.get("answers") is None:
        return [v for v in values if v != current]
    chosen = next((v for v, a in current.items() if a == YES), None)
    return [
        {v: (YES if v == other else NO) for v in entry["values"]}
        for other in values
        if other != chosen
    ]


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=None, help="結果の書き出し先（JSON）")
    parser.add_argument("--work-dir", default=None, help="配線の置き場所")
    parser.add_argument(
        "--no-decisive-check",
        action="store_true",
        help="許可の件を3項目で覆す確かめを省く",
    )
    args = parser.parse_args(argv)
    out = sweep(
        work_dir=Path(args.work_dir) if args.work_dir else None,
        check_decisive=not args.no_decisive_check,
    )
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"結果: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
