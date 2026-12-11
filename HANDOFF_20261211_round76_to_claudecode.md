# aoi_doc2dmn 引き継ぎ資料（第76回）

**作成日**: 2026年12月11日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第75回報告（`HANDOFF_20261211_round75_to_web.md`）への回答と、第3要素の保留用の正解の引き渡しである。**この回は保留評価の準備までで、流す直前で止まる（S2）。**

### Kazuhiro さんの判断（2026年12月11日）

| 項目 | 判断 | 中身 |
|---|---|---|
| 要判断1 | (A) | 14b の呼び出しをやめるかは、保留評価の結果を見て決める |
| 要判断2 | (A) | **第3要素の保留用13件の行の正解を承認**（評価に入れる12件・外す1件＝6番の控除。許可規定）。正解は付録2 |
| Q1〜Q3 | はい | 値を落とす形が要る件は正解を作らずに止める（今回0件）／語の手がかりは条文本文だけ／表せるかは正解を作る側が判断する（12件すべて表せる） |
| 既定採用 K130〜K135 | 採用 | — |

正解の作り方：案A＝web Claude、案B＝サブエージェント（Claude Sonnet、ヒントなし）。外すかどうか 13/13、3つの答え 12/12 で一致。無作為の精読の乱数の種は 20261211（2・3・9番）。精読資料は claude.ai プロジェクト `claude/aoi_doc2dmn_row_gold_holdout13_review.md`。

### web Claude からの指摘（第75回報告の読み方）

報告の「語の手がかりが 14b の実力（2/5件）を上回った」は、「答えが読めて外れた件」だけで数えた比べ方である。**人に回したかどうか**で比べると、14b は 5/5（典型での誤り 8/20）、語の手がかりは 4/5（誤り 2/20）で、「漏れの無い LLM」と「漏れ1件・負担の少ない語の規則」の比べ合いである。保留評価では、どちらの数え方も並べて出すこと。

## 作業

### パートA：保留用の正解ファイルを作る

**目的**：保留評価の正解を置く。

**やること**
1. `testdata/row_gold/row_gold_holdout_v1.json` を作る。列と値は `row_holdout_candidates_v1.json`（facts は承認済み）、3つの答えは**付録2 の JSON をそのまま**入れる。6番は `exclude: true` と理由を残し、評価から外す。`_meta` に承認（Kazuhiro、2026-12-11）、`split: holdout`、典型でない件（3・4・5・7・8・9・10・11・12番）を記録する。
2. 確かめ（LLM なし）：答えの値が列の値（＋「その他」）にある／禁止の側の値の落としが無い（P47 再改訂）／答えから組んだ表が自分自身と完全一致する／すべての組み合わせが禁止になる表が無い。**典型でない件の判定（K126）が上の9件と一致する**ことも確かめる。

**完了の条件**：確かめがすべて通る。通らない件があれば、正解を直さずに止まって報告する（S1）。

### パートB：併用の見分けを参考指標に足す

**目的**：保留評価で、14b・語の手がかり・併用の3つを同じ表で比べられるようにする（11.9節）。

**やること**
1. 集計に「併用」（14b の row_rule_deviation が立つ、または語の手がかりが「典型でない」と言う）を足す。ゲートにはしない。
2. 3つそれぞれについて、**見分けの漏れ**（典型でない件で見分けが立たない件）、**典型の件で誤って拾った件**、拾った件を出す。14b は「人に回った」と「答えが読めて外れた」（K127・K135）の両方の数え方を出す。
3. 開発用25件で、規則だけの版・正解の答えの版・第72回の 14b の答え（`--recount`）に当てて表を出す（LLM は回さない）。

**完了の条件**：単体テスト（併用がどちらか一方で立つこと）。開発用の表が出る。

### パートC：保留評価の準備をして、流す直前で止まる（S2）

**目的**：保留評価を1回だけ、凍結したコードで流せるようにする。

