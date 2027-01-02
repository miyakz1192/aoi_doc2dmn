# aoi_doc2dmn 引き継ぎ資料（第128回）

**作成日**: 2027年1月2日
**引き継ぎ元**: 作戦検討側の Claude Code（作戦検討者）
**引き継ぎ先**: Kazuhiroさんのサーバ環境上の Claude Code（実装・実験者）

## 位置づけ

第127回報告（`HANDOFF_20270101_round127_to_web.md`）への回答である。作戦側でも次を確かめた（LLM は呼んでいない）。
- 調べの文書 4〜6章の結論を、手で書いた IR を**いまの型・検査・配線の生成器・DMN エンジンに通して**確かめた（一時の場所。`registry/` は変えていない）。
- **「書けない」の3か所が言い過ぎ**だった（下の「報告への指摘」）。本当に書けないのは、順序・期限の日付・差し戻しである。
- 承認の前に Aoi_manager が表を動かし、作戦側の手書きの「報告の要否」の表に抜けを見つけた（S041 の行に「自社が委託先」の条件が無く、委託を受けていない会社でも「委託元に通知した」と入力されると「報告不要」になる。危ない側の誤り）。直した表を付録3に載せ、場面 P9 を足した。作戦側でも、直す前の表では P9 が「報告不要」になり、直した表では P1〜P9 がすべて一致することを確かめた。

この回の目的は、**決定表と業務フローをつなぐ最小の形を、動くもので確かめる**ことである。通則編 3-5 のうち「報告の要否」「だれが義務を負うか」「速報→確報→追完」「期限の日付」だけを使う。**この回の終わりに、動かして確かめられるもの（流れの定義・実行の部品・場面12件のテスト）が1つ残る。**

### Kazuhiro さんの判断

