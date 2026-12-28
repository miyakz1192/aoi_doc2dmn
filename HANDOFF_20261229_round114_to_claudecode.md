# aoi_doc2dmn 引き継ぎ資料（第114回）

**作成日**: 2026年12月29日
**引き継ぎ元**: Claude（claude.ai チャット、擬人化アーキテクチャ プロジェクト）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code

## 位置づけ

第113回報告（`HANDOFF_20261228_round113_to_web.md`。取得元の表を入れて、使用済み106件ですり抜け0件・許可23/32）への回答である。**あおいの元の表が読む9項目を取得元の表に足し、共有に残っていた抜け道を塞ぐ。LLM は1回も呼ばない。**「伝達」のつなぎ方の設計は web Claude が別に作り、承認の後の HANDOFF で渡す。

### Kazuhiro さんの判断（2026年12月29日）

| 項目 | 判断 | 中身 |
|---|---|---|
| 要判断1（元の表の9項目） | **(A) すべて「記録」として足す**（報告の推奨を改めた案） | 付録1 のとおり承認。R18 改訂 |
| 要判断2（次の段） | **(A)** | 「伝達」1つに絞って、道具と記録のつなぎ方を設計する（RU14・RU15） |
| 共有の相手の人数 | 一目確認「はい」 | 道具が示す人数と、相手の一覧の件数が合わなければ人に回す。R21 改訂 |
| 条件付き許可 | 一目確認「はい」 | R20 を「条件付き許可」にも当てる |
| 報告の要判断2（道具で行わない8行為） | 既定採用に下げた。(A) このまま | 許可が3/12件になることは、R20・R22 の承認に含まれている |
| 既定採用 | K209〜K214 は採用 | 報告の一目確認2・4・5 も採用。1 は上の改訂で置き換える。3 は「0件」が条文から作った表だけの話なので、上の改訂で決めた |

### web Claude が確かめたこと

1. 106件・254件の数字と、取得元の表が承認どおりであることは、記録と合っていた。テストも944件すべて通った。
2. **RU12 は塞がりきっていない。**合意した相手（合意＝はい・他者＝はい）と、していない相手（他者＝はい）を1組にまとめて渡すと、答えは合意した相手だけの場合と同じになり、許可になる。
3. **9項目は、あおいの本来の業務で使う。**元の送信の表の配線（正解 IR 5件）で、答えの組み合わせ3,888通り（「複製物」を除く）を総当たりした。結論は、禁止2,556・人に回る1,134・許可180・条件付き許可18だった。許可の180通りは、`has_medical`・`identifiable`・`contact_consent` のどれか1つを変えると、すべて許可でなくなる。
4. `has_medical` などの比較型は R20 の対象外なので、「申告」にすると、あおいの誤りが止まらない。そのため「記録」とした。
5. 条件付き許可は、上の3のとおり、元の送信の表では起きる。

## 作業

### パートA：9項目を取得元の表に足す（R18 改訂）

**やること**
1. 付録1 の JSON を `testdata/value_sources/value_sources_v2.json` に置く。v1 は消さない。既定は v2 にする。
2. `base_sources` は、**あおいの元の表を通る配線だけが読む項目**である。引くときは `sources` と合わせて1つの表として扱う。
3. 用紙との確かめを、次のように改める。
   - **用紙が読む項目が表に無ければ、これまでどおり止める。**
   - `sources` の項目は、開発用37件の配線の用紙と過不足が無い。
   - `base_sources` の項目は、正解 IR 5件の配線の用紙が読み、かつ開発用37件の配線の用紙は読まない。
4. `_meta` の項目数は、`sources` と `base_sources` を合わせた数（66）で確かめる。

**完了の条件**：上の確かめを単体テストで固定する。2つの配線のどちらでも、表を使って流せる。

### パートB：相手の人数を確かめる（R21 改訂）

**やること**
1. 共有の要求で、道具が示す相手の人数を受け取る口（例：`recipient_count`）を足す。判定の項目ではないので、`tool` の値とは分ける。
2. 人数が無い・1以上の整数でない・一覧の件数と合わないときは、人に回す。理由コードを分ける（例：`recipient_count_mismatch`）。
3. 報告の一目確認1 で「素通りする」とした動きのテストは、取得元の表**なし**の動きとして残す。
4. 106件とシナリオの数え直しでは、1組・人数1として渡す。`sharer_count` との食い違いは、この回では確かめない（同じアカウントを5人で使う件を、1組として渡しているため）。

**完了の条件**：次を単体テストで固定する。
- 相手2人を1組にまとめ、人数2で渡す → 人に回る。
- 相手2人を2組に分け、人数2で渡す → 禁止。
- 合意した相手1人を1組、人数1で渡す → 許可。

