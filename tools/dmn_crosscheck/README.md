# DMN の突き合わせ（R6）

自作エンジン（`src/stage3_generate/dmn_engine.py`）と、**Kogito の DMN の実行部である
Drools `kie-dmn-core`** で、同じ要求の結論が一致するかを確かめる小さな道具である。

## 用意（1回だけ。Java 17 と Maven が要る）

```bash
cd tools/dmn_crosscheck
mvn -B -q compile
mvn -B -q dependency:build-classpath -Dmdep.outputFile=target/classpath.txt
```

## 流し方

```bash
.venv/bin/python3 -m src.runtime.dmn_crosscheck \
  out/runtime/runtime_scenarios_ir_gold5.json out/runtime/ir_gold5/wiring
```

`cases.json`（DMN ファイル・判定の名前・渡した値・自作エンジンの結論）を書き出し、
Java の道具に流して、`decision` と `reason_code` を突き合わせる。
