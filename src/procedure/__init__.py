"""業務手順書の流れを動かす部品(第128回。第127回 要判断1 (A))。

決定表(IR・登録簿)の**外**に、段の並び・期限・差し戻しをデータとして持ち、条文の判定は
既存の決定表に問う。`src/stage3_generate/`・`src/runtime/`・`src/common/` は呼ぶだけで
直さない。

- `flow_def`: 流れの定義(`testdata/procedure/leak_report_flow_v0.json`)を読む
- `tables`:   流れから問う決定表(手書きの IR 2枚)を配線ジェネレータへ通して用意する
- `deadline`: 確報の期限の日付(起算点・日数・休みの繰り下げ)
- `case_flow`: 1件の事案を進める
"""
