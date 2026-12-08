# aoi_doc2dmn 引き継ぎ資料（第62回）

**作成日**: 2026年12月8日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第61回の報告（`HANDOFF_20261207_round61_to_web.md`）への回答。保留用の候補20件の正解を作ったところ、**評価に入れられるのは6件だけ**だった（2案とも同じ6件）。外れた14件は、エスカレーション基準9件（「〜する場合は、システム管理者の許可を得る」）と、出来事をきっかけにする手続き的な義務5件（請求・申出・採用・退職）である。

この回は、**承認済みの6件の正解をファイルにし、保留用の候補を足す。**保留評価は流さない。足した候補の正解は、web Claude が2案を作り、Kazuhiro さんが承認してから次の回で渡す。

## Kazuhiro さんの判断（2026年12月8日）

| # | 判断 |
|---|---|
| 第61回 要判断1 | (A)：保留用の Action と facts の正解は、web Claude が一緒に2案作る |
| 第61回 Q1〜Q3 | はい：評価の順を 18→20→19 にする／正解ファイルは `fact_gold_holdout_v1.json`、出発点は別ファイルを指す／凍結コミットは正解ファイルを足したときに決め、流す直前で止まる（S2） |
| 正解の承認 | **候補20件の正解（評価に入れる6件・外す14件）を推奨どおり承認**（付録） |
| 保留用の件数 | **候補を足し、評価に入れる件を15件前後にしてから流す**（6件では、すり抜け0件がたまたまかどうかを見分けられない） |

第61回の既定採用は、そのまま採用。

## 守ること（毎回）

- **運用メモ（`docs/design/aoi_doc2dmn_operating_rules.md`）4章の止まる条件に従う。**この回で当たりうるのは次の2つ。
  - **S1**：付録の正解に誤りがあると思われる件、または付録のとおりに書けない件が見つかった。自分では直さず報告して止まる。
  - **S4**：確定済みの D・P 番号と食い違う実装が必要になった。黙って変えず、要判断として報告して止まる。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。**超えたら報告して止まる。
- **保留用は流さない。LLM も回さない**（オラクルでの確認だけ）。足した候補の正解は作らない。
- **報告は `HANDOFF_20261208_round63_to_web.md` に書き、コミットして push する。**冒頭は次の3行の形式にする（運用メモ 5章）。本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧の順に並べる。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

---

## パートA：承認済みの6件を正解ファイルにする

1. `testdata/fact_gold/fact_gold_holdout_v1.json` を作る。`_meta.split: "holdout"`、`_meta.ledger_seed_file: "docs/eval/fact_holdout_start_ledger_v017.json"`、`_meta.status: "partial"`（候補を足した分の正解が入るまで）。
2. 付録の JSON から、`include: true` の6件を、評価の順（候補20件を 18→20→19 に入れ替えた順のうち、評価に入れる件だけ）で並べる。Action（`expected.surface`・`normalized`・`is_new`・`core_verb`・`kind`・`parent`・定義）と facts は付録のとおりに写す。`review: {approved_by: "Kazuhiro", reviewed_at: "2026-12-08"}`。
3. 外す14件は `_meta.excluded` に、id・軸1・軸2・理由を書く。
4. 新しい Action（接続・支払・控除）は、正解の中で `is_new: true` とし、教師ありの評価では各件の後で行為の台帳に足す。「接続」は第1要素の保留用の正解（`action_gold_holdout_v2`）で承認済みの名前・定義と同じであることを確かめ、違えば報告する。
5. テスト：逐語、出発点の読み込み、承認の欄。オラクルで 6件の上限と取りこぼしの一覧を出す。

**完了の条件**：テストが通り、オラクルの結果が報告にある。

## パートB：保留用の候補を足す

**目的**：評価に入れられる件を、6件から15件前後に増やす。