**やること**
1. パートA・B を入れたコミットを**凍結コミット**とし、その ID を報告する。
2. 流す前の確認項目を書き出す（第65回と同じ形）：凍結コミット／流すもの（規則だけの版・正解の答えの版・14b を1回。k=1、temperature 0.0、プロンプトは第70回のまま）／入力（`row_gold_holdout_v1.json` の12件。6番は外す）／出力の置き場所／合格の条件（P52）と並べて記録する指標（11.9節）／所要の見込み／流したあと結果を見て直さないこと（P20）。
3. **規則だけの版・正解の答えの版も、保留用には流さない**（LLM を使わなくても、結果を見ると保留評価にならない）。パートA の確かめは、表を自分自身と比べるだけにとどめる。

**完了の条件**：確認項目を報告に書き、**保留評価は流さずに止まる**。Kazuhiro さんの「はい」で、次の回に流す。

### パートD：設計書と記録

1. `docs/design/aoi_doc2dmn_frontstage_design.md` を v0.22 にする（付録1 をそのまま当てる）。
2. `docs/design/aoi_doc2dmn_operating_rules.md` の 7章に付録3 の行と、この回の既定採用を足す。
3. README の第3要素の節を直す。

## この HANDOFF でしないこと

- **保留評価は流さない**（S2）。保留用12件に、規則だけの版・正解の答えの版・14b・語の手がかりのどれも流さない。
- 正解（付録2）は直さない。プロンプトは直さない（K119）。本番のモデル（P11）は変えない。

## 守ること

- 運用メモ 4章の止まる条件に従う。この回で当たるのは **S2**（パートC の終わりで必ず止まる）。ほかに当たりうるのは **S1**（パートA）、**S4**。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。超えたら報告して止まる。**
- 報告は `HANDOFF_20261211_round77_to_web.md`（番号は空いている最小のもの）に書き、冒頭は次の3行にする。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧、の順に並べる。

---

## 付録1：前段設計書 v0.22 の変更点（リポジトリ版にそのまま当てる）

**版の表**：`v0.21（ToBe 設計）` → `v0.22（ToBe 設計）`

**冒頭の注記**：`v0.8〜v0.21 は Markdown 版だけ` → `v0.8〜v0.22 は Markdown 版だけ`

**改訂日の末尾に足す**：

> ／12月11日 v0.22（第3要素の保留用の正解を承認し、保留評価の読み方を決めた。11.9節）

**11章の末尾に足す**：

> ## 11.9 第3要素の保留評価の準備（v0.22 で追加）
>
> 2026年12月11日、Kazuhiro さんが第75回報告の判断を決めた：要判断1は (A)（14b の呼び出しをやめるかは、保留評価の結果を見て決める）、要判断2は (A)（保留用13件の行の正解を承認。評価に入れる12件、外す1件＝6番の控除（許可規定））、Q1〜Q3 ははい。
>
> **保留用**：事実の抽出の保留用13件（facts は承認済み、第3要素では未使用）。評価に入れる12件のうち、典型の形は3件、典型でない形は9件（行を分ける4件を含む）。2案は外すかどうか 13/13、3つの答え 12/12 で一致した。
>
> **読み方（流す前に決める）**：合格の条件は P52（穴があるのに疑いのゲートが立たない表0件）。並べて記録するのは、規則だけの版、14b、語の手がかり、語の手がかりと 14b の併用（どちらかが「典型でない」と言えば人に回す）の4つで、見分けの漏れ（典型でない件でゲートも見分けも立たない件）と、典型の件で誤って回した件を数える。14b の呼び出しをやめるかは、結果を見て Kazuhiro さんが決める（材料の目安：LLM を使わない版が保留用で見分けの漏れ0件か）。

## 付録2：第3要素の保留用13件の行の正解（承認済み。order は fact_gold_holdout_v1 の順）

