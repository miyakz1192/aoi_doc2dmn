"""シナリオ評価の入口(D46)。

実行時、fact の値がバインディング設定の `possible_values`(予約語「その他」を含む)に
無い場合は、**DMN に渡さずに人の確認へ回す**(エスカレーション)。これが U2
(「既定の行が許可なので、知らない値も許可に落ちる」)への方針である。

- **知っている値で、禁止の組み合わせに当たらないもの** → 既定の行(許可)に落ちる。
  条文が片側の値しか挙げない fact の反対側は、予約語「その他」で表す(D45)
- **知らない値** → ここで止めて人に回す。安全側に倒す

実行時の仕組みそのもの(一致プリミティブ・オーケストレータ)は③aの範囲外(U4)なので、
この入口はシナリオ評価(`run_ir_gold` と受け入れ経路のテスト)でだけ使う。バインディング
設定の `on_unknown_value = escalate` が、実行時に同じ判定をすることの宣言である。

## 判定の対象

シナリオが渡した fact のうち、**バインディング設定にある fact だけ**を見る。
バインディング設定に無い fact(その判定が使わない事実)は、値が何であれ判定に関わらない
ので対象にしない。シナリオが渡していない fact も対象にしない(値が無いだけで、
知らない値ではない)。
"""
from __future__ import annotations

from typing import Optional

ESCALATE_DECISION = "escalate"
ESCALATE_REASON = "unknown_fact_value"
# P70(2026-12-23 の判断 (B)): 値が渡されない列も人に回す。知らない値と理由を分ける
MISSING_REASON = "missing_fact_value"


def unknown_facts(bindings: dict, facts: dict) -> list[str]:
    """値が possible_values(「その他」を含む)に無い fact を列挙する(D46。宣言順)。"""
    out: list[str] = []
    for fact in bindings.get("facts", []):
        variable = fact["variable"]
        if variable not in facts:
            continue
        if facts[variable] not in fact.get("possible_values", []):
            out.append(variable)
    return out


def missing_facts(
    bindings: dict, facts: dict, *, required: Optional[list[str]] = None
) -> list[str]:
    """値が渡されていない fact を列挙する(P70。宣言順)。

    値を取りに行って取れなかった(つなぎ込みの不具合)のか、値を取り違えた(語の
    対応の不足)のかは直す先が違うので、知らない値(`unknown_facts`)と分けて数える。

    `required` を渡すと、その列だけを見る(1つの判定が使う `required_facts`)。
    渡さなければバインディング設定にある fact すべてを見る。
    """
    names = [f["variable"] for f in bindings.get("facts", [])]
    if required is not None:
        wanted = set(required)
        names = [n for n in names if n in wanted]
    return [n for n in names if n not in facts]


def required_facts_of(model, decision_id: str) -> Optional[list[str]]:
    """その判定が実際に読む fact を、DMN の情報要件からたどって集める(P70)。

    バインディング設定はすべてのルートの和集合なので(D16)、そのまま欠けを見ると
    「この判定が読まない列」まで欠けに数えてしまう。判定ごとの列は DMN の
    `informationRequirement`(入力データと、たどる先の判定)から決まる。

    たどれない(入力データの宣言が無い古いモデルなど)ときは `None` を返し、
    呼び手はバインディング設定の fact すべてを見る。
    """
    decisions = getattr(model, "decisions", None)
    names = getattr(model, "input_data_by_id", None)
    if not decisions or names is None or decision_id not in decisions:
        return None
    out: list[str] = []
    seen: set[str] = set()

    def walk(dec_id: str) -> None:
        if dec_id in seen:
            return
        seen.add(dec_id)
        decision = decisions.get(dec_id)
        if decision is None:
            return
        for input_id in getattr(decision, "required_input_ids", []):
            name = names.get(input_id)
            if name and name not in out:
                out.append(name)
        for sub in getattr(decision, "required_decision_ids", []):
            walk(sub)

    walk(decision_id)
    return out