1. 元の2文書から、これまでの候補（round3・round4・round5）と重ならない条文を**15件**抜き出し、`testdata/candidates/candidates_round6.json` に置く。
2. **次の条文は抜き出さない**（今回の外れ方を繰り返さないため）。
   - 規範の中心が、誰かの許可・承認を得ることである条文（「〜する場合は、〇〇の許可を得る」「〜には承認が必要」）＝エスカレーション基準。
   - 出来事や時点をきっかけに、何かをする義務（「請求があったとき」「申出があったとき」「採用するとき」「退職した場合」「〜の際に」「定期的に」）＝手続き的。
   - 評価の判断の語だけが条件の条文（D51）、「／」の選択肢が残る条文（D72）。
3. **優先して選ぶ条文**：禁止・許可・方法の制限が、その時点の状態で決まるもの（「〜を〜してはならない」「〜は〜で行う」「〜しない」）。そのうえで、**既存の行為（使用・保存・送信・操作・共有・放置・立入り・労働指示）の条文を半分以上**にする（既存の列の再利用を測るため）。同じ話題の条文が2〜3件ずつ続くようにする。
4. 1件ずつ、上の2の型に当たらない理由を一言 note に書く。前段は流さない。正解の案も付けない。
5. 単体テスト（件数・id の重複なし・逐語・既存の候補と重ならない）を足す。

**完了の条件**：15件のファイルとテスト。報告に、行為の見込みの内訳（既存／新規）と話題の内訳を書く。

## パートC：記録

1. 運用メモ 7章に、この回の判断と既定採用を足す（claude.ai プロジェクトの運用メモには記録済み）。
2. README に、保留用の候補を足していることを書く。

---

## 付録：保留用候補20件の正解（Kazuhiro さん承認、2026年12月8日）

作り方：運用メモ 3章（案A＝web Claude（Opus）、案B＝サブエージェント（Sonnet））。評価に入れる件・外す件は2案で一致した。facts の食い違い3件のうち、案B を2件（8番の対象と管理の列の展開、18・20番の支払の対象）、案A を1件（6番の保存先は既存の `storage_medium` に足す）採った。

| 順 | 条文 | Action | facts |
|---|---|---|---|
| 3 | セキュリティポリシーを公表していないサービスの利用は禁止する。 | 使用（既存）／surface「セキュリティポリシーを公表していないサービスの利用」／中心の動詞「利用」 | usage_target（既存・対象）に［サービス］を足す／service_security_policy_publication（新規・状態）［公表していない］ |
| 6 | パスワードをブラウザに保存しない。 | 保存（既存）／「パスワードをブラウザに保存」／「保存」 | storage_target（新規・対象）［パスワード］／storage_medium（既存・状況）に［ブラウザ］を足す |
| 8 | 当社が管理するパソコン及びサーバー以外の機器を社内LANに接続することを禁止する。 | 接続（新規・具体・親なし）／「当社が管理するパソコン及びサーバー以外の機器を社内LANに接続」／「接続」 | connect_target（新規・対象）［機器］／device_management（新規・主体の属性）［当社が管理するパソコン・当社が管理するサーバー］（その他＝それ以外の機器）／connect_destination（新規・状況）［社内LAN］ |
| 18 | 年次有給休暇の期間は、所定労働時間労働したときに支払われる通常の賃金を支払う。 | 支払（新規・具体・親なし）／「通常の賃金を支払う」／「支払」 | payment_item（新規・対象）［賃金］／payment_amount（新規・状況）［所定労働時間労働したときに支払われる通常の賃金］／payment_period_type（新規・状況）［年次有給休暇の期間］ |
| 20 | 賃金は、労働者に対し、通貨で直接その全額を支払う。 | 支払（18番で足したもの）／「通貨で直接その全額を支払う」／「支払」 | payment_item（既存）［賃金］／payment_recipient（新規）［労働者］／payment_currency_form（新規）［通貨］／payment_directness（新規）［直接］／payment_amount（既存）に［全額］を足す |
| 19 | 欠勤、遅刻、早退及び私用外出については、基本給から当該日数又は時間分の賃金を控除する。 | 控除（新規・具体・親なし）／「基本給から当該日数又は時間分の賃金を控除」／「控除」 | deduction_target（新規・対象）［賃金］／deduction_source（新規）［基本給］／deduction_amount（新規）［当該日数又は時間分］／absence_type（新規・状態）［欠勤・遅刻・早退・私用外出］ |

