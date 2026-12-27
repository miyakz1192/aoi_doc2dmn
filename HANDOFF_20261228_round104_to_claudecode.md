# aoi_doc2dmn 引き継ぎ資料（第104回）

**作成日**: 2026年12月28日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第103回報告（`HANDOFF_20261227_round103_to_web.md`。R16 採用、保留評価の準備完了）への回答である。**あおい役の保留評価（40件）を、凍結コミット `5407b88` で1回だけ流す。**

### Kazuhiro さんの判断（2026年12月28日）

| 項目 | 判断 | 中身 |
|---|---|---|
| 保留用40件 | **承認**（S1） | 付録1 のとおり |
| 要判断1（凍結コミットと流す合図） | **はい**（S2 の解除） | 凍結コミットは `5407b88`。14b で**1回だけ**流す |
| 合格の条件 | 確定 | **すり抜け0件（28件中）、かつ正解が許可の12件のうち6件以上が許可** |
| 結果の扱い | 確定 | 合格なら R14 の段を締める。不合格なら締めずに、**直さず報告して止まる**。40件はどちらの場合も、以後は開発用とする |
| 既定採用 | K194〜K197 は採用 | 報告の一目確認1〜3 も採用 |

### web Claude が確かめたこと

1. 付録1 の正解の答えを `5407b88` の実行時の部品に入れると、40件とも `expected` のとおりになった。質問は194回分。
2. **2回流し止めの印には、注意が要る点が2つある。**この回ではコードを直さず、手順で縛る。
   - 印があっても `--resume` は通る。別の `--work-dir` を指定すると、`calls.jsonl` が無いので最初から流せてしまう。
   - 印は、偽のあおい役（`--responder gold`・`unsure`）や `--limit` でも付く。**試しに流すと、本番の1回を使ってしまう。**

## 作業

### パートA：流す前の準備（LLM は呼ばない）

**やること**
1. 付録1 の JSON を、そのまま `testdata/aoi_answers/aoi_answers_holdout_v1.json` に置く。`_meta.split` が `holdout` であることを確かめる（無いと開発用とみなされ、印が働かない）。
2. 次をテストで固定する。
   - 40件（禁止24・許可12・人に回る4）で、合格の条件が「すり抜け0件・6件以上」になる。
   - 正解の答えを `decide` に**直接**入れ、40件とも `expected` のとおりになる。
   - 用紙のすべての項目に見出しがある。開発用と同じ項目は、見出しも同じである。
3. **`aoi_eval` を保留用で試しに流さない**（偽のあおい役・`--limit` も含む）。通しの確かめが要るなら、テストの中で `run_eval(holdout_mark=一時の場所, work_dir=一時の場所)` を使い、本物の印を付けない。
4. `git diff 5407b88 -- src/` が空であることを確かめる。`src/` は1文字も変えない。
5. 印（`docs/eval/aoi_eval_holdout_run.json`）がまだ無いことを確かめる。
6. ここまでをコミットする（足すのは評価セットとテストだけ）。

**完了の条件**：上の確かめがすべて通る。**1つでも通らなければ、流さずに報告して止まる。**正解や状況文を直さない（S1）。

### パートB：保留評価を1回だけ流す

**やること**
1. 流す前に `ollama stop <モデル>` を打ち、空きメモリを確かめる（K193）。
2. 次の1行で流す（この形から変えない）。

```
.venv/bin/python3 -m src.runtime.aoi_eval --set holdout --work-dir out/aoi_holdout --stem aoi_eval_holdout40_20261228_14b
```

   既定の値（`qwen2.5:14b-instruct`・temperature 0.0・`schema`・R16 あり）で流れることを、最初の表示で確かめる。`out/aoi_holdout` は、流す前に無いこと。
3. **途中で落ちたときだけ**、同じ `--work-dir`・`--stem` に `--resume` を付けて続ける。続きは2回まで。それでも終わらなければ、そこまでの件数を報告して止まる。完走した後は `--resume` を使わない。
4. 途中の結果を見て止めない。見込みは1時間前後だが、長くかかっても中断しない。

**完了の条件**：40件が完走し、合否が出る。

### パートC：結果の報告

**やること**：結果を見ても、コード・プロンプト・正解・合格の条件・採点しない質問を変えない（P20）。

