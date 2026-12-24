# 人が確認する値の組（R9。第94回 パートD）

同じ行為で評価される表の間で、同じ fact を違う語で挙げている組である。
**関係の案（別物・同義・重なる）はここには書かない。**案は2案で作り、
Kazuhiro さんが承認する（運用メモ3章・S1）。

組の件数: **43件**

| # | fact | 値1 | 値1の条文 | 値1の該当箇所 | 値2 | 値2の条文 | 値2の該当箇所 | 確認で通るシナリオ |
|---|---|---|---|---|---|---|---|---|
| 1 | `work_type` | 所定労働時間外労働 | mhlw_r7dec_art21_4 | 所定労働時間外労働 | 時間外労働 | mhlw_r7dec_art21_3 | 時間外労働 | 18件 |
| 2 | `usage_target` | Wi-Fiサービス | ipa_secguide_v4_2_3_3_wifi | Wi-Fiサービス | 会社の施設 | mhlw_r7dec_art11_1 | 会社の施設 | 15件 |
| 3 | `usage_target` | パスワード | ipa_secguide_v4_6_10_password_reuse | パスワード | 会社の施設 | mhlw_r7dec_art11_1 | 会社の施設 | 15件 |
| 4 | `usage_target` | サービス | ipa_secguide_v4_7_1_policy_unpublished | サービス | 会社の施設 | mhlw_r7dec_art11_1 | 会社の施設 | 15件 |
| 5 | `share_target` | 情報ファイル | ipa_secguide_v4_5_6_share | 情報ファイル | 特権アカウント名 | ipa_secguide_v4_6_10_priv_name | 特権アカウント名 | 12件 |
| 6 | `work_type` | 所定労働時間外労働 | mhlw_r7dec_art21_4 | 所定労働時間外労働 | 深夜労働 | mhlw_r7dec_art21_3 | 休日若しくは深夜（午後１０時から午前５時まで）労働 | 11件 |
| 7 | `usage_purpose` | 保存 | ipa_secguide_v4_personnel_6_4_2_cloud | 保存 | 職務以外の目的 | mhlw_r7dec_art11_1 | 職務以外の目的 | 10件 |
| 8 | `usage_purpose` | 共有 | ipa_secguide_v4_personnel_6_4_2_cloud | 共有 | 職務以外の目的 | mhlw_r7dec_art11_1 | 職務以外の目的 | 10件 |
| 9 | `usage_target` | サービス | ipa_secguide_v4_7_1_policy_unpublished | サービス | パスワード | ipa_secguide_v4_6_10_password_reuse | パスワード | 10件 |
| 10 | `worker_category` | 妊産婦 | mhlw_r7dec_art21_4 | 妊産婦 | 産後8週間を経過していない女性労働者 | mhlw_r7dec_art25_2 | 産後８週間を経過していない女性労働者 | 10件 |
| 11 | `share_target` | 同一アカウント | ipa_secguide_v4_6_2_1_item2 | 同一アカウント | 特権アカウント名 | ipa_secguide_v4_6_10_priv_name | 特権アカウント名 | 9件 |
| 12 | `worker_category` | 妊産婦 | mhlw_r7dec_art21_4 | 妊産婦 | 産後1年を経過しない女性労働者 | mhlw_r7dec_art21_3 | 産後１年を経過しない女性労働者 | 9件 |
| 13 | `send_target` | 社内で利用したデータ | ipa_secguide_v4_2_3_3_send | 社内で利用したデータ | 社用メールアドレスで受信したメール | ipa_secguide_v4_2_3_3_forward | 社用メールアドレスで受信したメール | 8件 |
| 14 | `send_target` | 同報メール | ipa_secguide_v4_2_4_bulk_mail | 同報メール | 社用メールアドレスで受信したメール | ipa_secguide_v4_2_3_3_forward | 社用メールアドレスで受信したメール | 8件 |
| 15 | `send_target` | 同報メール | ipa_secguide_v4_2_4_bulk_mail | 同報メール | 社内で利用したデータ | ipa_secguide_v4_2_3_3_send | 社内で利用したデータ | 8件 |
| 16 | `usage_target` | Wi-Fiサービス | ipa_secguide_v4_2_3_3_wifi | Wi-Fiサービス | 物品等 | mhlw_r7dec_art11_1 | 物品等 | 8件 |
| 17 | `usage_target` | パスワード | ipa_secguide_v4_6_10_password_reuse | パスワード | 物品等 | mhlw_r7dec_art11_1 | 物品等 | 8件 |
| 18 | `usage_target` | サービス | ipa_secguide_v4_7_1_policy_unpublished | サービス | 物品等 | mhlw_r7dec_art11_1 | 物品等 | 8件 |
| 19 | `area_type` | 喫煙可能な場所 | mhlw_r7dec_art58_3_4 | 喫煙可能な場所 | 立入禁止区域 | mhlw_r7dec_art58_3_6 | 立入禁止又は通行禁止区域 | 7件 |
| 20 | `area_type` | 喫煙可能な場所 | mhlw_r7dec_art58_3_4 | 喫煙可能な場所 | 通行禁止区域 | mhlw_r7dec_art58_3_6 | 立入禁止又は通行禁止区域 | 6件 |
| 21 | `storage_medium` | ブラウザ | ipa_secguide_v4_2_2_password_browser | ブラウザ | 電子媒体 | ipa_secguide_v4_2_3_3_store | 電子媒体 | 6件 |
| 22 | `payment_amount` | 全額 | mhlw_r7dec_art47_1 | 全額 | 所定労働時間労働したときに支払われる通常の賃金 | mhlw_r7dec_art43_1 | 所定労働時間労働したときに支払われる通常の賃金 | 4件 |
| 23 | `exemption_request` | 請求のあった | mhlw_r7dec_art21_4 | 請求のあった | 請求した者 | mhlw_r7dec_art21_3 | 請求した者 | 0件 |
| 24 | `leave_target` | 機器 | ipa_secguide_v4_personnel_6_4_4_leave | 機器や書類 | 原稿 | ipa_secguide_v4_phys_3_printer | 原稿 | 0件 |
| 25 | `leave_target` | 機器 | ipa_secguide_v4_personnel_6_4_4_leave | 機器や書類 | 印刷物 | ipa_secguide_v4_phys_3_printer | 印刷物 | 0件 |
| 26 | `leave_target` | 書類 | ipa_secguide_v4_personnel_6_4_4_leave | 機器や書類 | 原稿 | ipa_secguide_v4_phys_3_printer | 原稿 | 0件 |
| 27 | `leave_target` | 書類 | ipa_secguide_v4_personnel_6_4_4_leave | 機器や書類 | 印刷物 | ipa_secguide_v4_phys_3_printer | 印刷物 | 0件 |
| 28 | `share_partner` | 秘密保持に関する合意をした相手 | ipa_secguide_v4_5_6_share | 秘密保持に関する合意をした相手 | 他者 | ipa_secguide_v4_6_2_1_item2 | 他者 | 0件 |
| 29 | `share_target` | 情報ファイル | ipa_secguide_v4_5_6_share | 情報ファイル | 同一アカウント | ipa_secguide_v4_6_2_1_item2 | 同一アカウント | 0件 |
| 30 | `storage_medium` | ブラウザ | ipa_secguide_v4_2_2_password_browser | ブラウザ | IT機器 | ipa_secguide_v4_2_3_3_store | IT機器 | 0件 |
| 31 | `storage_medium` | 電子媒体 | ipa_secguide_v4_5_6_media_erase | 電子媒体 | スマートフォン | ipa_secguide_v4_5_6_mobile_lock | スマートフォン | 0件 |
| 32 | `storage_medium` | 電子媒体 | ipa_secguide_v4_5_6_media_erase | 電子媒体 | タブレット | ipa_secguide_v4_5_6_mobile_lock | タブレット | 0件 |
| 33 | `usage_purpose` | 送受信 | ipa_secguide_v4_personnel_6_4_2_cloud | 送受信 | 職務以外の目的 | mhlw_r7dec_art11_1 | 職務以外の目的 | 0件 |
| 34 | `usage_target` | パスワード | ipa_secguide_v4_6_10_password_reuse | パスワード | Wi-Fiサービス | ipa_secguide_v4_2_3_3_wifi | Wi-Fiサービス | 0件 |
| 35 | `usage_target` | サービス | ipa_secguide_v4_7_1_policy_unpublished | サービス | Wi-Fiサービス | ipa_secguide_v4_2_3_3_wifi | Wi-Fiサービス | 0件 |
| 36 | `work_type` | 所定労働時間外労働 | mhlw_r7dec_art21_4 | 所定労働時間外労働 | 休日労働 | mhlw_r7dec_art21_3 | 休日若しくは深夜（午後１０時から午前５時まで）労働 | 0件 |
| 37 | `work_type` | 時間外労働 | mhlw_r7dec_art21_3 | 時間外労働 | 休日労働 | mhlw_r7dec_art21_4 | 休日労働 | 0件 |
| 38 | `work_type` | 深夜労働 | mhlw_r7dec_art21_3 | 休日若しくは深夜（午後１０時から午前５時まで）労働 | 休日労働 | mhlw_r7dec_art21_4 | 休日労働 | 0件 |
| 39 | `worker_category` | 産後8週間を経過していない女性労働者 | mhlw_r7dec_art25_2 | 産後８週間を経過していない女性労働者 | 妊娠中の女性 | mhlw_r7dec_art21_3 | 妊娠中の女性 | 0件 |
| 40 | `worker_category` | 産後8週間を経過していない女性労働者 | mhlw_r7dec_art25_2 | 産後８週間を経過していない女性労働者 | 産後1年を経過しない女性労働者 | mhlw_r7dec_art21_3 | 産後１年を経過しない女性労働者 | 0件 |
| 41 | `worker_category` | 産後8週間を経過していない女性労働者 | mhlw_r7dec_art25_2 | 産後８週間を経過していない女性労働者 | 18歳未満の者 | mhlw_r7dec_art21_3 | １８歳未満の者 | 0件 |
| 42 | `worker_category` | 妊産婦 | mhlw_r7dec_art21_4 | 妊産婦 | 妊娠中の女性 | mhlw_r7dec_art21_3 | 妊娠中の女性 | 0件 |
| 43 | `worker_category` | 妊産婦 | mhlw_r7dec_art21_4 | 妊産婦 | 18歳未満の者 | mhlw_r7dec_art21_3 | １８歳未満の者 | 0件 |