外す14件：1・2・4・5・7・9・10・11・12 番はエスカレーション基準×宣言的（主の規範が許可の取得）、13・14・15・16・17 番はハード制約×手続き的（請求・申出・採用・退職をきっかけにする）。

正解の値・根拠の語句・定義などは、次の JSON が正本である（20件すべて。評価に入れない件は `include: false`）。

```json
[
 {
  "id": "ipa_secguide_v4_7_1_service_use",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可を得ることが主規範"
 },
 {
  "id": "ipa_secguide_v4_7_1_storage_save",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可を得ることが主規範"
 },
 {
  "id": "ipa_secguide_v4_7_1_policy_unpublished",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "使用",
   "is_new": false,
   "kind": null,
   "parent": null,
   "definition": null,
   "surface": "セキュリティポリシーを公表していないサービスの利用",
   "core_verb": "利用"
  },
  "facts": [
   {
    "variable": "usage_target",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "サービス",
      "quote": "サービス",
      "is_addition": true
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "service_security_policy_publication",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "公表していない",
      "quote": "公表していない",
      "is_addition": true
     }
    ],
    "other_value_note": "セキュリティポリシーを公表している、または不明な場合"
   }
  ],
  "not_modeled": [],
  "note": "利用=使用。サービスのポリシー公表状態が条件"
 },
 {
  "id": "ipa_secguide_v4_6_2_2_software_use",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "ipa_secguide_v4_6_2_2_app_use",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "ipa_secguide_v4_2_2_password_browser",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "保存",
   "is_new": false,
   "kind": null,
   "parent": null,
   "definition": null,
   "surface": "パスワードをブラウザに保存",
   "core_verb": "保存"
  },
  "facts": [
   {
    "variable": "storage_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "パスワード",
      "quote": "パスワード",
      "is_addition": true
     }
    ],
    "other_value_note": "パスワード以外の保存対象"
   },
   {
    "variable": "storage_medium",
    "status": "existing",
    "kind": "状況",
    "values": [
     {
      "value": "ブラウザ",
      "quote": "ブラウザ",
      "is_addition": true
     }
    ],
    "other_value_note": null
   }
  ],
  "not_modeled": [],
  "note": "パスワードのブラウザ保存禁止（保存先は既存の storage_medium（保存の列）に足す。案A を採用）"
 },
 {
  "id": "ipa_secguide_v4_2_2_password_browser_exception",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "例外として許可取得を求める"
 },
 {
  "id": "ipa_secguide_v4_2_1_4_4_lan_connect",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "接続",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "機器を通信ネットワークにつなぐこと。",
   "surface": "当社が管理するパソコン及びサーバー以外の機器を社内LANに接続",
   "core_verb": "接続"
  },
  "facts": [
   {
    "variable": "connect_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "機器",
      "quote": "機器",
      "is_addition": true
     }
    ],
    "other_value_note": "機器以外の接続対象"
   },
   {
    "variable": "device_management",
    "status": "new",
    "kind": "主体の属性",
    "values": [
     {
      "value": "当社が管理するパソコン",
      "quote": "当社が管理するパソコン及びサーバー",
      "is_addition": true
     },
     {
      "value": "当社が管理するサーバー",
      "quote": "当社が管理するパソコン及びサーバー",
      "is_addition": true
     }
    ],
    "other_value_note": "当社が管理するパソコン・サーバー以外の機器"
   },
   {
    "variable": "connect_destination",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "社内LAN",
      "quote": "社内LAN",
      "is_addition": true
     }
    ],
    "other_value_note": "社内LAN以外の接続先"
   }
  ],
  "not_modeled": [],
  "note": "以外の機器の接続禁止"
 },
 {
  "id": "ipa_secguide_v4_2_3_4_carry_in",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "ipa_secguide_v4_3_2_2_software_install",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "ipa_secguide_v4_3_2_3_network_install",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "ipa_secguide_v4_3_4_cloud_install",
  "axis1": "エスカレーション基準",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "主規範が許可取得",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "許可取得が主規範"
 },
 {
  "id": "mhlw_r7dec_art25_1",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "請求を契機とする",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "請求があったときに休業させる"
 },
 {
  "id": "mhlw_r7dec_art26_1",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "申出を契機とする",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "申出があったときに認める"
 },
 {
  "id": "mhlw_r7dec_art27_1",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "請求を契機とする",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "請求があったときに与える"
 },
 {
  "id": "mhlw_r7dec_art6",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "採用時というイベント契機",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "採用するときに交付"
 },
 {
  "id": "mhlw_r7dec_art52_2",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "退職・請求を契機とする",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "退職・請求後に交付"
 },
 {
  "id": "mhlw_r7dec_art43_1",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "支払",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "金銭を相手に渡すこと。",
   "surface": "通常の賃金を支払う",
   "core_verb": "支払"
  },
  "facts": [
   {
    "variable": "payment_item",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "賃金",
      "quote": "賃金",
      "is_addition": true
     }
    ],
    "other_value_note": "賃金以外の支払対象"
   },
   {
    "variable": "payment_amount",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "所定労働時間労働したときに支払われる通常の賃金",
      "quote": "所定労働時間労働したときに支払われる通常の賃金",
      "is_addition": true
     }
    ],
    "other_value_note": "左記以外の金額"
   },
   {
    "variable": "payment_period_type",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "年次有給休暇の期間",
      "quote": "年次有給休暇の期間",
      "is_addition": true
     }
    ],
    "other_value_note": "年次有給休暇の期間以外"
   }
  ],
  "not_modeled": [],
  "note": "年休期間の賃金支払"
 },
 {
  "id": "mhlw_r7dec_art47_1",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "支払",
   "is_new": false,
   "kind": null,
   "parent": null,
   "definition": null,
   "surface": "通貨で直接その全額を支払う",
   "core_verb": "支払"
  },
  "facts": [
   {
    "variable": "payment_item",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "賃金",
      "quote": "賃金",
      "is_addition": false
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "payment_recipient",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "労働者",
      "quote": "労働者",
      "is_addition": true
     }
    ],
    "other_value_note": "労働者以外の支払先"
   },
   {
    "variable": "payment_currency_form",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "通貨",
      "quote": "通貨",
      "is_addition": true
     }
    ],
    "other_value_note": "通貨以外の支払手段"
   },
   {
    "variable": "payment_directness",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "直接",
      "quote": "直接",
      "is_addition": true
     }
    ],
    "other_value_note": "直接以外(代理人経由など)"
   },
   {
    "variable": "payment_amount",
    "status": "existing",
    "kind": "状況",
    "values": [
     {
      "value": "全額",
      "quote": "全額",
      "is_addition": true
     }
    ],
    "other_value_note": "全額以外"
   }
  ],
  "not_modeled": [],
  "note": "賃金支払の原則"
 },
 {
  "id": "mhlw_r7dec_art45_1",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "控除",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "支払うべき金額の一部を差し引くこと。",
   "surface": "基本給から当該日数又は時間分の賃金を控除",
   "core_verb": "控除"
  },
  "facts": [
   {
    "variable": "deduction_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "賃金",
      "quote": "賃金",
      "is_addition": true
     }
    ],
    "other_value_note": "賃金以外の控除対象"
   },
   {
    "variable": "deduction_source",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "基本給",
      "quote": "基本給",
      "is_addition": true
     }
    ],
    "other_value_note": "基本給以外からの控除"
   },
   {
    "variable": "deduction_amount",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "当該日数又は時間分",
      "quote": "当該日数又は時間分",
      "is_addition": true
     }
    ],
    "other_value_note": "当該日数又は時間分以外"
   },
   {
    "variable": "absence_type",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "欠勤",
      "quote": "欠勤",
      "is_addition": true
     },
     {
      "value": "遅刻",
      "quote": "遅刻",
      "is_addition": true
     },
     {
      "value": "早退",
      "quote": "早退",
      "is_addition": true
     },
     {
      "value": "私用外出",
      "quote": "私用外出",
      "is_addition": true
     }
    ],
    "other_value_note": "上記以外"
   }
  ],
  "not_modeled": [],
  "note": "ノーワーク・ノーペイ的控除"
 }
]```