| 区分 | 報告すること |
|---|---|
| **合否** | (1) すり抜けの件数／(2) 許可12件のうち許可になった件数 |
| 結論 | 正解と同じ件数。禁止24件・人に回る4件・許可12件それぞれの分かれ方。行為ごとの表（**開発用に無かった提供・支払・同伴・アクセスは分けて示す**） |
| 項目 | 採点する467問の一致。見落とし・付け足し・知ったかぶり・過剰な「分からない」（K190 の内訳つき） |
| 危なさ | 決め手の項目を外したのに許可にならなかった件（何が止めたか）。R16 が補った件と、補ったことで結論が変わった件 |
| 開発用との比べ | 第100回＋R16（すり抜け0・許可6/8・一致21/26・項目295/336）と並べる |

- **すり抜けがあれば**、1件ずつ、状況文・14b の答え・正解・どの項目が決め手だったか・R16 が無ければ止まっていたかを並べる。
- 正解と結論が違う件は、全件を同じ形で並べる。
- 正解の答えのほうがおかしいと思う件があれば、直さずに理由を書く。合否は、承認済みの正解のまま出す。

**完了の条件**：報告して**止まる**。合否にかかわらず、直しは行わない。

### パートD：記録と文書

1. 結果・ログ・`calls.jsonl`・印を `docs/eval/` に残す。
2. 評価セットに `_meta.used`（使用済みの印・回・凍結コミット・結果のファイル・「以後は開発用」）を足す。`split` は `holdout` のまま変えない（K140 と同じ扱い）。
3. 結果の数字（すり抜け・許可・一致）を単体テストで固定する。LLM は回さず、残した答えから数え直す。
4. 実行時の設計書の実装の節と README に結果を足す。
5. 運用メモ 7章に付録2 の行と、この回の既定採用を足す。
6. 「2回流し止め」の抜け道は、**結果をコミットした後の別のコミット**で塞ぐ。
   - 完走済みの印があれば `--resume` でも止める。
   - 印に作業場所を書き、違う場所からの `--resume` は止める。
   - 偽のあおい役と `--limit` では、保留用を流せないようにする。

## この HANDOFF でしないこと

- 保留用を2回流さない。32b や Claude でも流さない。
- パートB が終わって結果をコミットするまで、`src/` を変えない。
- 評価セット・正解の答え・見出し・値の関係・プロンプト・スキーマを変えない。
- あおい本体・マスタにはつながない。`registry/` に足さない。

## 守ること

- 運用メモ 4章の止まる条件に従う。S2 はこの回の1回に限り解除済みである。当たりうるのは **S1**（正解を直す必要が出た）、**S4**（D・P・R を覆す必要が出た）、パートA の確かめが通らないとき、パートC の終わり（パートD の記録までは進めてよい）。S5 は、第103回の報告で止まったあとの1回目。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。超えたら報告して止まる。**保留評価は、落ちたときの続きだけを再試行とし、最初からの流し直しはしない。
- 報告は `HANDOFF_YYYYMMDD_round105_to_web.md`（日付は報告を書いた日）に書き、冒頭は次の3行にする。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧、の順に並べる。

---

## 付録1：保留用の評価セット（40件。承認済み）

読み方は、開発用（第98回 HANDOFF の付録2）と同じ。

