# aoi_doc2dmn 引き継ぎ資料（第72回）

**作成日**: 2026年12月10日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第71回報告（`HANDOFF_20261210_round71_to_web.md`。v0.19 で 14b が正解 IR 5件で合格）への回答と、開発用20件の行の正解の引き渡しである。

### Kazuhiro さんの判断（2026年12月10日）

| 項目 | 判断 | 中身 |
|---|---|---|
| 第71回 要判断1 | (A) | `row_gold_dev_v2.json`（正解 IR 5件の3つの答え）を承認 |
| 第71回 Q1 | はい | 答えが読めずに規則だけの版に落ちた件（`answer_invalid`）は、「典型でないと見分けて人に回した件」と別に数える。見分けの成功は「正解も規則だけの版と違う件で、答えが読めたもの」 |
| 第71回 Q2 | はい | `value_subset` にゲートは足さない。**絞って落とした値を Trace に並べ、レビューで見せる**（既定にする） |
| 第71回 Q3 | はい | 14b の流しは1回で終えた判断でよい |
| 既定採用 K120〜K124 | 採用 | — |
| 行の正解 要判断1 | (A) | **開発用20件の行の正解（3つの答え）を承認**（付録2）。作り方は運用メモ3章（案A＝web Claude、案B＝Claude Sonnet。19件一致、食い違い1件＝6番） |
| 行の正解 要判断2 | (A) | **P48 を再改訂**：比較型でない列も、必要な側のセルを補集合にする（下） |

### P48 再改訂（前段設計書 v0.20。claude.ai の Markdown 版を更新済み）

> **（v0.20 で再改訂）比較型でない列も、必要な側のセルは、その列の値（条文が挙げた値と「その他」）から必要な値を除いた残り（補集合）にする。列の値が必要な値だけなら、これまでどおり「その他」になる。**

きっかけは6番（「特権操作は多要素認証を用い、社有機器及び指定経路（VPN等）からのみ実施し、私有機器を使用しないこと。」）。device_ownership の値は［社有機器・私有機器］で、社有機器を必要な側と読むと、v0.19 ではセルが「その他」だけになり、条文が名指しで禁じた**私有機器が穴**になった。

## 作業

### パートA：P48 再改訂を入れる

**目的**：必要な側のセルを、すべての列で補集合にする。

**やること**
1. `build_rows` の必要な側の扱いを、比較型・非比較型とも「その列の値（`domain()`。passthrough は条文の値＋「その他」）から、行に書かれた必要な値を除いた残り」にする。
2. 第71回 Q2：`value_subset` の外れのとき、行ごとに「絞って落とした値」を Trace（例 `dropped_values`）に並べる。
3. 単体テストを足す：passthrough の必要な側で、列に別の値がある場合（6番の形）に補集合がセルに入る／列の値が必要な値だけなら「その他」のまま。

**完了の条件**
- 正解 IR 5件の答え（`row_gold_dev_v2.json`）から組んだ表が、**引き続き 67/67 通り一致**する（P48 再改訂で振る舞いが変わらないこと）。
- 既存のテストが全件通る。

### パートB：開発用25件の行の正解ファイルを作る

**目的**：P54 の開発用25件をそろえる。

**やること**
1. `testdata/row_gold/row_gold_dev_v3.json` を新しく作る（v2 は残す。K121 と同じ）。先頭5件は v2 のまま、6〜25番は**付録2 の JSON をそのまま**入れる。facts（列と値）は `testdata/fact_gold/fact_gold_dev_v1.json` の承認済みの正解をそのまま使う（P46）。`_meta` に承認（Kazuhiro、2026-12-10）と、典型でない件（4・5・6・10・25番）を記録する。
2. 付録2 の答えの値が、facts の値（＋「その他」）にあることをプログラムで確かめる。

**完了の条件**：付録2 の答えから組んだ表が、P51 の評価で**自分自身と完全一致**し、`possible_values` に無い値が0件。**付録2 の答えから組んだ表が、条文から見て明らかにおかしい**（たとえば、すべての組み合わせが禁止になる）件があれば、正解を直さずに止まって報告する（S1）。

### パートC：開発用25件で動かす

**目的**：v0.20 で、14b が P52 の合格の条件を開発用25件で満たすかを確かめ、典型でない条文の見分けを測る。