def evaluate_scenario(
    model,
    decision_id: str,
    facts: dict,
    *,
    bindings: Optional[dict] = None,
    required_facts: Optional[list[str]] = None,
) -> dict:
    """バインディング設定の入口を通してから DMN を評価する(D46・P70)。

    知らない値(D46)か、**値が渡されない列**(P70)があれば DMN を呼ばず、
    `decision = escalate` を返す。どの fact がそうだったかは `_unknown_facts`・
    `_missing_facts` に入れる(`_matched_rule` と同じく、先頭が `_` のキーは評価の
    内訳)。理由コードは、知らない値があれば `unknown_fact_value`、欠けだけなら
    `missing_fact_value` にし、**両方あるときは両方を記録する**。

    `bindings` を渡さない場合は入口の判定をせず、DMN をそのまま評価する
    (DMN 単体の挙動を見たいとき)。`required_facts` を渡すと、欠けを見るのはその
    列だけにする(1つの判定が使う列。バインディング設定はすべてのルートの和集合
    なので、ほかの判定の列まで欠けとして数えないため。D16)。渡さなければ、
    評価する判定が読む列を DMN の情報要件からたどって決める(`required_facts_of`)。
    """
    if bindings is not None:
        unknown = unknown_facts(bindings, facts)
        wanted = required_facts
        if wanted is None:
            wanted = required_facts_of(model, decision_id)
        missing = missing_facts(bindings, facts, required=wanted)
        if unknown or missing:
            out = {
                "decision": ESCALATE_DECISION,
                "reason_code": ESCALATE_REASON if unknown else MISSING_REASON,
            }
            if unknown:
                out["_unknown_facts"] = unknown
            if missing:
                out["_missing_facts"] = missing
            return out
    return model.evaluate(decision_id, facts)


# --------------------------------------------------------------------------
# 禁止の継承と合成(D74・D75・前段設計書 P19)
# --------------------------------------------------------------------------

# 結論の厳しさ(大きいほど厳しい)。禁止 ＞ 条件付き許可 ＞ 許可(D75)。
# `escalate`(D46)は「人が見るまで通さない」ので、最も厳しい側に置く。実行時の
# 仕組み(U4)が無いので、この並びは設計書の3値にエスカレーションを足した判断である。
# 結論の厳しさ(D77。v1.10 で禁止を最上位にした)。
#
# v1.9 の実装はエスカレーションを禁止より上に置いていたが、D77 で採らないと決まった。
# 禁止が確定しているなら人に尋ねることはなく、エスカレーションを上に置くと、継承した
# 禁止が「知らない値についての問い」に塗り替えられて承認で上書きされるおそれがある。
DECISION_STRICTNESS: dict[str, int] = {
    "許可": 1,
    "条件付き許可": 2,
    ESCALATE_DECISION: 3,
    "禁止": 4,
}
# 継承側から取り入れる結論(制限的なものだけ。許可は及ばない。D74・D60)
INHERITED_RESTRICTIVE = ("禁止", "条件付き許可", ESCALATE_DECISION)


def strictness(decision: str) -> int:
    """結論の厳しさを返す。

    知らない結論は、最上位(禁止)ではなく**エスカレーションと同じ厳しさ**にする(D77)。
    知らない結論を禁止と同じに扱うと、確定した禁止と見分けが付かなくなる。人に尋ねる
    のと同じ扱いにしておけば、禁止には負け、許可と条件付き許可には勝つ。
    """
    return DECISION_STRICTNESS.get(decision, DECISION_STRICTNESS[ESCALATE_DECISION])


def compose_decisions(own: Optional[dict], inherited: list[dict]) -> dict:
    """自分の判定1つと継承する判定を合成する(D74・D75)。`compose_many` の1件版。"""
    owns = [] if own is None else [{"decision_id": "own", "result": own}]
    out = compose_many(owns, inherited)
    # 1件版では、自分の判定から採ったときの出どころを従来どおり "own" と書く
    return out


def compose_many(owns: list[dict], inherited: list[dict]) -> dict:
    """自分の判定(複数可)と継承する判定の結論を合成する(D74・D75・D81)。

    `owns` は、要求された actor × action に付いた判定の評価結果の一覧である
    (`{"decision_id", "result"}`)。v1.11 の D81 で、1つの actor × action に別々の
    条文から来た判定が複数付いてよくなった。自分の判定は**結論をすべて**取り入れる
    (許可も含む)。各表は自分の対象の外の要求を「その他」として既定の行に落とすので、
    対象外の表は既定の行の結論(ふつうは許可)を返し、ほかの表の禁止に負ける。

    - 継承側からは**禁止・条件付き許可だけ**を取り入れる。親の許可は子に及ばない(D60)
    - 取り入れた結論と自分の結論のうち、最も厳しいものを採る
      (禁止 ＞ エスカレーション ＞ 条件付き許可 ＞ 許可。D77)
    - 自分の判定が無い具体的な行為(`own=None`)では、継承側の制限だけがかかる。
      制限が1つも無ければ「許可」になる(禁止する条文が1つも無い行為は許可)

    戻り値は採った結論に `_composed_from`(どの判定から採ったか)と `_evaluated`
    (評価した判定と結論の一覧)を足したもの。先頭が `_` のキーは評価の内訳である
    (`_matched_rule`・`_unknown_facts` と同じ扱い)。
    """
    evaluated: list[dict] = []
    candidates: list[tuple[int, str, dict]] = []
    for item in owns:
        result = item["result"]
        source = str(item.get("decision_id"))
        evaluated.append({"source": source, "decision": result.get("decision")})
        candidates.append((strictness(str(result.get("decision"))), source, result))
    for item in inherited:
        result = item["result"]
        decision = str(result.get("decision"))
        taken = decision in INHERITED_RESTRICTIVE
        evaluated.append(
            {
                "source": item.get("decision_id"),
                "decision": decision,
                # 親の許可は取り入れない(D60)。取り入れたかどうかを記録に残す
                "taken": taken,
            }
        )
        if taken:
            candidates.append((strictness(decision), str(item.get("decision_id")), result))
    if not candidates:
        return {
            "decision": "許可",
            "reason_code": "no_restriction",
            "_composed_from": None,
            "_evaluated": evaluated,
        }
    candidates.sort(key=lambda c: c[0], reverse=True)
    _rank, source, chosen = candidates[0]
    out = dict(chosen)
    out["_composed_from"] = source
    out["_evaluated"] = evaluated
    return out


