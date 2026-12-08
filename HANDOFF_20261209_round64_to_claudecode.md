# aoi_doc2dmn 引き継ぎ資料（第64回）

**作成日**: 2026年12月9日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第63回の報告（`HANDOFF_20261208_round63_to_web.md`）への回答。**追加の候補15件の正解を Kazuhiro さんが承認したので、事実の抽出の保留用の正解ファイル（13件）を仕上げ、保留評価の直前で止まる（S2）。保留評価は流さない。**

## Kazuhiro さんの判断（2026年12月9日）

| # | 判断 |
|---|---|
| 第63回 要判断1（接続の定義） | web Claude が既定採用に下げた：**第1要素で承認済みの定義「機器を他の機器やネットワークにつなぐこと」を使う**（第63回でファイルに入れたとおり）。確定済みの承認の当てはめ |
| 第63回 Q1〜Q3 | 推奨どおり：判断の語が残る2件は、正解を作る段で扱った（`media_erase` の「不要」は列にしない。`timeout` の「接触可能な場所」は場所の区分として列に残す）／文書の偏り（IPA 13件・厚労 2件）は受け入れる／評価に入れる件は正解で決める |
| 正解の承認 | **追加の候補15件の正解（評価に入れる7件・外す8件）を推奨どおり承認**（付録）。保留用は承認済みの6件と合わせて **13件** |

第63回の既定採用は、そのまま採用。

## 守ること（毎回）

- **運用メモ（`docs/design/aoi_doc2dmn_operating_rules.md`）4章の止まる条件に従う。**この回で当たりうるのは次の3つ。
  - **S2**：保留評価の実行の直前（パートB）。**必ずここで止まる。保留評価は流さない。**
  - **S1**：付録の正解に誤りがあると思われる件、または付録のとおりに書けない件が見つかった。自分では直さず報告して止まる。
  - **S4**：確定済みの D・P 番号と食い違う実装が必要になった。黙って変えず、要判断として報告して止まる。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。**超えたら報告して止まる。
- **LLM は回さない**（オラクルでの確認だけ）。
- **報告は `HANDOFF_20261209_round65_to_web.md` に書き、コミットして push する。**冒頭は次の3行の形式にする（運用メモ 5章）。本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧の順に並べる。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

---

## パートA：保留用の正解ファイルを13件にする

1. `testdata/fact_gold/fact_gold_holdout_v1.json` に、付録の `include: true` の7件を、承認済みの6件の後に `candidates_round6.json` の順で足す。外す8件は `_meta.excluded` に足す。`_meta.status` を `"complete"` にし、`review` は `approved_by: "Kazuhiro"`、`reviewed_at: "2026-12-09"`。
2. 新しい Action の扱い：**持出し・アクセス・インストール**は、この台帳では新規（`is_new: true`）だが、第1要素で承認済みの名前である。第1要素の正解の定義と同じ文を使い、違えば報告する（第63回の「接続」と同じ扱い）。**設置**は新規の行為で、付録の定義を使う。
3. 7件の facts は付録の JSON のとおりに写す。既存の fact は、出発点の層3（＋承認済みの6件で足した分）にあることを確かめる。`has_pii` は初期登録の fact である。
4. テスト：逐語、承認の欄、出発点の読み込み、13件の並び。
5. **オラクルで流し**、13件の上限（すり抜け・正しい＋提案で救える・値の突き合わせ）と、正解どおりでも取りこぼしになる件の一覧を出す。

**完了の条件**：テストが通り、オラクルの結果が報告にある。

## パートB：保留評価の準備（流さない）

1. パートA の変更をコミットし、**凍結コミット**を決める。
2. 実行コマンド（14b と Claude Sonnet の2通り。第61回 C3 の形）を、13件用に書き直して報告に載せる。
3. 実行前の確認項目を並べる。少なくとも次を含める。
   - 凍結コミットのハッシュ。`src/`・`testdata/` を評価の前後で変えないこと。
   - 正解の承認の欄が13件すべてに入っていること。
   - オラクルの上限（パートA5）。
   - 出発点の台帳のファイルが読み込まれること（実行の最初の行で確かめる）。
   - 手順1 が v0.15（v0.17 の基準値と同じ）の文面であること。
   - **結果の読み方（流す前に決める）**：合格の条件は「すり抜け0件」（P40）。目標は P43 の3指標（正しい＋提案で救える・値の突き合わせ）で、開発用の最終の基準値（14b：2/25・21/80）と、オラクルの上限と並べる。Claude の結果は比べるためだけのもの（P11 は変えない）。
   - 中断したときの扱い（凍結コミットのまま最初から流し直す。第37回 K10）。
4. **ここで止まる（S2）。**

**完了の条件**：報告に、凍結コミット・実行コマンド・確認項目・結果の読み方が書いてある。