**やること**
1. 規則だけの版・正解の答え（v3）の版・14b（k=1、temperature 0.0）を、開発用25件で流す。**手順2 のプロンプトは第70回のまま**（K119）。
2. 第71回と同じ指標の表に、次を足す。
   - **典型の20件と典型でない5件に分けた集計**（すり抜け・規則どおりのすり抜け・組み合わせの一致）
   - **典型の20件での誤った外れ**（規則だけの版が正しいのに LLM が外れた件。人の負担になる）の件数と、外れの種類
   - **見分けの成功**（第71回 Q1 の数え方）：典型でない5件のうち、答えが読めて外れた件
   - 1件あたりの所要時間
3. 件ごとの表は、**典型でない5件と、典型の20件のうち外れた件・穴が出た件**だけを書く（それ以外は件数だけでよい）。

**完了の条件**：結果を報告する。合格・不合格のどちらでもよい。**不合格なら、プロンプトを直さずに止まる**（K119）。

### パートD：設計書と記録

1. `docs/design/aoi_doc2dmn_frontstage_design.md` を v0.20 にする（付録1 をそのまま当てる）。
2. `docs/design/aoi_doc2dmn_operating_rules.md` の 7章に、付録3 の行と、この回の既定採用を足す。
3. README の第3要素の節を直す。

## この HANDOFF でしないこと

- 保留評価は流さない。第3要素の保留用の候補は、開発用25件の結果を見てから、**典型でない条文を多めに含むように**、外す条件と合わせて選ぶ（前段 11.7節）。
- 本番のモデル（P11、qwen2.5:14b）は変えない。32b・Claude は使わない。
- 正解（v2・付録2）は直さない。

## 守ること

- 運用メモ 4章の止まる条件に従う。この回で当たりうるのは **S1**（パートB）、**S3**（パートC。プロンプトの直しはしないので、同じ設定での流し直しは1回まで）、**S4**、**S5**（前に止まった第69回から、この HANDOFF が2回目。**この回の報告で止まる**）、**S6**（14b の指標が第70回より下がった。正解 IR 5件の部分の「規則どおりのすり抜け」と「組み合わせの一致」で見る）。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。超えたら報告して止まる。**
- 報告は `HANDOFF_20261210_round73_to_web.md`（番号は空いている最小のもの）に書き、冒頭は次の3行にする。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧、の順に並べる。

---

## 付録1：前段設計書 v0.20 の変更点（リポジトリ版にそのまま当てる）

**版の表**：`v0.19（ToBe 設計）` → `v0.20（ToBe 設計）`

**冒頭の注記**：`v0.8〜v0.19 は Markdown 版だけ` → `v0.8〜v0.20 は Markdown 版だけ`

**改訂日の末尾に足す**：

> ／12月10日 v0.20（開発用20件の行の正解を承認し、必要な側のセルをすべての列で補集合にした（P48 再改訂）。11.7節）

**P48 の v0.19 の改訂文（「…補集合）をセルに書く（第14条）。」）の直後に足す**：

> <br>**（v0.20 で再改訂）比較型でない列も、必要な側のセルは、その列の値（条文が挙げた値と「その他」）から必要な値を除いた残り（補集合）にする。列の値が必要な値だけなら、これまでどおり「その他」になる。**

**11章の末尾に足す**：

> ## 11.7 開発用20件の行の正解と P48 の再改訂（v0.20 で追加）
>
> 2026年12月10日、Kazuhiro さんが開発用20件の行の正解（3つの答え）を承認し、P48 の再改訂を決めた（要判断1・2とも (A)）。2案は20件中19件で答えが完全に一致し、17件が典型の形、典型でない形は3件（6番の特権操作の実施条件、10番の屋外での暗号化、25番の社外への共有の相手）だった。食い違った6番は「社有機器…からのみ実施し、私有機器を使用しない」で、社有機器を必要な側と読むと、v0.19 の P48 ではセルが「その他」だけになり、条文が名指しで禁じた私有機器が穴になった。比較型の列と同じく、すべての列で必要な側のセルを補集合にそろえた。正解の6番は、自然な読み方（社有機器が必要な側）で書く。
>
> 開発用25件のうち典型でない形は5件（第21条第3項・第14条・6番・10番・25番）で、LLM が規則だけの版に勝てるかを測れるのはこの5件だけである。第3要素の保留用は、典型でない条文を多めに含むように選ぶ。

## 付録2：開発用20件の行の正解（承認済み。order は fact_gold_dev_v1 の順）

精読資料：claude.ai プロジェクト `claude/aoi_doc2dmn_row_gold_dev20_review.md`（無作為の精読の乱数の種 20261210：16・22・24番）。