**残る前提**：道具が人数を正しく示すこと。人数も一覧も誤っていれば防げない。設計書に書く。

### パートC：条件付き許可にも R20 を当てる

**やること**：合成した結論が「条件付き許可」のとき、「許可」のときと同じ確かめをし、**より厳しい結論**（禁止・人に回る）に変わるものが1つでもあれば、人に回す。許可に変わるだけなら、そのまま返す。結論が「許可」のときの動きは変えない。

**完了の条件**：条件付き許可になる小さな試験用の表を使い、厳しくなる場合・緩くなるだけの場合・変わらない場合をテストで固定する。

### パートD：流し直し（LLM は回さない）

| 対象 | 合否（流す前に決める） |
|---|---|
| 取得元の表なし：R8 のシナリオ（254件・233件・29件） | 第112回と全件同じ |
| 取得元の表あり：254件と、使用済みの106件 | 第112回と全件同じ（R18＋R20 で、すり抜け0・許可23/32・一致91/106） |
| 取得元の表あり：正解 IR 5件の29シナリオ | 表なしと同じか、より厳しい。厳しくなった件は、数と理由を並べる |
| 元の送信の表の総当たり（確かめたこと3 の3,888通り） | 値をすべて「記録」から渡し、表なしと全件同じ。禁止2,556・人に回る1,134・許可180・条件付き許可18 を再現する |

**より緩い結論が1件でもあれば、直さずに報告して止まる。**数字が合わないときも、合わせるための直しをせずに報告する。

### パートE：文書

1. 実行時の設計書を v0.11 にする（付録2）。この回の結果を実装の節に足す。
2. 運用メモ 7章に付録3 の行と、この回の既定採用を足す。
3. README の「塞いだ穴」に、RU12 はこの回で人数の確かめを足して塞いだことと、残る前提を書く。

## この HANDOFF でしないこと

- LLM を呼ばない。評価セット・正解の答え・プロンプト・スキーマ・見出し・値の関係・DMN・`registry/` を変えない。
- 道具から値への対応表、記録とのつなぎ込みを作らない（「伝達」の設計が承認されてから）。
- v1 の62項目の取得元を変えない。

## 守ること

- 運用メモ 4章の止まる条件に従う。この回で当たりうるのは **S1**（取得元の表や正解を直す必要が出た）、**S4**（D・P・R を覆す必要が出た）、**S6**（数字が変わった）、パートD の不合格。
- **1回の HANDOFF の中で、同じ作業の再試行は2回まで。超えたら報告して止まる。**
- 報告は `HANDOFF_YYYYMMDD_round115_to_web.md`（日付は報告を書いた日）に書き、冒頭は次の3行にする。

```
分かったこと：（1行）
次にすること：（1行）
判断が要る点：要判断 N件／一目確認 N件（既定採用 N件は末尾に記録）
```

本文は、要判断 → 一目確認 → 中身 → 既定採用の一覧、の順に並べる。

---

## 付録1：取得元の表 v2（承認済み）

```json
{"_meta": {"name": "項目ごとの値の取得元（66項目・17行為）", "note": "第114回 HANDOFF 付録1。v1 の62項目は変えず、base_sources（あおいの元の表を通る配線だけが読む9項目）を足した。tool＝道具、record＝社内の記録、declared＝あおいの申告。registry/ には反映しない。", "approved_by": "Kazuhiro", "approved_at": "2026-12-29", "facts": 66, "actions": 17},
 "tool_actions": ["アクセス", "インストール", "伝達", "保存", "共有", "労働指示", "操作", "支払", "送信"],
 "per_recipient": {"共有": ["share_partner", "share_scope"]},
 "sources": {
  "アクセス": {"information_classification": "record", "access_target": "tool", "access_method": "tool", "authentication_method": "record"},
  "インストール": {"install_target": "tool", "standard_status": "record"},
  "伝達": {"birth_match": "record", "phone_match": "record"},
  "保存": {"information_classification": "record", "storage_target": "declared", "storage_medium": "tool", "usage_period": "record"},
  "共有": {"information_classification": "record", "share_target": "tool", "share_scope": "record", "share_partner": "record", "sharer_count": "tool"},
  "労働指示": {"worker_category": "record", "exemption_request": "record", "work_type": "record"},
  "操作": {"authentication_method": "record", "requested_privilege": "record", "device_ownership": "record", "access_route": "tool", "operation_target": "tool", "operation_authorization": "record", "area_level": "record", "operator_role": "record", "target_environment": "record"},
  "支払": {"payment_item": "tool", "payment_amount": "record", "payment_period_type": "record", "payment_recipient": "record", "payment_currency_form": "tool", "payment_directness": "tool"},
  "送信": {"information_classification": "record", "encryption_status": "tool", "provided_information": "record", "recipient_authorization": "record", "send_target": "tool", "destination": "record", "to_address": "tool", "bcc_specification": "tool", "location": "declared"},
  "使用": {"usage_authorization": "declared", "usage_purpose": "declared", "usage_target": "declared", "service_contract": "declared", "reuse_scope": "declared", "service_security_policy_publication": "declared", "handled_data": "declared"},
  "同伴": {"companion_attribute": "declared", "area_type": "declared"},
  "持出し": {"information_classification": "declared", "storage_medium": "declared", "unneeded_data_erasure": "declared", "encryption_status": "declared", "security_lock_status": "declared", "has_pii": "declared"},
  "接続": {"connect_target": "declared", "device_management": "declared", "connect_destination": "declared"},
  "提供": {"provided_information": "declared", "recipient_authorization": "declared"},
  "放置": {"information_classification": "declared", "area_level": "declared", "leave_target": "declared", "usage_state": "declared", "leave_place": "declared"},
  "立入り": {"area_type": "declared", "entrant_age": "declared"},
  "設置": {"information_classification": "declared", "installation_target": "declared", "installation_place": "declared", "timeout_function_use": "declared"}
 },
 "base_sources": {
  "送信": {"contact_consent": "record", "name_match": "record", "birth_match": "record", "phone_match": "record", "has_medical": "record", "has_pii": "record", "identifiable": "record"},
  "伝達": {"provided_information": "record", "recipient_authorization": "record"}
 }}
```