```json
[
 {
  "order": 1,
  "gold_id": "ipa_secguide_v4_7_1_policy_unpublished",
  "exclude": false,
  "answers": {
   "columns": {
    "usage_target": "forbidden",
    "service_security_policy_publication": "forbidden"
   },
   "rows": [
    {
     "usage_target": [
      "サービス"
     ],
     "service_security_policy_publication": [
      "公表していない"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形"
  }
 },
 {
  "order": 2,
  "gold_id": "ipa_secguide_v4_2_2_password_browser",
  "exclude": false,
  "answers": {
   "columns": {
    "storage_target": "forbidden",
    "storage_medium": "forbidden"
   },
   "rows": [
    {
     "storage_target": [
      "パスワード"
     ],
     "storage_medium": [
      "ブラウザ"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形"
  }
 },
 {
  "order": 3,
  "gold_id": "ipa_secguide_v4_2_1_4_4_lan_connect",
  "exclude": false,
  "answers": {
   "columns": {
    "connect_target": "forbidden",
    "device_management": "required",
    "connect_destination": "forbidden"
   },
   "rows": [
    {
     "connect_target": [
      "機器"
     ],
     "device_management": [
      "当社が管理するパソコン",
      "当社が管理するサーバー"
     ],
     "connect_destination": [
      "社内LAN"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "当社が管理するパソコン・サーバーでない機器を社内LANにつなぐことを禁止。device_management は必要な側"
  }
 },
 {
  "order": 4,
  "gold_id": "mhlw_r7dec_art43_1",
  "exclude": false,
  "answers": {
   "columns": {
    "payment_item": "forbidden",
    "payment_amount": "required",
    "payment_period_type": "forbidden"
   },
   "rows": [
    {
     "payment_item": [
      "賃金"
     ],
     "payment_amount": [
      "所定労働時間労働したときに支払われる通常の賃金"
     ],
     "payment_period_type": [
      "年次有給休暇の期間"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "年次有給休暇の期間の賃金を、通常の賃金以外の額で支払うことを禁止"
  }
 },
 {
  "order": 5,
  "gold_id": "mhlw_r7dec_art47_1",
  "exclude": false,
  "answers": {
   "columns": {
    "payment_item": "forbidden",
    "payment_recipient": "required",
    "payment_currency_form": "required",
    "payment_directness": "required",
    "payment_amount": "required"
   },
   "rows": [
    {
     "payment_item": [
      "賃金"
     ],
     "payment_recipient": [
      "労働者"
     ]
    },
    {
     "payment_item": [
      "賃金"
     ],
     "payment_currency_form": [
      "通貨"
     ]
    },
    {
     "payment_item": [
      "賃金"
     ],
     "payment_directness": [
      "直接"
     ]
    },
    {
     "payment_item": [
      "賃金"
     ],
     "payment_amount": [
      "全額"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "賃金の支払いは、労働者に・通貨で・直接・全額の4つを別々に満たす必要があり、どれか1つでも欠ければ禁止。違反ごとに行を分ける"
  }
 },
 {
  "order": 6,
  "gold_id": "mhlw_r7dec_art45_1",
  "exclude": true,
  "exclude_reason": "許可規定：欠勤等のときに控除してよいことを定めており、控除という行為の禁止・必要条件を定めていない（外す条件の1つ目）"
 },
 {
  "order": 7,
  "gold_id": "ipa_secguide_v4_5_6_mobile_lock",
  "exclude": false,
  "answers": {
   "columns": {
    "storage_medium": "forbidden",
    "security_lock_status": "required"
   },
   "rows": [
    {
     "storage_medium": [
      "スマートフォン",
      "タブレット"
     ],
     "security_lock_status": [
      "設定する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "スマートフォン・タブレットに保存して持ち出すとき、セキュリティロックを設定していなければ禁止"
  }
 },
 {
  "order": 8,
  "gold_id": "ipa_secguide_v4_5_6_media_erase",
  "exclude": false,
  "answers": {
   "columns": {
    "storage_medium": "forbidden",
    "unneeded_data_erasure": "required",
    "encryption_status": "required"
   },
   "rows": [
    {
     "storage_medium": [
      "電子媒体"
     ],
     "unneeded_data_erasure": [
      "完全消去専用ツールで消去する"
     ]
    },
    {
     "storage_medium": [
      "電子媒体"
     ],
     "encryption_status": [
      "暗号化する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "電子媒体に保存して持ち出すとき、不要データの完全消去と暗号化は別々に必要。どちらか一方でも欠ければ禁止なので2行"
  }
 },
 {
  "order": 9,
  "gold_id": "ipa_secguide_v4_6_2_2_usb_encrypt",
  "exclude": false,
  "answers": {
   "columns": {
    "information_classification": "forbidden",
    "has_pii": "forbidden",
    "encryption_status": "required"
   },
   "rows": [
    {
     "information_classification": [
      "重要情報"
     ],
     "encryption_status": [
      "暗号化する"
     ]
    },
    {
     "has_pii": [
      "含む"
     ],
     "encryption_status": [
      "暗号化する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "重要情報「または」個人情報なので、2つの列は OR。それぞれ暗号化していなければ禁止。列ごとに行を分ける"
  }
 },
 {
  "order": 10,
  "gold_id": "ipa_secguide_v4_6_8_device_auth",
  "exclude": false,
  "answers": {
   "columns": {
    "information_classification": "forbidden",
    "access_target": "forbidden",
    "access_method": "forbidden",
    "authentication_method": "required"
   },
   "rows": [
    {
     "information_classification": [
      "社外秘",
      "極秘"
     ],
     "access_target": [
      "情報システム"
     ],
     "access_method": [
      "ネットワーク接続"
     ],
     "authentication_method": [
      "端末の識別による認証"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "社外秘・極秘を扱う情報システムにネットワーク接続でアクセスするとき、端末の識別による認証でなければ禁止"
  }
 },
 {
  "order": 11,
  "gold_id": "ipa_secguide_v4_6_9_timeout",
  "exclude": false,
  "answers": {
   "columns": {
    "information_classification": "forbidden",
    "installation_target": "forbidden",
    "installation_place": "forbidden",
    "timeout_function_use": "required"
   },
   "rows": [
    {
     "information_classification": [
      "社外秘",
      "極秘"
     ],
     "installation_target": [
      "端末",
      "情報機器"
     ],
     "installation_place": [
      "アカウントを付与していない者が接触可能な場所"
     ],
     "timeout_function_use": [
      "利用する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "社外秘・極秘を扱う端末・情報機器を、アカウントの無い者が触れる場所に置くとき、タイムアウト等を利用しなければ禁止"
  }
 },
 {
  "order": 12,
  "gold_id": "ipa_secguide_v4_2_4_bulk_mail",
  "exclude": false,
  "answers": {
   "columns": {
    "send_target": "forbidden",
    "to_address": "required",
    "bcc_specification": "required"
   },
   "rows": [
    {
     "send_target": [
      "同報メール"
     ],
     "to_address": [
      "自分自身のアドレス"
     ]
    },
    {
     "send_target": [
      "同報メール"
     ],
     "bcc_specification": [
      "BCCで複数相手のアドレスを指定する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "同報メールを送るとき、TO を自分自身にすることと BCC で指定することは別々に必要。どちらか一方でも欠ければ禁止なので2行"
  }
 },
 {
  "order": 13,
  "gold_id": "ipa_secguide_v4_6_2_2_nonstandard_app",
  "exclude": false,
  "answers": {
   "columns": {
    "install_target": "forbidden",
    "standard_status": "forbidden"
   },
   "rows": [
    {
     "install_target": [
      "アプリ"
     ],
     "standard_status": [
      "社内標準外"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形"
  }
 }
]
```

## 付録3：運用メモ 7章に足す行

> | 2026-12-11 | Kazuhiro さんの判断（第75回報告）：要判断1は (A)（14b をやめるかは保留評価で決める）、要判断2は (A)（第3要素の保留用13件の正解を承認。評価に入れる12件・外す1件＝6番）、Q1〜Q3 ははい。K130〜K135 は採用。保留用の正解の第2案はサブエージェント（Claude Sonnet）で作り、無作為の精読の乱数の種は 20261211。前段設計書 v0.22（11.9節） | Kazuhiro さんの判断 | 確定 |