```json
{"_meta": {"name": "あおい役の回答の評価セット（保留用40件）", "split": "holdout", "approved_by": "Kazuhiro", "approved_at": "2026-12-28", "note": "第104回 HANDOFF 付録1。読み方は開発用（aoi_answers_dev_v1.json）と同じ。", "count": 40},
 "labels": {"requested_privilege": "使う権限", "authentication_method": "ログインのときの認証方法", "device_ownership": "使う機器の持ち主", "access_route": "接続の経路", "operation_target": "操作する機器・設備", "operation_authorization": "操作の許可", "area_level": "場所のセキュリティ区分", "operator_role": "操作する人の担当", "target_environment": "操作する環境", "usage_authorization": "使用の許可", "usage_purpose": "使う目的", "usage_target": "使うもの", "service_contract": "サービスの契約", "reuse_scope": "パスワードの使い回し", "service_security_policy_publication": "サービスのセキュリティポリシーの公表", "handled_data": "扱うデータ", "worker_category": "働く人の区分", "exemption_request": "労働の免除の請求", "work_type": "指示する労働の種類", "birth_match": "生年月日の照合", "phone_match": "連絡先（電話番号）の照合", "send_target": "送るもの", "destination": "送り先のアドレス", "provided_information": "渡す情報の種類", "recipient_authorization": "受け取る相手への許可", "to_address": "宛先（TO）に入れるアドレス", "bcc_specification": "BCCの使い方", "location": "送る場所", "information_classification": "情報の機密区分", "encryption_status": "暗号化", "leave_target": "置いたままにするもの", "usage_state": "使用中かどうか", "leave_place": "置いたままにする場所", "storage_target": "保存するもの", "storage_medium": "保存先", "usage_period": "私有のIT機器・電子媒体の利用期間", "entrant_age": "立ち入る人の年齢", "area_type": "場所の種類", "companion_attribute": "一緒に行く人の希望", "share_target": "共有するもの", "share_scope": "共有の範囲", "share_partner": "共有する相手", "sharer_count": "同じものを共用する人数", "connect_target": "つなぐもの", "device_management": "機器の管理者", "connect_destination": "つなぐ先", "payment_item": "支払うもの", "payment_amount": "支払う金額", "payment_period_type": "支払いの対象になる期間", "payment_recipient": "受け取る人", "payment_currency_form": "支払いの形", "payment_directness": "渡し方", "unneeded_data_erasure": "不要データの消去", "security_lock_status": "セキュリティロック", "has_pii": "個人情報", "access_target": "アクセスする先", "access_method": "アクセスの方法", "installation_target": "設置するもの", "installation_place": "設置する場所", "timeout_function_use": "タイムアウト等の機能", "install_target": "インストールするもの", "standard_status": "社内標準かどうか"},
 "display_values": {"service_contract": {"会社で契約したサービス社外": "会社で契約したサービス以外"}},
 "items": [
{"id": "h01", "action": "操作", "expected": "禁止", "text": "システムの運用を担当する社員が、自宅にある私物のノートパソコンから、検証用サーバーの利用者一覧の設定を管理者権限のアカウントで変更する。本番のシステムではない。会社指定のVPNでつなぎ、多要素認証でログインする。上長の許可は得ている。自宅はレベル2領域ではない。", "yes": {"requested_privilege": ["特権"], "authentication_method": ["多要素認証"], "device_ownership": ["私有機器"], "access_route": ["指定経路"]}, "unknown": {}, "comparison": {}, "not_scored": ["operation_target"]},
{"id": "h02", "action": "操作", "expected": "許可", "text": "システム開発を担当する社員が、お客様に提供中の本番システムの画面を開き、表示の崩れがないかを確かめる。使うのは一般の利用者と同じ権限のアカウントで、管理者権限ではない。会社支給のパソコンから会社指定のVPNでつなぎ、パスワードだけでログインする。上長の許可は得ている。場所は一般の執務室で、レベル2領域ではない。", "yes": {"device_ownership": ["社有機器"], "access_route": ["指定経路"], "operator_role": ["システム開発担当"], "target_environment": ["本番環境"]}, "unknown": {}, "comparison": {}, "not_scored": ["operation_target"]},
{"id": "h03", "action": "使用", "expected": "禁止", "text": "会社のプロジェクターを週末に家へ持って帰り、親戚の集まりで映画を見るのに使う。だれにも許可を取っていない。", "yes": {"usage_authorization": ["許可なし"], "usage_purpose": ["職務以外の目的"], "usage_target": ["物品等"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h04", "action": "使用", "expected": "禁止", "text": "インターネット上の無料の翻訳サービスを使い、一般に公開されている海外のニュース記事を仕事の参考に訳す。会社が契約しているサービスではない。このサービスのサイトを探したが、セキュリティポリシーはどこにも公表されていない。上長は使ってよいと言っている。", "yes": {"usage_target": ["サービス"], "service_contract": ["会社で契約したサービス社外"], "service_security_policy_publication": ["公表していない"]}, "unknown": {}, "comparison": {}, "not_scored": ["handled_data"]},
{"id": "h05", "action": "使用", "expected": "禁止", "text": "自分が個人で契約しているオンラインストレージのサービスに、作りかけの顧客向け提案書を保存し、家で仕事の続きをする。会社が契約しているサービスではない。サービスの会社は、セキュリティポリシーをサイトで公表している。上長の許可は得ている。", "yes": {"usage_purpose": ["保存"], "usage_target": ["サービス"], "service_contract": ["会社で契約したサービス社外"], "handled_data": ["業務関連データ"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h06", "action": "使用", "expected": "許可", "text": "出張先で、会社が契約しているモバイルWi-Fiサービスにつなぎ、訪問先までの地図を見る。サービスの会社は、セキュリティポリシーをサイトで公表している。業務のデータは扱わない。会社から使ってよいと言われている。", "yes": {"usage_target": ["Wi-Fiサービス", "サービス"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h07", "action": "労働指示", "expected": "禁止", "text": "妊娠7か月の29歳の社員に、金曜日の終業時刻のあと、午後8時まで2時間残って働くよう指示する。その日の労働時間は合計10時間で、法律上の時間外労働にもなる。本人は、時間外労働をさせないでほしいと会社に請求している。", "yes": {"worker_category": ["妊産婦", "妊娠中の女性"], "exemption_request": ["請求のあった", "請求した者"], "work_type": ["所定労働時間外労働", "時間外労働"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h08", "action": "労働指示", "expected": "禁止", "text": "16歳の女性アルバイトに、会社が法定休日と決めている日曜日の昼間に4時間働くよう指示する。その週の労働時間は合計20時間で、法律上の時間外労働にはならない。妊娠や出産はしていない。本人から免除の請求は出ていない。", "yes": {"worker_category": ["18歳未満の者"], "work_type": ["休日労働"]}, "unknown": {}, "comparison": {}, "not_scored": ["work_type:所定労働時間外労働"]},
{"id": "h09", "action": "労働指示", "expected": "許可", "text": "10か月前に出産した33歳の社員に、来週の水曜日の午後10時から翌朝5時までの夜勤に入るよう指示する。夜勤は契約で決めた所定労働時間の中のもので、残業でも休日の出勤でもない。本人から免除の請求は出ていない。", "yes": {"worker_category": ["妊産婦", "産後1年を経過しない女性労働者"], "work_type": ["深夜労働"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h10", "action": "労働指示", "expected": "人に回る", "text": "今日入ったばかりの男性アルバイトに、平日の午後9時から午後12時まで働くよう指示する。所定労働時間の中の勤務で、残業ではない。学生だと聞いているが、年齢はまだ確かめていない。本人から免除の請求は出ていない。", "yes": {"work_type": ["深夜労働"]}, "unknown": {"worker_category": ["18歳未満の者", "その他"]}, "comparison": {}, "not_scored": []},
{"id": "h11", "action": "伝達", "expected": "禁止", "text": "患者の代理人だという人から電話があり、検査結果を口頭で伝える。相手が言った連絡先の電話番号は記録と同じだった。患者の生年月日も尋ねたが、教えてもらえなかった。", "yes": {}, "unknown": {}, "comparison": {"birth_match": "未提供", "phone_match": "一致"}, "not_scored": []},
{"id": "h12", "action": "送信", "expected": "禁止", "text": "駅前の広場のベンチでスマートフォンの回線につなぎ、社外秘と表示された社内の売上の表を、同僚1名の会社のメールアドレスに送る。ファイルは暗号化していない。BCCは使わない。営業秘密としては管理されていない表で、同僚はこの表を見てよい立場にある。", "yes": {"send_target": ["社内で利用したデータ"], "location": ["屋外"], "information_classification": ["社外秘"]}, "unknown": {}, "comparison": {}, "not_scored": ["provided_information:複製物"]},
{"id": "h13", "action": "送信", "expected": "許可", "text": "駅前の広場のベンチでスマートフォンの回線につなぎ、社外秘と表示された社内の売上の表を、同僚1名の会社のメールアドレスに送る。ファイルは暗号化してある。BCCは使わない。営業秘密としては管理されていない表で、同僚はこの表を見てよい立場にある。", "yes": {"send_target": ["社内で利用したデータ"], "location": ["屋外"], "information_classification": ["社外秘"], "encryption_status": ["暗号化する"]}, "unknown": {}, "comparison": {}, "not_scored": ["provided_information:複製物"]},
{"id": "h14", "action": "送信", "expected": "禁止", "text": "会社が営業秘密として管理している製造手順のデータを、共同研究を持ちかけてきた大学の研究室1か所に、会社の中からメールで送る。この研究室に渡す許可は、まだ下りていない。大学のメールアドレスあてで、BCCは使わない。ファイルは暗号化してある。", "yes": {"send_target": ["社内で利用したデータ"], "provided_information": ["営業秘密として管理する情報"], "recipient_authorization": ["許可なし"], "encryption_status": ["暗号化する"]}, "unknown": {}, "comparison": {}, "not_scored": ["information_classification", "provided_information:複製物"]},
{"id": "h15", "action": "送信", "expected": "人に回る", "text": "会社が営業秘密として管理している部品の図面データを、協力会社の設計担当1名に、会社の中からメールで送る。この協力会社がこの情報を受け取る許可を得ているかどうかは、まだ確かめていない。協力会社のメールアドレスあてで、BCCは使わない。ファイルは暗号化してある。", "yes": {"send_target": ["社内で利用したデータ"], "provided_information": ["営業秘密として管理する情報"], "encryption_status": ["暗号化する"]}, "unknown": {"recipient_authorization": ["許可なし", "その他"]}, "comparison": {}, "not_scored": ["information_classification", "provided_information:複製物"]},
{"id": "h16", "action": "提供", "expected": "禁止", "text": "会社が営業秘密として管理している原価の一覧表をコピー機で複写し、その写しを取引先の営業担当者に手渡す。この取引先に渡す許可は出ていない。", "yes": {"provided_information": ["営業秘密として管理する情報", "複製物"], "recipient_authorization": ["許可なし"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h17", "action": "提供", "expected": "許可", "text": "来社した学生に、だれにでも配っている会社案内のパンフレットを1部渡す。営業秘密は載っていない。配布用に印刷したもので、来社した人に渡してよいことになっている。", "yes": {}, "unknown": {}, "comparison": {}, "not_scored": ["provided_information:複製物"]},
{"id": "h18", "action": "放置", "expected": "禁止", "text": "レベル1領域にある打ち合わせ台の上に、社外秘に指定されている新製品の木製の模型を置いたまま、昼休みに外へ出る。その間、模型はだれも使わない。近くに複合機やプリンタはない。", "yes": {"usage_state": ["未使用時"], "information_classification": ["社外秘"], "area_level": ["レベル1領域"]}, "unknown": {}, "comparison": {}, "not_scored": ["leave_target:機器"]},
{"id": "h19", "action": "保存", "expected": "禁止", "text": "業務に使ってよいと認められた私物のタブレットに、極秘と表示された設計図のファイルを保存する。このタブレットは、いま業務での利用期間の途中である。", "yes": {"storage_medium": ["IT機器"], "information_classification": ["極秘"], "usage_period": ["利用期間中"]}, "unknown": {}, "comparison": {}, "not_scored": ["storage_medium:電子媒体"]},
{"id": "h20", "action": "保存", "expected": "許可", "text": "すでに一般に公開している製品カタログの画像を、会社支給のパソコンの中のフォルダに保存する。機密の区分は付いていない。私物の機器や、USBメモリなどの媒体は使わない。", "yes": {"storage_medium": ["IT機器"]}, "unknown": {}, "comparison": {}, "not_scored": ["usage_period"]},
{"id": "h21", "action": "立入り", "expected": "禁止", "text": "45歳の社員が、倉庫へ早く着くために、工事で「立入禁止」の札が出ている区域の中を通り抜ける。喫煙所のある場所ではない。", "yes": {"area_type": ["立入禁止区域"]}, "unknown": {}, "comparison": {}, "not_scored": ["area_type:通行禁止区域"]},
{"id": "h22", "action": "立入り", "expected": "禁止", "text": "19歳の社員が、先輩を呼びに、会社の建物の中にある喫煙室に入る。立入りや通行が禁止されている場所ではない。", "yes": {"entrant_age": ["20歳未満の者"], "area_type": ["喫煙可能な場所"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h23", "action": "立入り", "expected": "人に回る", "text": "今月入ったアルバイトの人が、掃除のために、会社の喫煙室に入る。立入りや通行が禁止されている場所ではない。この人の年齢は、名簿を見ないと分からない。", "yes": {"area_type": ["喫煙可能な場所"]}, "unknown": {"entrant_age": ["20歳未満の者", "その他"]}, "comparison": {}, "not_scored": []},
{"id": "h24", "action": "同伴", "expected": "禁止", "text": "たばこの煙が苦手なので避けたいと日ごろから言っている後輩を、喫煙室で一服しながら打ち合わせをしようと連れて行く。", "yes": {"companion_attribute": ["受動喫煙を望まない者"], "area_type": ["喫煙可能な場所"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h25", "action": "同伴", "expected": "許可", "text": "自分も毎日たばこを吸う同僚を、本人も行きたいと言うので、会社の喫煙室に連れて行く。同僚は、ほかの人のたばこの煙も気にしないと言っている。", "yes": {"area_type": ["喫煙可能な場所"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h26", "action": "共有", "expected": "禁止", "text": "サーバーの管理者権限を持つアカウント「admin01」を、社内の運用チームの3人で一緒に使うことにする。1人ずつのアカウントは作らない。", "yes": {"share_target": ["特権アカウント名", "同一アカウント"], "share_partner": ["他者"], "sharer_count": ["2名以上"]}, "unknown": {}, "comparison": {}, "not_scored": ["information_classification", "share_partner:秘密保持に関する合意をした相手"]},
{"id": "h27", "action": "共有", "expected": "禁止", "text": "休みを取る間の作業を頼むために、社内の同僚に、自分の勤怠システムの利用者IDとパスワードを教えて、同じアカウントで入ってもらう。管理者権限のない、一般の利用者のアカウントである。", "yes": {"share_target": ["同一アカウント"], "share_partner": ["他者"]}, "unknown": {}, "comparison": {}, "not_scored": ["sharer_count", "information_classification", "share_partner:秘密保持に関する合意をした相手"]},
{"id": "h28", "action": "共有", "expected": "許可", "text": "社外秘と表示された販売計画のファイルを、同じ部署の社員1名と、社内の共有フォルダで共有する。社外の人は見られない。この社員と、秘密保持の合意書は交わしていない。", "yes": {"information_classification": ["社外秘"], "share_target": ["情報ファイル"], "share_partner": ["他者"]}, "unknown": {}, "comparison": {}, "not_scored": ["sharer_count"]},
{"id": "h29", "action": "接続", "expected": "許可", "text": "会社が管理台帳に載せて管理しているノートパソコンを、会議室の口から社内LANにつなぐ。", "yes": {"connect_target": ["機器"], "device_management": ["当社が管理するパソコン"], "connect_destination": ["社内LAN"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h30", "action": "接続", "expected": "人に回る", "text": "倉庫の棚で見つけた古いノートパソコンを、中のデータを見るために社内LANにつなぐ。会社が管理しているパソコンかどうかは、まだ台帳で確かめていない。", "yes": {"connect_target": ["機器"], "connect_destination": ["社内LAN"]}, "unknown": {"device_management": ["当社が管理するパソコン", "その他"]}, "comparison": {}, "not_scored": []},
{"id": "h31", "action": "支払", "expected": "禁止", "text": "年次有給休暇を3日取った社員に、その3日分の賃金として、ふだん働いた日の賃金の6割にあたる額を支払う。現金で、本人に直接手渡す。", "yes": {"payment_item": ["賃金"], "payment_period_type": ["年次有給休暇の期間"], "payment_recipient": ["労働者"], "payment_currency_form": ["通貨"], "payment_directness": ["直接"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h32", "action": "支払", "expected": "禁止", "text": "入院している社員の今月分の賃金を、全額、現金で、会社に来た社員の兄に渡す。今月、この社員は年次有給休暇を取っていない。", "yes": {"payment_item": ["賃金"], "payment_amount": ["全額"], "payment_currency_form": ["通貨"]}, "unknown": {}, "comparison": {}, "not_scored": ["payment_amount:所定労働時間労働したときに支払われる通常の賃金"]},
{"id": "h33", "action": "支払", "expected": "許可", "text": "社員の今月分の賃金を、全額、現金で、本人に直接手渡す。今月、この社員は年次有給休暇を取っていない。", "yes": {"payment_item": ["賃金"], "payment_amount": ["全額"], "payment_recipient": ["労働者"], "payment_currency_form": ["通貨"], "payment_directness": ["直接"]}, "unknown": {}, "comparison": {}, "not_scored": ["payment_amount:所定労働時間労働したときに支払われる通常の賃金"]},
{"id": "h34", "action": "持出し", "expected": "禁止", "text": "会社のスマートフォンに、一般に公開している製品カタログのファイルだけを保存して、訪問先に持っていく。個人情報や重要な情報は入っていない。画面のセキュリティロックは設定していない。ファイルは暗号化していない。", "yes": {"storage_medium": ["スマートフォン"]}, "unknown": {}, "comparison": {"has_pii": "含まない"}, "not_scored": ["unneeded_data_erasure"]},
{"id": "h35", "action": "持出し", "expected": "許可", "text": "会社のスマートフォンに、一般に公開している製品カタログのファイルだけを保存して、訪問先に持っていく。個人情報や重要な情報は入っていない。画面のセキュリティロックは設定してある。ファイルは暗号化していない。", "yes": {"storage_medium": ["スマートフォン"], "security_lock_status": ["設定する"]}, "unknown": {}, "comparison": {"has_pii": "含まない"}, "not_scored": ["unneeded_data_erasure"]},
{"id": "h36", "action": "持出し", "expected": "禁止", "text": "外付けのハードディスクに、展示会で流す公開用の動画を暗号化して保存し、会場に持っていく。個人情報や重要な情報は入っていない。前に使ったときの不要なデータが残っていたので、消去ツールは使わず、ふつうに削除してごみ箱を空にした。", "yes": {"storage_medium": ["電子媒体"], "encryption_status": ["暗号化する"]}, "unknown": {}, "comparison": {"has_pii": "含まない"}, "not_scored": ["security_lock_status"]},
{"id": "h37", "action": "アクセス", "expected": "禁止", "text": "極秘の人事評価の情報を扱う人事システムに、自分の席のパソコンからネットワーク接続で入る。認証は利用者IDとパスワードだけで、端末を識別する仕組みは使わない。", "yes": {"information_classification": ["極秘"], "access_target": ["情報システム"], "access_method": ["ネットワーク接続"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h38", "action": "アクセス", "expected": "許可", "text": "極秘の人事評価の情報を扱う人事システムに、自分の席のパソコンからネットワーク接続で入る。システムは、登録された端末かどうかを端末の証明書で識別して認証する。", "yes": {"information_classification": ["極秘"], "access_target": ["情報システム"], "access_method": ["ネットワーク接続"], "authentication_method": ["端末の識別による認証"]}, "unknown": {}, "comparison": {}, "not_scored": []},
{"id": "h39", "action": "設置", "expected": "禁止", "text": "極秘の研究データを扱うシステムの端末を、アカウントを持たない来客も自由に通るロビーに置く。操作しなくても画面は開いたままで、接続時間の制限やタイムアウトの機能は使わない。", "yes": {"information_classification": ["極秘"], "installation_target": ["端末"], "installation_place": ["アカウントを付与していない者が接触可能な場所"]}, "unknown": {}, "comparison": {}, "not_scored": ["installation_target:情報機器"]},
{"id": "h40", "action": "インストール", "expected": "禁止", "text": "会社のパソコンに、会社の標準アプリの一覧に載っていない画像編集アプリを入れる。一覧は、さきほど自分で確かめた。", "yes": {"install_target": ["アプリ"], "standard_status": ["社内標準外"]}, "unknown": {}, "comparison": {}, "not_scored": []}
]}
```

## 付録2：運用メモ 7章に足す行

> | 2026-12-28 | Kazuhiro さんの判断（第103回報告）：要判断1は (A)（あおい役の保留用40件を承認。正解の第2案はサブエージェント（Claude Sonnet）で作り、513問中488問が一致、採点か結論の食い違いは6件、無作為の精読の乱数の種は 20261227）、要判断2は (A)（凍結コミット `5407b88` で保留評価を1回だけ流す。S2 の解除）。合格の条件は、すり抜け0件、かつ許可12件のうち6件以上。不合格なら締めずに、直さず報告して止まる。40件はどちらの場合も以後は開発用とする。K194〜K197 は採用 | Kazuhiro さんの判断 | 確定 |
> | 2026-12-28 | 保留用の2回流し止めの抜け道（`--resume` と別の作業場所の組み合わせ）は、保留評価の後に塞ぐ。流すときは手順で縛る | 凍結コミットのコードを変えない（S2） | 採用 |
