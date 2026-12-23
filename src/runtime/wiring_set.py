"""配線の束を読み込む(R1)。

前段の配線ジェネレータは、条文(IR)ごとに4点セット(DMN・バインディング設定・
ルーティング表・登録簿)を書き出す(`WiringBundle.write_all`)。実行時はそれらを
**まとめて1つの配線**として使うので、ここで読み合わせる。

- ルーティング表: すべての束の `routes` をつなぐ(actor × action で引く)
- バインディング設定: fact ごとに1つ(同じ fact が複数の束に出たら、最後に読んだ
  ものを使う。D16 の和集合と同じ考え方)
- DMN: `dmn_model` ごとに1つのモデル
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.stage3_generate.dmn_engine import DmnModel


@dataclass
class WiringSet:
    """配線の束(ルーティング表・バインディング設定・DMN モデル)。"""

    routes: list[dict] = field(default_factory=list)
    facts: dict[str, dict] = field(default_factory=dict)
    models: dict[str, object] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)

    # ---- 引き当て ----

    def routes_for(self, actor: str, action: str) -> list[dict]:
        """actor × action の行をすべて返す(D81。1つの要求に判定が複数付く)。"""
        return [
            r
            for r in self.routes
            if r.get("actor") == actor and r.get("action") == action
        ]

    def bindings_for(self, variables: list[str]) -> dict:
        """入口に渡すバインディング設定(宣言順)。"""
        return {
            "facts": [self.facts[v] for v in variables if v in self.facts],
        }

    def model_of(self, dmn_model: Optional[str]):
        model = self.models.get(dmn_model or "")
        if model is None:
            raise KeyError(f"DMN モデル {dmn_model!r} が配線にありません")
        return model

    def all_bindings(self) -> dict:
        return {"facts": list(self.facts.values())}


def load_wiring_set(
    directory: str | Path, *, model_factory=DmnModel
) -> WiringSet:
    """ディレクトリの中の4点セットをすべて読み込む(ファイル名は書き出しのまま)。

    `<名前>.dmn` / `<名前>_bindings.json` / `<名前>_routing.json` の組を探す。
    `model_factory` を差し替えると、DMN の代わりに別のエンジンを使える
    (シナリオ評価で表そのものを引くときに使う)。
    """
    base = Path(directory)
    wiring = WiringSet()
    # DMN は、ルーティング表の無いモデル(初期登録のモデルなど)も読む。継承する判定が
    # そこにあることがある(D75)
    for dmn_path in sorted(base.glob("*.dmn")):
        wiring.models[dmn_path.stem] = model_factory(str(dmn_path))
    for routing_path in sorted(base.glob("*_routing.json")):
        name = routing_path.name[: -len("_routing.json")]
        payload = json.loads(routing_path.read_text(encoding="utf-8"))
        for route in payload.get("routes", []):
            wiring.routes.append(route)
        bindings_path = base / f"{name}_bindings.json"
        if bindings_path.exists():
            bindings = json.loads(bindings_path.read_text(encoding="utf-8"))
            for fact in bindings.get("facts", []):
                wiring.facts[fact["variable"]] = fact
        wiring.sources.append(name)
    # ルーティング表が名前で指す dmn_model が、読み込んだモデルの名前と合うことを
    # 確かめる(合わないと実行時に引けない)
    missing = sorted(
        {
            r.get("dmn_model")
            for r in wiring.routes
            if r.get("dmn_model") not in wiring.models
        }
        | {
            d.get("dmn_model")
            for r in wiring.routes
            for d in r.get("inherited_decisions", [])
            if d.get("dmn_model") not in wiring.models
        }
    )
    if missing:
        raise FileNotFoundError(
            f"ルーティング表が指す DMN モデル {missing} が {base} にありません。"
        )
    return wiring
