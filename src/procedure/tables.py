"""流れから問う決定表を用意する(第128回 パートB)。

手で書いた IR 2枚(`testdata/procedure/ppc_3_5_report.json`・`ppc_3_5_duty.json`)を、
正解IR と同じ手順(型 → 封筒の検査は `run_ir_gold` 側 → 配線ジェネレータ → DMN エンジン)で
一時の登録簿に通し、名前で問えるようにする。

- **`registry/` には反映しない**(D43 と同じ持ち回り。promotion は別操作。U8)。
- `testdata/ir_gold/` には入れない(第21条などの正解 IR の評価とは混ぜない)。
- 表ごとに、その表が読む列(`required_facts`)だけを渡す。ほかの表の列に知らない値が
  あっても、この表のエスカレーションにはしないため。
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..stage3_generate.dmn_engine import DmnModel
from ..stage3_generate.ir_schema import clause_ir_from_json
from ..stage3_generate.registry import Registry, dmn_path
from ..stage3_generate.scenario_eval import evaluate_scenario
from ..stage3_generate.wiring_generator import generate_wiring_bundle

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = "registry/registry.json"
DMN_DIR = "registry/dmn"


@dataclass
class TableHandle:
    """問える決定表1枚。"""

    name: str
    gold_id: str
    decision_id: str
    model: DmnModel
    bindings: dict
    required_facts: list[str]


class DecisionTables:
    """流れから問う決定表の束。"""

    def __init__(self, handles: dict[str, TableHandle], work_dir: Path):
        self._handles = handles
        self.work_dir = work_dir

    @classmethod
    def build(
        cls,
        flow,
        *,
        root: str | Path = ROOT,
        registry_path: str | Path = REGISTRY_PATH,
        dmn_dir: str | Path = DMN_DIR,
        work_dir: str | Path | None = None,
    ) -> "DecisionTables":
        root = Path(root)
        work = Path(work_dir or tempfile.mkdtemp(prefix="procedure_"))
        work_dmn = work / "dmn"
        if not work_dmn.exists():
            source = root / dmn_dir
            if source.exists():
                shutil.copytree(source, work_dmn)
            else:  # pragma: no cover - 通常は registry/dmn がある
                work_dmn.mkdir(parents=True)
        registry = Registry.load(root / registry_path)
        handles: dict[str, TableHandle] = {}
        for name, spec in flow.決定表.items():
            gold = json.loads((root / spec["file"]).read_text(encoding="utf-8"))
            ir = clause_ir_from_json(gold["ir"])
            bundle = generate_wiring_bundle(ir, registry=registry, dmn_dir=work_dmn)
            target = dmn_path(ir.target.dmn_model, work_dmn)
            target.write_text(bundle.dmn_xml, encoding="utf-8")
            decision_id = spec["decision_id"]
            route = next(
                (
                    r
                    for r in bundle.routing_table["routes"]
                    if r["decision_id"] == decision_id
                ),
                None,
            )
            if route is None:
                raise KeyError(
                    f"{spec['file']} のルーティング表に判定 {decision_id} の行がありません"
                )
            handles[name] = TableHandle(
                name=name,
                gold_id=gold["gold_id"],
                decision_id=decision_id,
                model=DmnModel(str(target)),
                bindings=bundle.bindings,
                required_facts=list(route["required_facts"]),
            )
            registry = Registry.from_json(bundle.registry)
        return cls(handles, work)

    def names(self) -> list[str]:
        return list(self._handles)

    def handle(self, name: str) -> TableHandle:
        return self._handles[name]

    def ask(self, name: str, facts: dict) -> dict:
        """表1枚に問う。その表が読む列だけを渡す。"""
        handle = self._handles[name]
        wanted = {k: v for k, v in facts.items() if k in handle.required_facts}
        return evaluate_scenario(
            handle.model,
            handle.decision_id,
            wanted,
            bindings=handle.bindings,
            required_facts=handle.required_facts,
        )