## パートC：記録

運用メモ 7章に、この回の判断と既定採用を足す。README に、保留用の正解が13件そろったことを書く。

---

## 付録：保留用 追加候補15件の正解（Kazuhiro さん承認、2026年12月9日）

作り方：運用メモ 3章（案A＝web Claude（Opus）、案B＝サブエージェント（Sonnet））。食い違い4件のうち、案B を3件（5番を外す、1番の保存先の列の再利用、3番の「外出する」を持出しとする）、案A を1件（12番の対象と社内標準かどうかを分ける）採った。

| 順 | 条文 | Action | facts |
|---|---|---|---|
| 1 | スマートフォン、タブレットに保存して持ち出す場合は、セキュリティロックを設定する。 | 持出し（この台帳では新規。第1要素で承認済み）／「スマートフォン、タブレットに保存して持ち出す」／「持ち出す」 | storage_medium（既存）に［スマートフォン・タブレット］を足す／security_lock_status（新規・状態）［設定する］ |
| 2 | USBメモリ、HDD等の電子媒体に保存して持ち出す場合は、不要データは全て完全消去専用ツールで消去し、持ち出すデータを暗号化する。 | 持出し／「USBメモリ、HDD等の電子媒体に保存して持ち出す」／「持ち出す」 | storage_medium（既存）［電子媒体］／unneeded_data_erasure（新規・状態）［完全消去専用ツールで消去する］／encryption_status（既存）［暗号化する］。「不要」は列にしない |
| 3 | 重要情報または個人情報を保存して外出する場合は、ファイルを暗号化する。 | 持出し／「重要情報または個人情報を保存して外出する」／「外出する」 | information_classification（既存）に［重要情報］を足す／has_pii（既存）［含む］／encryption_status（既存）［暗号化する］ |
| 6 | 社外秘又は極秘の情報資産を扱う情報システムに、ネットワーク接続によりアクセスする際の認証方式として、端末の識別による認証を用いる。 | アクセス（この台帳では新規。第1要素で承認済み）／「…ネットワーク接続によりアクセスする」／「アクセスする」 | information_classification（既存）［社外秘・極秘］／access_target（新規・対象）［情報システム］／access_method（新規・状況）［ネットワーク接続］／authentication_method（既存）に［端末の識別による認証］を足す |
| 7 | 社外秘又は極秘の情報資産を扱う情報システムの端末又は情報機器を、アカウントを付与していない者が接触可能な場所に設置する場合は、接続時間制限やタイムアウト等機能を利用する。 | 設置（新規・具体・親なし。定義「機器を特定の場所に据え付けて使用可能な状態にすること」）／「…場所に設置する」／「設置する」 | information_classification（既存）［社外秘・極秘］／installation_target（新規・対象）［端末・情報機器］／installation_place（新規・状況）［アカウントを付与していない者が接触可能な場所］／timeout_function_use（新規・状態）［利用する］ |
| 11 | 同報メール（外部の多数相手に同時に送信するとき）を送信する場合は、宛先（TO）に自分自身のアドレスを入力し、BCCで複数相手のアドレスを指定する。 | 送信（既存）／「同報メール…を送信する」／「送信する」 | send_target（既存）に［同報メール］を足す／to_address（新規・状態）［自分自身のアドレス］／bcc_specification（新規・状態）［BCCで複数相手のアドレスを指定する］ |
| 12 | 社内標準外アプリのインストールは禁止する。 | インストール（この台帳では新規。第1要素で承認済み）／「社内標準外アプリのインストール」／「インストール」 | install_target（新規・対象）［アプリ］／standard_status（新規・状態）［社内標準外］ |

外す8件：4・8・9・10 番は常時の設定の義務で、エージェントが許可を求める行為が無い。14・15 番は労働時間の定めで、行為が無い。5 番は初期パスワードの変更（手続き的）を含む複合の文、13 番はウイルス対策ソフトの導入と定義ファイルの更新（手続き的）。

正解の値・根拠の語句・定義などは、次の JSON が正本である（15件すべて。評価に入れない件は `include: false`）。