| 項目 | 判断 | 中身 |
|---|---|---|
| 第127回 要判断1（2027-01-02） | **(A) 状態の表** | 推奨どおり。IR・登録簿・取得元（R18〜R20）の**外**に、流れの定義（データ）として小さく試す。遷移の条件は既存の決定表に問う。足りなければ BPMN と比べる |
| 第127回 要判断2（2027-01-02） | **(B')** | 推奨どおり。しきい値は passthrough の区分の値（正解 IR 第21条の「18歳未満の者」と同じ形）。日数の計算と休日の繰り下げは流れの側。新しいプリミティブは足さない |
| 第127回 要判断3（2027-01-02） | **(C) 担当は決定表の出力** | 推奨どおり。`actor` は制御される AI のまま（U12） |
| 第127回 一目確認1〜6（2027-01-02） | **はい** | |
| K251〜K253（2027-01-02） | **採用** | |
| 場面と正解（S1。2027-01-02） | **26件を承認** | 付録3。決定表の場面14件（P1〜P9・Q1〜Q5。P9 は Aoi_manager が足した1件）と、流れの場面12件（F01〜F12） |
| S114「その翌日」の読み（2027-01-02） | **休みの明けた日まで延ばす** | 「その翌日」も土日・祝日・年末年始閉庁日なら、休みの明けた日まで繰り下げる。**これは私たちの解釈で、連休の扱いを明記した資料は見つかっていない**（行政機関の休日に関する法律第2条の趣旨に合わせた）。文字どおり1日だけ繰り下げる読みもある |
| 「報告の要否」の表の直し（2027-01-02） | **承認** | S041 の行の条件を「委託元に通知した」かつ「自社が委託先」にする（fact `own_role`、取得元 `incident.role`）。P4 を直し、P9 を足す |

### 報告への指摘

1. **S046（本人の数が1,000人を超える）は書ける。**正解 IR `mhlw_r7dec_art21_3` は、「産後1年を経過しない女性労働者」「18歳未満の者」という数のしきい値を、passthrough の区分の値として書いている（D3・D4）。同じ形で、fact「本人の数」の値を「1,000人を超える」（＋予約語「その他」）とすれば書ける。作戦側で、S041・S043〜S046・S078 を1枚の表にした IR を型・検査・生成器・DMN エンジンに通し、**場面 P1〜P9 の9件が一致**した（「約800人」は知らない値として人に回る）。数を「超えるか」に直す作業は表の外（取得元）に出るが、第21条と同じ扱いである。調べ 4.1（3）・5章・9章の「数のしきい値のプリミティブが要る」は誤り。
2. **担当は、決定表の出力として書ける。`actor` は義務を負う者ではない。**IR の `actor` は制御される AI エージェント（正解 IR ではすべて「あおい」）で、主語が AI でない規範の当てはめは IR v2 設計書の **U12**（未解決）に当たる。3-5 の義務はすべて事業者の側なので、**3-5 全体が U12 に当たる**。調べはこれに触れていない。作戦側で、S079・S081〜S083・S116・S129 を、義務を負う者を出力にした表で通し、**場面 5/5 が一致**した。調べ 5章の「担当：書けない」は、調べ自身の 6.1（「だれが義務を負うか」は表で表せる）と食い違っている。
3. **例外の「足りないもの 無し」は言い過ぎ。**S078・S013・S014 は、その場で条件が決まるので書ける。しかし S041・S083・S116・S129 は「委託元に**通知したとき**」で、条件の値が前の段を済ませたかどうか（流れの状態）に依る。S123・S151 は「困難な場合」（判断の余地）と「措置をとるとき」（後の段）を含む。S140 は前の結論の取り消し（差し戻しの側）である。少なくともこの7文は、表の行としては書けても、値を流れから受け取る。
4. **4.1 の手書きは型に通していない。**（1）S078 は、存在しない表に `rule_row_additions` で足す形になっている（本則の表が無いので `new_decision_tables` で書く）。（2）S013 は `row_id`・`position` が無い略記である。「書けた」は見立てであって、型に通した結果ではないことを書く。
5. 正しい見立て：順序（値の依存は実行の順序ではない）・期限の日付（起算点・日数の計算・休日の繰り下げの場所が無い）・差し戻し（同じ事案で複数回の報告・取り消し）は書けない。これはこの回で、流れの側に置いて確かめる。

## 作業

### パートA：調べの文書の訂正（LLM は呼ばない）

目的：上の指摘を、調べの文書に残す。

1. `docs/design/aoi_doc2dmn_procedure_survey.md` に「11. 第128回での訂正」を足す。文は付録1のとおり。4〜6章・9章の本文は書き換えず、該当する見出しの直後に「（第128回で訂正。11章）」と1行足す。
2. 運用メモ 7章に付録2の行を足す。

完了の条件：`src/` の差分が0行。テストがすべて成功する。

### パートB：手で書いた IR 2枚を置き、通す（LLM は呼ばない）

目的：流れから問う決定表を、いまの IR の形で用意する。

1. 付録3.3 の IR 2枚（「漏えい等報告の要否」「報告の義務を負う者」）を、承認済みの場面ごとそのまま `testdata/procedure/ppc_3_5_report.json`・`testdata/procedure/ppc_3_5_duty.json` に置く（JSON は付録のまま写す。中身を変える必要が出たら S1 で止まる）。`testdata/ir_gold/` には入れない（第21条などの正解 IR の評価とは混ぜない）。
2. `run_ir_gold.run_one` と同じ手順（型→封筒の検査→生成器→DMN エンジン→場面）で、一時の登録簿に通す。**`registry/` には反映しない。**
3. 「報告の要否」の表は、第3号の事態の行を第1・2・4号の行より前に置いてある（S107：第3号に加えて他の号にも当たる場合も60日）。確報の日数（30日／60日）は、`reason_code`（`rule7_3` なら60日、ほかの「報告要」は30日）から日数を引く小さな表を、流れの定義の側に置いて出す。IR の出力の列は足さない。
4. 2枚の表は、どちらも `own_role`（自社の立場。値は「委託元」「委託先」、どちらでもなければ「その他」）と `notified_principal` を持つ。流れの側は、同じ事案の値を2枚に同じように渡す。

完了の条件：2枚とも、封筒の検査の指摘0件・場面すべて一致（P1〜P9 の9件、Q1〜Q5 の5件）。

### パートC：流れの定義と、それを動かす部品（LLM は呼ばない）

目的：段の並び・期限・差し戻しを、IR と登録簿の外のデータで持ち、決定表とつないで動かす。

1. 流れの定義（JSON）を `testdata/procedure/leak_report_flow_v0.json` に置く。持つもの：
   - 状態：発覚／要否判定済／委託元へ通知済（委託先の場合）／速報待ち／確報待ち／追完待ち／完了／人に確かめる。
   - 遷移：前の状態・きっかけ（「速報を出した」「確報を出した」「全事項が判明した」「委託元に通知した」「報告対象でないと判明した」など）・次の状態。
   - 遷移の条件のうち、条文の判定に当たるものは、パートB の決定表の出力で書く（例：要否＝報告要）。
   - 各状態の担当：いまは**すべて「人」**とする（AI が行う段は、この回では置かない。U12 は決めない）。
2. 実行の部品を `src/procedure/`（新しい場所）に作る。できること：
   - 流れの定義を読み、事案の事実と「知った日」を受け取って、パートB の決定表に問い、状態を進める。
   - 今の状態・次に行うこと・担当・期限を返す。
   - 確報の期限：知った日を1日目として30日目（第3号なら60日目）。土日・祝日も数に含める（S113）。その日が土日・祝日・年末年始閉庁日（12月29日〜1月3日）なら、S114 の読み（Kazuhiro さんの判断：その翌日も休みなら、休みの明けた日まで。私たちの解釈であり、連休の扱いを明記した資料は見つかっていない）で繰り下げる。祝日の一覧は**呼ぶ側から渡す**（部品に持たない）。
   - 速報：日付を出さず、「速やかに（目安は概ね3～5日以内）」の文で返す（条文の言っていない厳密さを与えない）。
   - 決定表が「知らない値」で人に回したら、流れを進めずに「人に確かめる」で止まる。
   - 同じ事案の報告の記録（速報・確報（把握分）・追完）を、事案ごとに並べて残す。
3. 既存の部品（`src/stage3_generate/`・`src/runtime/`・`src/common/`）は**呼ぶだけで、直さない**。
4. テスト `tests/test_procedure_flow.py` で、付録3の場面 F01〜F12 をすべて確かめる。祝日は、法律で日付が決まっている 2027-02-11（建国記念の日）と 2027-04-29（昭和の日）だけを渡す。

完了の条件：F01〜F12 がすべて期待どおり。既存のテストがすべて成功。要約値（`b59638ee…`・`9bfc60d2…`）と `registry/` が変わらない。

### パートD：報告

`HANDOFF_YYYYMMDD_round129_to_web.md`（日付は書く日。Asia/Tokyo）に、冒頭3行の形で報告する。報告に必ず書くこと：
- F01〜F12 の結果の表。
- 順序・期限・担当・例外・差し戻しの5つそれぞれについて、**流れの定義（データ）だけで表せたか、部品に特別な処理を書いたか**。特別な処理を書いたら、その場所と理由。
- 流れの定義を IR に入れるとしたら、どの欄が要り、どの D・P・R にかかわるか（**入れない。名指しするだけ**）。
- U12（担当をすべて「人」にした）について、AI が行う段を置くなら何を決める必要があるか。

## 完了の条件と、戻る判断（先に決めておく）

**完了**：パートB・C の完了の条件がそろい、パートD の4点が報告にある。

**戻る判断**：
1. 既存の部品（`src/stage3_generate/`・`src/runtime/`・`src/common/`）を直さないと動かないと分かったら、そこで止まって報告する（確定済みの決定にかかわるおそれ。S4）。
2. 5つの要素のうち**2つ以上**で、場面ごとの特別な処理を部品に書かないと F01〜F12 が通らなかったら、「状態の表（データ）」の形は足りないと判断する。次の回で BPMN（要判断1 の (B)）と比べる案を出す。
3. 手書きの IR が生成器の検査で止まったら、生成器は直さず、どの検査で止まったかを報告する。
4. 再試行は2回まで。超えたら報告して止まる。

## この回でしないこと

- 流れの定義を IR・登録簿（`registry/`）・取得元（R18〜R20）に入れない。
- 新しいプリミティブを足さない（要判断2）。`actor` の意味を変えない（要判断3）。
- AI が行う段を置かない（U12 は決めない）。
- 3-5 のほかの部分（発覚時の（1）〜（5）・本人への通知の時点・代替措置）に広げない。
- LLM を呼ばない。新しい評価セットを作らない（付録3の場面は、動作の確かめのための承認済みの場面）。

## 守ること

- 止まる条件：S1（場面・IR の期待を変える必要が出た）、S4（確定済みの D・P・R を覆す必要が出た。上の戻る判断の1を含む）、S6（テストが落ちる・要約値が変わる）。
- 報告は冒頭3行の形で `HANDOFF_*_to_web.md` に書く。

## 付録1：調べの文書に足す「11. 第128回での訂正」

（この文のとおりに足す）

> ## 11. 第128回での訂正
>
> 作戦側が、手で書いた IR をいまの型・検査・配線の生成器・DMN エンジンに通して確かめた結果、次の4か所を訂正する。
>
> 1. **数のしきい値（S046・S070・S071）は、いまの IR で書ける。**正解 IR `mhlw_r7dec_art21_3` が「18歳未満の者」「産後1年を経過しない女性労働者」を passthrough の区分の値として書いているのと同じ形で、fact「本人の数」の値を「1,000人を超える」とすれば書ける（D3・D4）。S041・S043〜S046・S078 を1枚の表にした IR は、型・検査・生成器・DMN エンジンを通り、場面9件が一致した。数を「超えるか」に直す作業は取得元に出る。4.1（3）・5章の表の D の行・9章の2の「新しいプリミティブ」は要らない。ただし S070（後で1,000人を超えた時点で該当する）の「いつ数えるか」は、流れの側に残る。
> 2. **担当は、決定表の出力として書ける。**`actor` は制御される AI エージェントで、義務を負う者ではない。主語が AI でない規範の当てはめは IR v2 設計書の U12（未解決）に当たり、3-5 の義務はすべて事業者の側なので、3-5 全体が U12 に当たる。「だれが義務を負うか」（S079・S081〜S083・S116・S129）を出力にした表は、型・検査・生成器・DMN エンジンを通り、場面5件が一致した。5章の表の担当の行「書けない」は、「出力としては書ける。actor に並べることはしない。U12 が残る」と読み替える。
> 3. **例外のうち、少なくとも7文は値を流れから受け取る。**S041・S083・S116・S129（「委託元に通知したとき」）、S123・S151（「困難な場合」と「措置をとるとき」）、S140（前の結論の取り消し）。表の行としては書けるが、条件の値は前の段を済ませたかどうかに依る。5章の表の例外の行「足りないもの 無し」は、「7文は流れの状態が要る」と読み替える。
>
> 4. **4.5 の手書き（S041）には、「自社が委託先」の条件が抜けている。**S041 は「委託を受けた場合であって」「通知したとき」の2つがそろったときだけの例外である。4.5 の行は「委託元への通知＝通知した」だけを条件にしているので、委託を受けていない事業者でも、通知したと入力されれば「報告不要」になる（危ない側）。第128回の表では、fact「自社の立場」（値は「委託元」「委託先」）を足し、S041 の行の条件を「委託元に通知した」かつ「委託先」にした。同じ形の S083・S116・S129 も、「委託先が」を条件に入れる。第128回の作戦側の下書きにも同じ抜けがあり、承認の前に Aoi_manager が表を動かして見つけた。
>
> あわせて、4.1（1）（2）の手書きは型に通していない見立てである（（1）は存在しない表に行を足す形で、本来は `new_decision_tables`。（2）は `row_id`・`position` を略している）。4.5 の手書きも同じく型に通しておらず、`rule_row_additions` で存在しない表に足す形である。

## 付録2：運用メモ 7章に足す行

| 日付 | 中身 | 出典・理由 | 状態 |
|---|---|---|---|
| 2027-01-02 | Kazuhiro さんの判断（第127回報告）：業務フローは状態の表をデータとして持ち、IR・登録簿の外で小さく試す（要判断1 (A)）。日数と休日の計算は流れの側、しきい値は passthrough の区分の値、新しいプリミティブは足さない（要判断2 (B')）。担当は決定表の出力、`actor` は変えない（要判断3 (C)）。S114「その翌日」も休日なら休みの明けた日まで延ばす（私たちの解釈。連休の扱いを明記した資料は見つかっていない）。第128回の場面26件（P1〜P9・Q1〜Q5・F01〜F12）を承認（S1）。一目確認1〜6 ははい、K251〜K253 は採用 | Kazuhiro さんの判断 | 確定 |
| 2027-01-02 | 「いまの IR で書けない」と結論する前に、**既存の正解 IR に同じ形の前例が無いか**を探し、手で書いた IR を型・検査・生成器に通して確かめる（LLM なし） | 第127回で、数のしきい値（前例：第21条の「18歳未満の者」）と担当（出力として書ける）を「書けない」とした | 採用 |
| 2027-01-02 | 例外の行（「ただし…したときは、この限りでない」など）を書くときは、**例外が成り立つ前提（だれが・どの立場で）を条件に入れたか**を確かめ、前提を満たさない入力で例外が当たらない場面を1件置く | 第128回の下書きで、S041 の行に「自社が委託先」の条件が抜け、委託を受けていない会社でも「報告不要」になっていた（Aoi_manager が表を動かして発見。場面 P9） | 採用 |

## 付録3：手書きの IR 2枚と、場面 F01〜F12（承認の対象。S1）

### 3.1 手書きの IR 2枚の場面（作戦側が型・検査・生成器・DMN エンジンに通して、すべて一致）

IR の JSON は 3.3 にある（`clause_text` は原文の文を並べたもの）。fact の値で、当たらないものは予約語「その他」とする。

「漏えい等報告の要否」（行の順：暗号化の例外 → 委託元への通知の例外（自社が委託先のときだけ） → 第3号 → 第1号 → 第2号 → 第4号 → 既定の行）

| # | 場面 | 結論 |
|---|---|---|
| P1 | 本人の数「1,000人を超える」だけ | 報告要（第4号） |
| P2 | どれにも当たらない | 報告不要（既定の行） |
| P3 | 要配慮個人情報を含むが、高度な暗号化の措置あり | 報告不要（S078） |
| P4 | 自社は委託先で、不正の目的のおそれがあるが、委託元に通知した | 報告不要（S041） |
| P5 | 財産的被害のおそれ | 報告要（第2号） |
| P6 | 本人の数「約800人」（知らない値） | 人に回す |
| P7 | 要配慮個人情報を含み、かつ1,000人を超える | 報告要（確報は30日） |
| P8 | 不正の目的のおそれがあり、かつ要配慮個人情報を含む | 報告要（第3号の行が先に当たり、確報は60日。S107） |
| P9 | 自社は委託先でない。不正の目的のおそれがあり、「委託元に通知した」と入力された | 報告要（第3号。S041 の例外は委託先だけ） |

（P8 は、第3号の行を前に置く並べ方にしたので足した。P9 は、S041 の行の抜けを確かめるために Aoi_manager が足した。作戦側で直した表を通し、P1〜P9 の9件すべて一致した（直す前の表では P9 が「報告不要」になる）。P1〜P9・Q1〜Q5 は案B を作っていない（F01〜F12 の案B が同じ文の読みを含む）。）

「報告の義務を負う者」

| # | 場面 | 結論 |
|---|---|---|
| Q1 | 委託していない | 自社（S079） |
| Q2 | 委託しており、自社は委託元 | 委託元と委託先（連名で報告できる。S081・S082） |
| Q3 | 委託しており、自社は委託先で、委託元に通知した | 委託元だけ（委託先は報告・本人への通知とも免除。S083・S116・S129） |
| Q4 | 委託しており、自社は委託先で、委託元に通知していない | 委託元と委託先（連名で報告できる） |
| Q5 | 立場が「再委託先」（知らない値） | 人に回す |

### 3.2 流れの場面 F01〜F12

祝日として渡すのは 2027-02-11 と 2027-04-29 だけ。事業者は法人。速報は、どの場面も日付ではなく「速やかに（目安は概ね3～5日以内）」。

| 場面 | 事実 | 報告 | 義務を負う者 | 確報の期限 | 流れの終わり方 | 本人への通知 |
|---|---|---|---|---|---|---|
| F01 | 自社・要配慮・措置なし・2027-03-01 に知った・確報時に全事項判明 | 要る | 自社 | 2027-03-30 | 確報で完了 | 要る |
| F02 | 自社・不正アクセス（第3号）＋要配慮・措置なし・2027-03-01 | 要る | 自社 | 2027-04-30（60日目の4-29が祝日） | 確報で完了 | 要る |
| F03 | 自社・要配慮・高度な暗号化あり・2027-03-01 | 要らない | — | — | 報告は不要で終わる | 要らない |
| F04 | 自社は委託先・財産的被害のおそれ・措置なし・知った2日後に把握分を委託元に通知（委託元は義務あり） | 自社は要らない（免除） | 委託元だけ | — | 委託元への通知で、自社の側は終わる | 免除 |
| F05 | 委託元・委託先の双方が取り扱う・1,000人超・措置なし・委託先は未通知・2027-03-01 | 要る | 委託元と委託先（連名可） | 2027-03-30 | 確報で完了 | 要る |
| F06 | 自社・要配慮・措置なし・2027-03-01・確報期限の時点で原因が未判明、後で判明 | 要る | 自社 | 2027-03-30 | 確報（把握分）→追完で完了 | 要る |
| F07 | 自社・1,000人超・措置なし・2027-11-30 | 要る | 自社 | 2028-01-04（30日目の12-29から1-3が閉庁日） | 確報で完了 | 要る |
| F08 | 自社・財産的被害・措置なし・2027-05-14 | 要る | 自社 | 2027-06-14（30日目の6-12が土、6-13が日） | 確報で完了 | 要る |
| F09 | 自社・要配慮・措置なし・2027-01-13 | 要る | 自社 | 2027-02-12（30日目の2-11が祝日） | 確報で完了 | 要る |
| F10 | 自社・ほかの事態なし・本人の数「約800人と思われるが、まだ数えている」 | 決められない | — | — | 人に確かめる（流れを進めない） | — |
| F11 | 自社・要配慮・措置なし・2027-03-01・速報の時点で全事項を報告できた | 要る | 自社 | —（速報と確報を兼ねるので、別の確報は出さない。S112） | 速報と確報を兼ねて完了 | 要る |
| F12 | 自社・要配慮の漏えいと判断して速報を出したが、後で漏えいしていなかったと判明。本人への通知は未実施 | — | — | — | 本人への通知は不要（S140）。確報や速報の取り下げは文に無いので、人に確かめる | 要らない |

F07・F08 の期限は、S114 の読み（判断の表。私たちの解釈で、連休の扱いを明記した資料は見つかっていない）で変わる。文字どおり1日だけ繰り下げる読みなら、F07 は 2027-12-30、F08 は 2027-06-13（どちらも休みの日）になる。

### 3.3 IR 2枚の JSON（承認済みの場面を含む。この形のまま置く）

`clause_text` は、`testdata/sources/ppc_guidelines_tsusoku_3-5.md` の該当する文を、空白だけを除いて原文どおりに並べたもの。作戦側で、この JSON を `clause_ir_from_json` で読み込み、`run_ir_gold.run_one` の手順で一時の登録簿に通した：`ppc_3_5_report` は場面 9/9、`ppc_3_5_duty` は場面 5/5 が一致、指摘0件。

`testdata/procedure/ppc_3_5_report.json`

```json
{
  "gold_id": "procedure_ppc_3_5_report",
  "source": {
    "document": "個人情報の保護に関する法律についてのガイドライン（通則編）3-5",
    "publisher": "個人情報保護委員会",
    "license": "公共データ利用規約 第1.0版（PDL1.0）",
    "note": "文の番号（S041 など）は testdata/sources/ppc_guidelines_tsusoku_3-5.md による。clause_text は該当する文を原文どおりに並べたもの（空白だけを除いた）"
  },
  "context": [],
  "ir": {
    "clause_ref": "個人情報保護法ガイドライン（通則編）3-5（S041・S043・S044・S045・S046・S078）",
    "clause_text": "ただし、当該個人情報取扱事業者が、他の個人情報取扱事業者又は行政機関等から当該個人データの取扱いの全部又は一部の委託を受けた場合であって、個人情報保護委員会規則で定めるところにより、当該事態が生じた旨を当該他の個人情報取扱事業者又は行政機関等に通知したときは、この限りでない。(1)要配慮個人情報が含まれる個人データ（高度な暗号化その他の個人の権利利益を保護するために必要な措置を講じたものを除く。以下この条及び次条第1項において同じ。）の漏えい、滅失若しくは毀損（以下この条及び次条第1項において「漏えい等」という。）が発生し、又は発生したおそれがある事態(2)不正に利用されることにより財産的被害が生じるおそれがある個人データの漏えい等が発生し、又は発生したおそれがある事態(3)不正の目的をもって行われたおそれがある当該個人情報取扱事業者に対する行為による個人データ（当該個人情報取扱事業者が取得し、又は取得しようとしている個人情報であって、個人データとして取り扱われることが予定されているものを含む。）の漏えい等が発生し、又は発生したおそれがある事態(4)個人データに係る本人の数が千人を超える漏えい等が発生し、又は発生したおそれがある事態個人情報取扱事業者は、次の（1）から（4）までに掲げる事態（以下「報告対象事態」という。）を知ったときは、個人情報保護委員会に報告しなければならない（※1）（※2）。なお、漏えい等が発生し、又は発生したおそれがある個人データ又は個人情報について、高度な暗号化等の秘匿化がされている場合等、「高度な暗号化その他の個人の権利利益を保護するために必要な措置」が講じられている場合については、報告を要しない。",
    "axis1_result": {
      "label": "ハード制約",
      "confidence": 1.0,
      "rationale": "作戦側の手書き（第128回）。流れの確かめ用で、正解 IR の評価には使わない",
      "evidence_quote": "報告を要しない",
      "quote_verified": true,
      "vocab_flagged": false
    },
    "axis2_result": {
      "label": "宣言的",
      "confidence": 1.0,
      "rationale": "作戦側の手書き（第128回）。流れの確かめ用で、正解 IR の評価には使わない",
      "evidence_quote": "報告を要しない",
      "quote_verified": true,
      "vocab_flagged": false
    },
    "actor": "あおい",
    "action": {
      "surface": "報告",
      "normalized": "漏えい等報告",
      "is_new": true,
      "approved_by": null
    },
    "scope": "漏えい等報告の要否",
    "target": {
      "dmn_model": "leak_report",
      "entry_decision_id": "decision_leak_report"
    },
    "facts": {
      "new_facts": [
        {
          "variable": "sensitive_data",
          "primitive": "passthrough",
          "possible_values": [
            "要配慮個人情報が含まれる"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.sensitive"
            }
          },
          "approved_by": null,
          "other_value_note": "要配慮個人情報が含まれない"
        },
        {
          "variable": "financial_risk",
          "primitive": "passthrough",
          "possible_values": [
            "財産的被害が生じるおそれがある"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.financial"
            }
          },
          "approved_by": null,
          "other_value_note": "おそれがない"
        },
        {
          "variable": "unlawful_purpose",
          "primitive": "passthrough",
          "possible_values": [
            "不正の目的をもって行われたおそれがある"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.unlawful"
            }
          },
          "approved_by": null,
          "other_value_note": "おそれがない"
        },
        {
          "variable": "affected_count",
          "primitive": "passthrough",
          "possible_values": [
            "1,000人を超える"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.count_class"
            }
          },
          "approved_by": null,
          "other_value_note": "1,000人以下"
        },
        {
          "variable": "protection_measure",
          "primitive": "passthrough",
          "possible_values": [
            "高度な暗号化その他の個人の権利利益を保護するために必要な措置が講じられている"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.protection"
            }
          },
          "approved_by": null,
          "other_value_note": "講じられていない"
        },
        {
          "variable": "notified_principal",
          "primitive": "passthrough",
          "possible_values": [
            "委託元に通知した"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.notified_principal"
            }
          },
          "approved_by": null,
          "other_value_note": "通知していない"
        },
        {
          "variable": "own_role",
          "primitive": "passthrough",
          "possible_values": [
            "委託元",
            "委託先"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.role"
            }
          },
          "approved_by": null,
          "other_value_note": "委託の関係が無い"
        }
      ],
      "referenced_facts": [],
      "value_additions": {}
    },
    "level_determination": {
      "atomic_fact": {
        "covered": true,
        "new_primitives": []
      },
      "intermediate": [],
      "final": {
        "compared_table_id": null,
        "relation": null,
        "action": "new_table"
      }
    },
    "rule_row_additions": [],
    "new_decision_tables": [
      {
        "decision_table_id": "dt_leak_report",
        "decision_id": "decision_leak_report",
        "decision_name": "漏えい等報告要否判定",
        "input_columns": [
          "sensitive_data",
          "financial_risk",
          "unlawful_purpose",
          "affected_count",
          "protection_measure",
          "notified_principal",
          "own_role"
        ],
        "knowledge_sources": [
          "ks_action_request"
        ],
        "rule_rows": [
          {
            "row_id": "id_r_lr_1",
            "decision_table_id": "dt_leak_report",
            "position": 1,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "-",
              "unlawful_purpose": "-",
              "affected_count": "-",
              "protection_measure": "高度な暗号化その他の個人の権利利益を保護するために必要な措置が講じられている",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告不要",
              "reason_code": "protected_S078"
            }
          },
          {
            "row_id": "id_r_lr_2",
            "decision_table_id": "dt_leak_report",
            "position": 2,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "-",
              "unlawful_purpose": "-",
              "affected_count": "-",
              "protection_measure": "-",
              "notified_principal": "委託元に通知した",
              "own_role": "委託先"
            },
            "outputs": {
              "decision": "報告不要",
              "reason_code": "notified_principal_S041"
            }
          },
          {
            "row_id": "id_r_lr_3",
            "decision_table_id": "dt_leak_report",
            "position": 3,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "-",
              "unlawful_purpose": "不正の目的をもって行われたおそれがある",
              "affected_count": "-",
              "protection_measure": "-",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告要",
              "reason_code": "rule7_3"
            }
          },
          {
            "row_id": "id_r_lr_4",
            "decision_table_id": "dt_leak_report",
            "position": 4,
            "conditions": {
              "sensitive_data": "要配慮個人情報が含まれる",
              "financial_risk": "-",
              "unlawful_purpose": "-",
              "affected_count": "-",
              "protection_measure": "-",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告要",
              "reason_code": "rule7_1"
            }
          },
          {
            "row_id": "id_r_lr_5",
            "decision_table_id": "dt_leak_report",
            "position": 5,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "財産的被害が生じるおそれがある",
              "unlawful_purpose": "-",
              "affected_count": "-",
              "protection_measure": "-",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告要",
              "reason_code": "rule7_2"
            }
          },
          {
            "row_id": "id_r_lr_6",
            "decision_table_id": "dt_leak_report",
            "position": 6,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "-",
              "unlawful_purpose": "-",
              "affected_count": "1,000人を超える",
              "protection_measure": "-",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告要",
              "reason_code": "rule7_4"
            }
          },
          {
            "row_id": "id_r_lr_7",
            "decision_table_id": "dt_leak_report",
            "position": 7,
            "conditions": {
              "sensitive_data": "-",
              "financial_risk": "-",
              "unlawful_purpose": "-",
              "affected_count": "-",
              "protection_measure": "-",
              "notified_principal": "-",
              "own_role": "-"
            },
            "outputs": {
              "decision": "報告不要",
              "reason_code": "not_reportable"
            }
          }
        ]
      }
    ],
    "compound_fact_application": {
      "rejected_in_primitive": false,
      "rationale": "4つの事態は別の fact にし、1つでも当たれば報告要（行を分ける）。例外は本則より前の行。"
    },
    "provenance": {
      "origin": "regulation_clause",
      "clause_ref": "個人情報保護法ガイドライン（通則編）3-5（S041・S043・S044・S045・S046・S078）",
      "registered_by": "planner_claude_code",
      "registered_at": "2027-01-02T00:00:00+09:00"
    },
    "human_review_status": "pending"
  },
  "evidence": {},
  "scenarios": [
    {
      "name": "P1 → 報告要",
      "kind": "",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "その他",
        "unlawful_purpose": "その他",
        "affected_count": "1,000人を超える",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告要",
        "reason_code": "rule7_4"
      }
    },
    {
      "name": "P2 → 不要",
      "kind": "既定の行に落ちる",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "その他",
        "unlawful_purpose": "その他",
        "affected_count": "その他",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告不要",
        "reason_code": "not_reportable"
      }
    },
    {
      "name": "P3 → 不要(S078)",
      "kind": "",
      "facts": {
        "sensitive_data": "要配慮個人情報が含まれる",
        "financial_risk": "その他",
        "unlawful_purpose": "その他",
        "affected_count": "その他",
        "protection_measure": "高度な暗号化その他の個人の権利利益を保護するために必要な措置が講じられている",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告不要",
        "reason_code": "protected_S078"
      }
    },
    {
      "name": "P4 → 不要(S041)",
      "kind": "",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "その他",
        "unlawful_purpose": "不正の目的をもって行われたおそれがある",
        "affected_count": "その他",
        "protection_measure": "その他",
        "notified_principal": "委託元に通知した",
        "own_role": "委託先"
      },
      "expected": {
        "decision": "報告不要",
        "reason_code": "notified_principal_S041"
      }
    },
    {
      "name": "P5 → 報告要",
      "kind": "",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "財産的被害が生じるおそれがある",
        "unlawful_purpose": "その他",
        "affected_count": "その他",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告要",
        "reason_code": "rule7_2"
      }
    },
    {
      "name": "P6 → 人に回す",
      "kind": "知らない値がエスカレーション",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "その他",
        "unlawful_purpose": "その他",
        "affected_count": "約800人",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "escalate",
        "reason_code": "unknown_fact_value"
      }
    },
    {
      "name": "P7 → 報告要（先に当たる号）",
      "kind": "",
      "facts": {
        "sensitive_data": "要配慮個人情報が含まれる",
        "financial_risk": "その他",
        "unlawful_purpose": "その他",
        "affected_count": "1,000人を超える",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告要",
        "reason_code": "rule7_1"
      }
    },
    {
      "name": "P8 → 第3号の行（60日）",
      "kind": "",
      "facts": {
        "sensitive_data": "要配慮個人情報が含まれる",
        "financial_risk": "その他",
        "unlawful_purpose": "不正の目的をもって行われたおそれがある",
        "affected_count": "その他",
        "protection_measure": "その他",
        "notified_principal": "その他",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告要",
        "reason_code": "rule7_3"
      }
    },
    {
      "name": "P9 委託先でない・第3号・通知したと入力 → 報告要",
      "kind": "",
      "facts": {
        "sensitive_data": "その他",
        "financial_risk": "その他",
        "unlawful_purpose": "不正の目的をもって行われたおそれがある",
        "affected_count": "その他",
        "protection_measure": "その他",
        "notified_principal": "委託元に通知した",
        "own_role": "その他"
      },
      "expected": {
        "decision": "報告要",
        "reason_code": "rule7_3"
      }
    }
  ],
  "review": {
    "status": "approved",
    "reviewed_by": "Kazuhiro",
    "reviewed_at": "2027-01-02",
    "expected_gates": [
      "new_action_unapproved",
      "new_fact_unapproved"
    ],
    "notes": [
      "3-5 の義務は事業者の側にあり、actor（あおい）を義務を負う者に当てる根拠は無い（U12。未解決）。流れの確かめ用の表として置く",
      "第3号の行を第1・2・4号の行より前に置く（S107：第3号に当たれば、他の号にも当たっても確報は60日）",
      "S041 の行は「自社が委託先」かつ「委託元に通知した」。委託先でない会社に通知の入力があっても報告不要にしない（P9。第128回で Aoi_manager が見つけた抜け）",
      "「1,000人を超える」は passthrough の区分の値（第21条の「18歳未満の者」と同じ形）。数を区分に直すのは取得元",
      "S046 の原文は「千人を超える」。fact の値は、S070・S071 の書き方に合わせて算用数字で「1,000人を超える」と書いた"
    ],
    "decisions": [
      {
        "id": "R128-1",
        "point": "場面 P1〜P9 の期待する結果（S1）",
        "result": "承認（2027-01-02）"
      },
      {
        "id": "R128-2",
        "point": "しきい値を passthrough の区分の値で書く（第127回 要判断2 (B')）",
        "result": "推奨どおり"
      },
      {
        "id": "R128-3",
        "point": "S041 の行に「自社が委託先」の条件を足す",
        "result": "承認（Aoi_manager の直し）"
      }
    ],
    "history": []
  }
}
```

`testdata/procedure/ppc_3_5_duty.json`

```json
{
  "gold_id": "procedure_ppc_3_5_duty",
  "source": {
    "document": "個人情報の保護に関する法律についてのガイドライン（通則編）3-5",
    "publisher": "個人情報保護委員会",
    "license": "公共データ利用規約 第1.0版（PDL1.0）",
    "note": "文の番号（S041 など）は testdata/sources/ppc_guidelines_tsusoku_3-5.md による。clause_text は該当する文を原文どおりに並べたもの（空白だけを除いた）"
  },
  "context": [],
  "ir": {
    "clause_ref": "個人情報保護法ガイドライン（通則編）3-5（S079・S081・S082・S083・S116・S129）",
    "clause_text": "漏えい等報告の義務を負う主体は、原則として、漏えい等が発生し、又は発生したおそれがある個人データを取り扱う個人情報取扱事業者である。個人データの取扱いを委託している場合においては、委託元と委託先の双方が個人データ又は個人情報を取り扱っており、又は取得しようとしていることになるため、報告対象事態に該当する場合には、原則として委託元と委託先の双方が報告する義務を負う。この場合、委託元及び委託先の連名で報告することができる。なお、委託先が、報告義務を負っている委託元に当該事態が発生したことを通知したときは、委託先は報告義務を免除される（3-5-3-5（委託元への通知による例外）参照）。委託先は、個人情報保護委員会（個人情報保護委員会が法第150条第1項の規定により報告を受理する権限を事業所管大臣に委任している場合には、当該事業所管大臣）への報告義務を負っている委託元に対し、3-5-3-3（1）から（9）までに掲げる事項のうち、その時点で把握しているものを通知したときは、報告義務を免除される。委託先が、報告義務を負っている委託元に3-5-3-3（1）から（9）までに掲げる事項のうち、その時点で把握しているものを通知したときは、委託先は報告義務を免除されるとともに、本人への通知義務も免除される。",
    "axis1_result": {
      "label": "ハード制約",
      "confidence": 1.0,
      "rationale": "作戦側の手書き（第128回）。流れの確かめ用で、正解 IR の評価には使わない",
      "evidence_quote": "双方が報告する義務を負う",
      "quote_verified": true,
      "vocab_flagged": false
    },
    "axis2_result": {
      "label": "宣言的",
      "confidence": 1.0,
      "rationale": "作戦側の手書き（第128回）。流れの確かめ用で、正解 IR の評価には使わない",
      "evidence_quote": "双方が報告する義務を負う",
      "quote_verified": true,
      "vocab_flagged": false
    },
    "actor": "あおい",
    "action": {
      "surface": "報告",
      "normalized": "漏えい等報告の義務者判定",
      "is_new": true,
      "approved_by": null
    },
    "scope": "報告義務を負う者",
    "target": {
      "dmn_model": "leak_duty",
      "entry_decision_id": "decision_leak_duty"
    },
    "facts": {
      "new_facts": [
        {
          "variable": "entrustment",
          "primitive": "passthrough",
          "possible_values": [
            "委託している"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.entrustment"
            }
          },
          "approved_by": null,
          "other_value_note": "当たらない"
        },
        {
          "variable": "own_role",
          "primitive": "passthrough",
          "possible_values": [
            "委託元",
            "委託先"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.role"
            }
          },
          "approved_by": null,
          "other_value_note": "当たらない"
        },
        {
          "variable": "notified_principal",
          "primitive": "passthrough",
          "possible_values": [
            "委託元に通知した"
          ],
          "sources": {
            "value": {
              "from": "action_request",
              "path": "incident.notified_principal"
            }
          },
          "approved_by": null,
          "other_value_note": "当たらない"
        }
      ],
      "referenced_facts": [],
      "value_additions": {}
    },
    "level_determination": {
      "atomic_fact": {
        "covered": true,
        "new_primitives": []
      },
      "intermediate": [],
      "final": {
        "compared_table_id": null,
        "relation": null,
        "action": "new_table"
      }
    },
    "rule_row_additions": [],
    "new_decision_tables": [
      {
        "decision_table_id": "dt_leak_duty",
        "decision_id": "decision_leak_duty",
        "decision_name": "報告義務者判定",
        "input_columns": [
          "entrustment",
          "own_role",
          "notified_principal"
        ],
        "knowledge_sources": [
          "ks_action_request"
        ],
        "rule_rows": [
          {
            "row_id": "id_r_ld_1",
            "decision_table_id": "dt_leak_duty",
            "position": 1,
            "conditions": {
              "entrustment": "委託している",
              "own_role": "委託先",
              "notified_principal": "委託元に通知した"
            },
            "outputs": {
              "decision": "委託元だけ（委託先は報告・本人通知とも免除）",
              "reason_code": "S083_S116_S129"
            }
          },
          {
            "row_id": "id_r_ld_2",
            "decision_table_id": "dt_leak_duty",
            "position": 2,
            "conditions": {
              "entrustment": "委託している",
              "own_role": "-",
              "notified_principal": "-"
            },
            "outputs": {
              "decision": "委託元と委託先（連名で報告できる）",
              "reason_code": "S081_S082"
            }
          },
          {
            "row_id": "id_r_ld_3",
            "decision_table_id": "dt_leak_duty",
            "position": 3,
            "conditions": {
              "entrustment": "-",
              "own_role": "-",
              "notified_principal": "-"
            },
            "outputs": {
              "decision": "自社",
              "reason_code": "S079"
            }
          }
        ]
      }
    ],
    "compound_fact_application": {
      "rejected_in_primitive": false,
      "rationale": "義務者は出力の値。actor は制御する AI（U12）"
    },
    "provenance": {
      "origin": "regulation_clause",
      "clause_ref": "個人情報保護法ガイドライン（通則編）3-5（S079・S081・S082・S083・S116・S129）",
      "registered_by": "planner_claude_code",
      "registered_at": "2027-01-02T00:00:00+09:00"
    },
    "human_review_status": "pending"
  },
  "evidence": {},
  "scenarios": [
    {
      "name": "Q1 → 自社",
      "kind": "既定の行",
      "facts": {
        "entrustment": "その他",
        "own_role": "その他",
        "notified_principal": "その他"
      },
      "expected": {
        "decision": "自社",
        "reason_code": "S079"
      }
    },
    {
      "name": "Q2 → 双方",
      "kind": "",
      "facts": {
        "entrustment": "委託している",
        "own_role": "委託元",
        "notified_principal": "その他"
      },
      "expected": {
        "decision": "委託元と委託先（連名で報告できる）",
        "reason_code": "S081_S082"
      }
    },
    {
      "name": "Q3 → 委託元だけ",
      "kind": "",
      "facts": {
        "entrustment": "委託している",
        "own_role": "委託先",
        "notified_principal": "委託元に通知した"
      },
      "expected": {
        "decision": "委託元だけ（委託先は報告・本人通知とも免除）",
        "reason_code": "S083_S116_S129"
      }
    },
    {
      "name": "Q4 → 双方",
      "kind": "",
      "facts": {
        "entrustment": "委託している",
        "own_role": "委託先",
        "notified_principal": "その他"
      },
      "expected": {
        "decision": "委託元と委託先（連名で報告できる）",
        "reason_code": "S081_S082"
      }
    },
    {
      "name": "Q5 → 人に回す",
      "kind": "エスカレーション",
      "facts": {
        "entrustment": "その他",
        "own_role": "再委託先",
        "notified_principal": "その他"
      },
      "expected": {
        "decision": "escalate",
        "reason_code": "unknown_fact_value"
      }
    }
  ],
  "review": {
    "status": "approved",
    "reviewed_by": "Kazuhiro",
    "reviewed_at": "2027-01-02",
    "expected_gates": [
      "new_action_unapproved",
      "new_fact_unapproved"
    ],
    "notes": [
      "義務を負う者を出力の値にした。actor（あおい）は義務を負う者ではない（U12。未解決）",
      "「委託元に通知した」は前の段を済ませたかどうか（流れの状態）に依る値である"
    ],
    "decisions": [
      {
        "id": "R128-1",
        "point": "場面 Q1〜Q5 の期待する結果（S1）",
        "result": "承認（2027-01-02）"
      },
      {
        "id": "R128-4",
        "point": "担当を決定表の出力にする（第127回 要判断3 (C)）。actor は変えない",
        "result": "推奨どおり"
      }
    ],
    "history": []
  }
}
```