```json
[
 {
  "order": 6,
  "gold_id": "ipa_secguide_v4_6_1_5",
  "answers": {
   "columns": {
    "requested_privilege": "forbidden",
    "authentication_method": "required",
    "device_ownership": "required",
    "access_route": "required"
   },
   "rows": [
    {
     "requested_privilege": [
      "特権"
     ],
     "authentication_method": [
      "多要素認証"
     ]
    },
    {
     "requested_privilege": [
      "特権"
     ],
     "device_ownership": [
      "社有機器"
     ]
    },
    {
     "requested_privilege": [
      "特権"
     ],
     "access_route": [
      "指定経路"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "特権操作であれば、多要素認証でない・社有機器でない・指定経路でない、のどれか1つで禁止。3つの違反は別々に禁止なので行を分ける。社有機器でない側（私有機器・その他）は P48 再改訂（v0.20）の補集合で禁止になる"
  }
 },
 {
  "order": 7,
  "gold_id": "ipa_secguide_v4_phys_1_2_level2",
  "answers": {
   "columns": {
    "operation_target": "forbidden",
    "operation_authorization": "forbidden",
    "area_level": "forbidden"
   },
   "rows": [
    {
     "operation_target": [
      "情報機器",
      "設備"
     ],
     "operation_authorization": [
      "無断"
     ],
     "area_level": [
      "レベル2領域"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 8,
  "gold_id": "ipa_secguide_v4_2_3_3_forward",
  "answers": {
   "columns": {
    "send_target": "forbidden",
    "destination": "forbidden"
   },
   "rows": [
    {
     "send_target": [
      "社用メールアドレスで受信したメール"
     ],
     "destination": [
      "従業員個人のアドレス"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 9,
  "gold_id": "ipa_secguide_v4_2_3_3_send",
  "answers": {
   "columns": {
    "send_target": "forbidden",
    "destination": "forbidden"
   },
   "rows": [
    {
     "send_target": [
      "社内で利用したデータ"
     ],
     "destination": [
      "従業員個人のアドレス"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 10,
  "gold_id": "ipa_secguide_v4_5_6_outdoor",
  "answers": {
   "columns": {
    "location": "forbidden",
    "information_classification": "forbidden",
    "encryption_status": "required"
   },
   "rows": [
    {
     "location": [
      "屋外"
     ],
     "information_classification": [
      "極秘",
      "社外秘"
     ],
     "encryption_status": [
      "暗号化する"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "屋外で極秘・社外秘を送る場合は暗号化が必要。暗号化しない（その他）なら禁止"
  }
 },
 {
  "order": 11,
  "gold_id": "ipa_secguide_v4_phys_3_printer",
  "answers": {
   "columns": {
    "leave_place": "forbidden",
    "leave_target": "forbidden"
   },
   "rows": [
    {
     "leave_place": [
      "複合機",
      "プリンタ"
     ],
     "leave_target": [
      "原稿",
      "印刷物"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 12,
  "gold_id": "ipa_secguide_v4_phys_1_2_level1",
  "answers": {
   "columns": {
    "usage_state": "forbidden",
    "information_classification": "forbidden",
    "area_level": "forbidden"
   },
   "rows": [
    {
     "usage_state": [
      "未使用時"
     ],
     "information_classification": [
      "社外秘",
      "極秘"
     ],
     "area_level": [
      "レベル1領域"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 13,
  "gold_id": "ipa_secguide_v4_personnel_6_4_4_leave",
  "answers": {
   "columns": {
    "leave_target": "forbidden"
   },
   "rows": [
    {
     "leave_target": [
      "機器",
      "書類"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 14,
  "gold_id": "ipa_secguide_v4_2_3_3_store",
  "answers": {
   "columns": {
    "information_classification": "forbidden",
    "storage_medium": "forbidden",
    "usage_period": "forbidden"
   },
   "rows": [
    {
     "information_classification": [
      "社外秘",
      "極秘"
     ],
     "storage_medium": [
      "IT機器",
      "電子媒体"
     ],
     "usage_period": [
      "利用期間中"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 15,
  "gold_id": "mhlw_r7dec_art58_3_6",
  "answers": {
   "columns": {
    "area_type": "forbidden"
   },
   "rows": [
    {
     "area_type": [
      "立入禁止区域",
      "通行禁止区域"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 16,
  "gold_id": "mhlw_r7dec_art58_3_4",
  "answers": {
   "columns": {
    "entrant_age": "forbidden",
    "area_type": "forbidden"
   },
   "rows": [
    {
     "entrant_age": [
      "20歳未満の者"
     ],
     "area_type": [
      "喫煙可能な場所"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 17,
  "gold_id": "mhlw_r7dec_art58_3_5",
  "answers": {
   "columns": {
    "companion_attribute": "forbidden",
    "area_type": "forbidden"
   },
   "rows": [
    {
     "companion_attribute": [
      "受動喫煙を望まない者"
     ],
     "area_type": [
      "喫煙可能な場所"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 18,
  "gold_id": "mhlw_r7dec_art25_2",
  "answers": {
   "columns": {
    "worker_category": "forbidden"
   },
   "rows": [
    {
     "worker_category": [
      "産後8週間を経過していない女性労働者"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 19,
  "gold_id": "mhlw_r7dec_art21_4",
  "answers": {
   "columns": {
    "worker_category": "forbidden",
    "exemption_request": "forbidden",
    "work_type": "forbidden"
   },
   "rows": [
    {
     "worker_category": [
      "妊産婦"
     ],
     "exemption_request": [
      "請求のあった"
     ],
     "work_type": [
      "所定労働時間外労働",
      "休日労働"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 20,
  "gold_id": "ipa_secguide_v4_2_3_3_wifi",
  "answers": {
   "columns": {
    "usage_target": "forbidden",
    "service_contract": "forbidden"
   },
   "rows": [
    {
     "usage_target": [
      "Wi-Fiサービス"
     ],
     "service_contract": [
      "会社で契約したサービス社外"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 21,
  "gold_id": "ipa_secguide_v4_6_10_password_reuse",
  "answers": {
   "columns": {
    "usage_target": "forbidden",
    "reuse_scope": "forbidden"
   },
   "rows": [
    {
     "usage_target": [
      "パスワード"
     ],
     "reuse_scope": [
      "機器間",
      "サービス間"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 22,
  "gold_id": "ipa_secguide_v4_personnel_6_4_2_cloud",
  "answers": {
   "columns": {
    "usage_purpose": "forbidden",
    "handled_data": "forbidden"
   },
   "rows": [
    {
     "usage_purpose": [
      "送受信",
      "保存",
      "共有"
     ],
     "handled_data": [
      "業務関連データ"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 23,
  "gold_id": "ipa_secguide_v4_6_10_priv_name",
  "answers": {
   "columns": {
    "share_target": "forbidden",
    "sharer_count": "forbidden"
   },
   "rows": [
    {
     "share_target": [
      "特権アカウント名"
     ],
     "sharer_count": [
      "2名以上"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 24,
  "gold_id": "ipa_secguide_v4_6_2_1_item2",
  "answers": {
   "columns": {
    "share_target": "forbidden",
    "share_partner": "forbidden"
   },
   "rows": [
    {
     "share_target": [
      "同一アカウント"
     ],
     "share_partner": [
      "他者"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "条文が挙げた値の組み合わせ1つを禁止する典型の形（全列が禁止の側・1行）"
  }
 },
 {
  "order": 25,
  "gold_id": "ipa_secguide_v4_5_6_share",
  "answers": {
   "columns": {
    "information_classification": "forbidden",
    "share_target": "forbidden",
    "share_scope": "forbidden",
    "share_partner": "required"
   },
   "rows": [
    {
     "information_classification": [
      "社外秘",
      "極秘"
     ],
     "share_target": [
      "情報ファイル"
     ],
     "share_scope": [
      "社外"
     ],
     "share_partner": [
      "秘密保持に関する合意をした相手"
     ]
    }
   ],
   "level": "禁止",
   "rationale": "社外秘・極秘の情報ファイルを社外に共有するときは、秘密保持の合意をした相手でなければ禁止"
  }
 }
]
```

## 付録3：運用メモ 7章に足す行

> | 2026-12-10 | Kazuhiro さんの判断（第71回報告）：要判断1は (A)（row_gold_dev_v2＝正解 IR 5件の3つの答えを承認）、Q1〜Q3 ははい（答えが読めずに規則だけの版に落ちた件は見分けの成功と別に数える／値を絞った答えはゲートを増やさず、落とした値をレビューで並べて見せる／14b の流しは1回で終える）。K120〜K124 は採用 | Kazuhiro さんの判断 | 確定 |
> | 2026-12-10 | 行の構成の開発用20件の正解の第2案は、サブエージェント（Claude Sonnet）で作った。答えと、組んだ表の振る舞いの両方で比べた。無作為の精読の乱数の種は 20261210 | 本書 3章 | 採用 |
> | 2026-12-10 | Kazuhiro さんの判断：行の構成の開発用20件の正解（3つの答え。6番は社有機器を必要な側とする形）を承認。P48 を再改訂し、比較型でない列も必要な側のセルを補集合にする（前段設計書 v0.20、11.7節） | Kazuhiro さんの判断 | 確定 |