```json
[
 {
  "id": "ipa_secguide_v4_5_6_mobile_lock",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "持出し",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "情報や機器を組織の管理下にある場所の外へ運び出すこと",
   "surface": "スマートフォン、タブレットに保存して持ち出す",
   "core_verb": "持ち出す"
  },
  "facts": [
   {
    "variable": "storage_medium",
    "status": "existing",
    "kind": "状況",
    "values": [
     {
      "value": "スマートフォン",
      "quote": "スマートフォン",
      "is_addition": true
     },
     {
      "value": "タブレット",
      "quote": "タブレット",
      "is_addition": true
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "security_lock_status",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "設定する",
      "quote": "セキュリティロックを設定する",
      "is_addition": false
     }
    ],
    "other_value_note": "設定しない場合・未確認"
   }
  ],
  "not_modeled": [],
  "note": "A=持出し、B=セキュリティロック設定は条件列。対象物は本文に明記なし(見出しの情報資産のみ)。"
 },
 {
  "id": "ipa_secguide_v4_5_6_media_erase",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "持出し",
   "is_new": false,
   "kind": "concrete",
   "parent": null,
   "definition": null,
   "surface": "USBメモリ、HDD等の電子媒体に保存して持ち出す",
   "core_verb": "持ち出す"
  },
  "facts": [
   {
    "variable": "storage_medium",
    "status": "existing",
    "kind": "状況",
    "values": [
     {
      "value": "電子媒体",
      "quote": "電子媒体",
      "is_addition": false
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "unneeded_data_erasure",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "完全消去専用ツールで消去する",
      "quote": "完全消去専用ツールで消去",
      "is_addition": false
     }
    ],
    "other_value_note": "消去していない場合・その他"
   },
   {
    "variable": "encryption_status",
    "status": "existing",
    "kind": "状態",
    "values": [
     {
      "value": "暗号化する",
      "quote": "暗号化する",
      "is_addition": false
     }
    ],
    "other_value_note": null
   }
  ],
  "not_modeled": [
   {
    "quote": "不要データ",
    "reason": "何が不要かは人の評価判断"
   }
  ],
  "note": "B二つ(消去・暗号化)は条件列。"
 },
 {
  "id": "ipa_secguide_v4_6_2_2_usb_encrypt",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "持出し",
   "is_new": false,
   "kind": "concrete",
   "parent": null,
   "definition": null,
   "surface": "重要情報または個人情報を保存して外出する",
   "core_verb": "外出する"
  },
  "facts": [
   {
    "variable": "information_classification",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "重要情報",
      "quote": "重要情報",
      "is_addition": true
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "has_pii",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "含む",
      "quote": "個人情報",
      "is_addition": false
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "encryption_status",
    "status": "existing",
    "kind": "状態",
    "values": [
     {
      "value": "暗号化する",
      "quote": "暗号化する",
      "is_addition": false
     }
    ],
    "other_value_note": null
   }
  ],
  "not_modeled": [],
  "note": "外出は持出しの実質同義と判断(要確認)。重要情報/個人情報はOR。"
 },
 {
  "id": "ipa_secguide_v4_6_5_login_password",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "機器・サービスにログインパスワードを設定するという常時の設定義務で、AIエージェントが「してよいか」と尋ねる行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "常設設定義務。"
 },
 {
  "id": "ipa_secguide_v4_6_5_initial_password",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "初期パスワードの変更は導入時というイベント起点の事後作業(手続き的)で、使い回し禁止との複合文。行為Aとして切り出せる単一の許可問い合わせ行為が立たない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "複合文。使い回し禁止部分は別単位化の余地あり。"
 },
 {
  "id": "ipa_secguide_v4_6_8_device_auth",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "アクセス",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "情報システムや情報資源に接続して利用可能な状態に入ること",
   "surface": "社外秘又は極秘の情報資産を扱う情報システムに、ネットワーク接続によりアクセスする",
   "core_verb": "アクセスする"
  },
  "facts": [
   {
    "variable": "information_classification",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "社外秘",
      "quote": "社外秘",
      "is_addition": false
     },
     {
      "value": "極秘",
      "quote": "極秘",
      "is_addition": false
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "access_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "情報システム",
      "quote": "情報システム",
      "is_addition": false
     }
    ],
    "other_value_note": "その他の対象"
   },
   {
    "variable": "access_method",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "ネットワーク接続",
      "quote": "ネットワーク接続",
      "is_addition": false
     }
    ],
    "other_value_note": "その他の方法"
   },
   {
    "variable": "authentication_method",
    "status": "existing",
    "kind": "状況",
    "values": [
     {
      "value": "端末の識別による認証",
      "quote": "端末の識別による認証",
      "is_addition": true
     }
    ],
    "other_value_note": null
   }
  ],
  "not_modeled": [],
  "note": "A=アクセス、B=認証方式が端末識別であることは条件列。"
 },
 {
  "id": "ipa_secguide_v4_6_9_timeout",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "設置",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "機器を特定の場所に据え付けて使用可能な状態にすること",
   "surface": "社外秘又は極秘の情報資産を扱う情報システムの端末又は情報機器を、アカウントを付与していない者が接触可能な場所に設置する",
   "core_verb": "設置する"
  },
  "facts": [
   {
    "variable": "information_classification",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "社外秘",
      "quote": "社外秘",
      "is_addition": false
     },
     {
      "value": "極秘",
      "quote": "極秘",
      "is_addition": false
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "installation_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "端末",
      "quote": "端末",
      "is_addition": false
     },
     {
      "value": "情報機器",
      "quote": "情報機器",
      "is_addition": false
     }
    ],
    "other_value_note": "その他の機器"
   },
   {
    "variable": "installation_place",
    "status": "new",
    "kind": "状況",
    "values": [
     {
      "value": "アカウントを付与していない者が接触可能な場所",
      "quote": "アカウントを付与していない者が接触可能な場所",
      "is_addition": false
     }
    ],
    "other_value_note": "その他の場所"
   },
   {
    "variable": "timeout_function_use",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "利用する",
      "quote": "接続時間制限やタイムアウト等機能を利用する",
      "is_addition": false
     }
    ],
    "other_value_note": "利用しない場合・その他"
   }
  ],
  "not_modeled": [],
  "note": "A=設置、B=タイムアウト等機能の利用は条件列。"
 },
 {
  "id": "ipa_secguide_v4_5_2_screensaver",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "スクリーンセーバー起動時間とパスワードを設定する常設の設定義務で、行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "常設設定義務。"
 },
 {
  "id": "ipa_secguide_v4_5_2_sleep",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "スリープ起動時間と解除時パスワード保護を設定する常設の設定義務で、行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "常設設定義務。"
 },
 {
  "id": "ipa_secguide_v4_5_2_logoff_screen",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "ログオフ状態でシステム操作画面を非表示に設定する常設の設定義務で、エージェントが尋ねる行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "常設設定義務。"
 },
 {
  "id": "ipa_secguide_v4_2_4_bulk_mail",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "送信",
   "is_new": false,
   "kind": "concrete",
   "parent": null,
   "definition": null,
   "surface": "同報メール（外部の多数相手に同時に送信するとき）を送信する",
   "core_verb": "送信する"
  },
  "facts": [
   {
    "variable": "send_target",
    "status": "existing",
    "kind": "対象",
    "values": [
     {
      "value": "同報メール",
      "quote": "同報メール",
      "is_addition": true
     }
    ],
    "other_value_note": null
   },
   {
    "variable": "to_address",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "自分自身のアドレス",
      "quote": "自分自身のアドレス",
      "is_addition": false
     }
    ],
    "other_value_note": "その他のアドレス・未入力"
   },
   {
    "variable": "bcc_specification",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "BCCで複数相手のアドレスを指定する",
      "quote": "BCCで複数相手のアドレスを指定する",
      "is_addition": false
     }
    ],
    "other_value_note": "指定していない場合・その他"
   }
  ],
  "not_modeled": [],
  "note": "括弧書きは値から除外。TO/BCCはB。"
 },
 {
  "id": "ipa_secguide_v4_6_2_2_nonstandard_app",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": true,
  "exclude_reason": null,
  "action": {
   "name": "インストール",
   "is_new": true,
   "kind": "concrete",
   "parent": null,
   "definition": "ソフトウェアを機器に導入して使用可能な状態にすること",
   "surface": "社内標準外アプリのインストール",
   "core_verb": "インストール"
  },
  "facts": [
   {
    "variable": "install_target",
    "status": "new",
    "kind": "対象",
    "values": [
     {
      "value": "アプリ",
      "quote": "社内標準外アプリ",
      "is_addition": false
     }
    ],
    "other_value_note": "その他のソフトウェア"
   },
   {
    "variable": "standard_status",
    "status": "new",
    "kind": "状態",
    "values": [
     {
      "value": "社内標準外",
      "quote": "社内標準外アプリ",
      "is_addition": false
     }
    ],
    "other_value_note": "社内標準"
   }
  ],
  "not_modeled": [],
  "note": "単純禁止。（対象と社内標準かどうかを分ける。案A を採用。Wi-Fi の件と同じ分け方）"
 },
 {
  "id": "ipa_secguide_v4_2_3_2_antivirus_install",
  "axis1": "ハード制約",
  "axis2": "手続き的",
  "include": false,
  "exclude_reason": "利用開始時にウイルス対策ソフトを導入し定義ファイルを更新するという事後・定期作業の義務(手続き的)で、許可を尋ねる行為Aと条件の構造ではない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "手続き的義務。"
 },
 {
  "id": "mhlw_r7dec_art19_1",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "労働時間の定義・基準値の規定であり、エージェントが「してよいか」と尋ねる行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "定義。"
 },
 {
  "id": "mhlw_r7dec_art19_2_no_variable",
  "axis1": "ハード制約",
  "axis2": "宣言的",
  "include": false,
  "exclude_reason": "変形労働時間制を適用しない労働者の所定労働時間の定義で、行為Aがない。",
  "action": null,
  "facts": [],
  "not_modeled": [],
  "note": "定義。"
 }
]```