def evaluate_route(
    route: dict,
    facts: dict,
    *,
    model_of,
    bindings: Optional[dict] = None,
    own_model=None,
) -> dict:
    """ルーティング表の1行を、継承する判定も含めて評価する(D74・D75)。

    `model_of(dmn_model)` は DMN モデル名から評価器を返す呼び出し可能オブジェクト
    (run_ir_gold は持ち回り用のディレクトリから読む)。`own_model` を渡した場合は
    自分の判定にそれを使う(いま生成した DMN をファイルに書く前に評価したいとき)。

    実行時の仕組み(オーケストレータ。U4)はまだ無いので、この関数はシナリオ評価の
    入口としてだけ使う(第31回 HANDOFF 2章 タスクA3)。
    """
    own_decision_id = route.get("decision_id")
    own = None
    if own_decision_id:
        model = own_model if own_model is not None else model_of(route.get("dmn_model"))
        own = evaluate_scenario(model, own_decision_id, facts, bindings=bindings)
    inherited: list[dict] = []
    for decision in route.get("inherited_decisions", []):
        model = model_of(decision.get("dmn_model"))
        inherited.append(
            {
                "dmn_model": decision.get("dmn_model"),
                "decision_id": decision.get("decision_id"),
                "result": evaluate_scenario(
                    model, decision["decision_id"], facts, bindings=bindings
                ),
            }
        )
    return compose_decisions(own, inherited)


def routes_for_request(routes: list[dict], actor: str, action: str) -> list[dict]:
    """ルーティング表から、要求された actor × action の行をすべて集める(D81)。

    v1.11 で、1つの actor × action に判定ごとの行を置くことにした。行が1つも無い
    場合は空のリストを返す(呼び出し側が「この行為を規制する条文が無い」と扱う)。
    """
    return [r for r in routes if r.get("actor") == actor and r.get("action") == action]


def evaluate_request(
    routes: list[dict],
    actor: str,
    action: str,
    facts: dict,
    *,
    model_of,
    bindings: Optional[dict] = None,
) -> dict:
    """1つの要求(actor × action)を、付いた判定すべてと継承する判定で評価する(D81)。

    1. ルーティング表から actor × action の行をすべて集める(判定ごとに1行)
    2. 各行の自分の判定を評価する(結論をすべて取り入れる)
    3. 各行の継承する判定を、重複を除いて評価する(禁止・エスカレーション・
       条件付き許可だけを取り入れる。D74)
    4. D77 の順序(禁止 ＞ エスカレーション ＞ 条件付き許可 ＞ 許可)で最も厳しい
       結論を採る

    継承する判定は、同じ祖先の判定が複数の行に付いていても1回だけ評価する
    (行ごとに祖先は同じなので、重ねて評価しても結論は変わらない)。
    """
    rows = routes_for_request(routes, actor, action)
    owns: list[dict] = []
    inherited: list[dict] = []
    seen: set[tuple] = set()
    for route in rows:
        decision_id = route.get("decision_id")
        if decision_id:
            model = model_of(route.get("dmn_model"))
            owns.append(
                {
                    "dmn_model": route.get("dmn_model"),
                    "decision_id": decision_id,
                    "result": evaluate_scenario(
                        model, decision_id, facts, bindings=bindings
                    ),
                }
            )
        for decision in route.get("inherited_decisions", []):
            key = (decision.get("dmn_model"), decision.get("decision_id"))
            if key in seen:
                continue
            seen.add(key)
            model = model_of(decision.get("dmn_model"))
            inherited.append(
                {
                    "dmn_model": decision.get("dmn_model"),
                    "decision_id": decision.get("decision_id"),
                    "result": evaluate_scenario(
                        model, decision["decision_id"], facts, bindings=bindings
                    ),
                }
            )
    out = compose_many(owns, inherited)
    out["_routes"] = len(rows)
    return out