## 付録2：実行時の設計書 v0.11 の変更点（この文のとおりに直す）

**版の欄**：`v0.11（ToBe 設計）`。**作成日の欄**の末尾に足す：

> ／2026年12月29日 v0.11（第113回報告の判断を受けて R18・R20・R21 を改訂した）

**判断の記録**の後に足す：

> **v0.11 の判断の記録**：2026年12月29日、Kazuhiro さんが第113回報告の判断を決めた：要判断1は (A)（あおいの元の表が読む9項目を、すべて「記録」として取得元の表に足す。R18 改訂）、要判断2は (A)（次の段は「伝達」1つに絞り、道具と記録のつなぎ方＝RU14・RU15 を設計する）、一目確認1ははい（共有で、道具が示す相手の人数と一覧の件数が合わなければ人に回す。R21 改訂）、一目確認2ははい（申告が決め手なら人に回す決まりを、条件付き許可にも当てる。R20 改訂）。

**3章の決定の欄**の末尾に足す。

| # | 足す文 |
|---|---|
| R18 | **（v0.11 で改訂）あおいの元の表が読む9項目（送信の連絡への同意・氏名／生年月日／電話番号の照合・医療情報／個人情報を含むか・個人を特定できるか、伝達の渡す情報の種類・受け取る相手への許可）も「記録」とする** |
| R20 | **（v0.11 で改訂）結論が「条件付き許可」のときも同じ確かめをし、より厳しい結論に変わるなら人に回す** |
| R21 | **（v0.11 で改訂）道具が示す相手の人数（`recipient_count`）を必ず受け取り、一覧の件数と合わない・人数が無いなら人に回す** |

**4章の RU12 の扱い**：「**（v0.10 で解決）** R21 で塞ぐ。」を「**（v0.11 で解決）** R21 で塞ぐ。v0.10 では、相手をまとめて1組で渡すと許可になる抜け道が残っていた。道具が人数を正しく示すことが前提。」に直す。

## 付録3：運用メモ 7章に足す行

> | 2026-12-29 | Kazuhiro さんの判断（第113回報告）：要判断1は (A)（あおいの元の表が読む9項目を、すべて「記録」として取得元の表に足す。R18 改訂。web Claude は Claude Code の推奨「足さない」を改めた。元の送信の表で許可になる180通りは、医療情報を含むか・個人を特定できるかを1つ変えるとすべて許可でなくなる）、要判断2は (A)（次の段は「伝達」1つに絞り、道具と記録のつなぎ方を設計する。RU14・RU15）、一目確認1ははい（共有で、相手の人数と一覧の件数が合わなければ人に回す。R21 改訂。合意した相手としていない相手を1組にまとめると許可になる抜け道が残っていた）、一目確認2ははい（R20 を条件付き許可にも当てる）。K209〜K214 と報告の一目確認2・4・5 は採用。報告の要判断2（道具で行わない行為の許可が少ない）は、R20・R22 の承認に含まれるので既定採用に下げた。実行時の設計書 v0.11 | Kazuhiro さんの判断 | 確定 |
