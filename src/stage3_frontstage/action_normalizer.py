"""Action 正規化(前段設計書4章 v0.4)。③a 前段の第1要素。

条文から行為の語句を逐語で抜き出し、Action 台帳の中から1つ選ぶか「該当なし」を選ぶ
(閉じた選択。P5)。LLM には②と同じローカルのモデルを使い(P11)、結果は独立したゲートで
人のレビューに回す(4.5節)。

## 手順(4.2節 v0.4)と、この実装での対応

| 手順 | 誰が | 中身 | 実装 |
| --- | --- | --- | --- |
| 1 | LLM | 行為の語句を逐語で抜き出す(候補は2つまで・中心の動詞も) | `_extract_surface` |
| 2 | プログラム | 末尾の様相を削り、条文にあるかを確かめる | `modality.check_surface` |
| 3a | プログラム | 中心の動詞を台帳の過去の動詞と比べる。一致が1つならそこへ寄せ、2つ以上なら人に回す | `route_by_verb` |
| 3b | プログラム | 抜き出した動詞のほかに台帳の動詞が条文に現れたら人に回す(P29) | `check_extraction` |
| 3c | LLM | 3a で一致が無いときだけ、同義語かを聞く(**定義は渡さない**。W1)。答えは提案として残すだけで、寄せはしない(P33) | `_judge_synonym` |
| 4 | LLM | 3a で一致が無ければ必ず新規候補の名前・定義・段(旧 手順5) | `_propose_action` |

1件あたりの LLM の呼び出しは、3a で寄せたら1回、そうでなければ3回(抜き出し・提案・
新規候補)である(k=1。P7・P33)。

## v0.4(第31回)での変更

- **k=1 にした**(P7)。初回評価で、誤り7件はすべて3回とも同じ答えだったので、
  自己一貫性は系統的な誤りに効かなかった。`action_mapping_unstable` は廃止
- **様相を削るのはプログラム**(P4)。LLM は逐語の語句を抜き出すだけ
- **候補を2つまで**出させ、2つなら `action_surface_ambiguous`(P17)
- **動詞の一致の検査**を足した(P15)。既存に寄せたとき、語句の中心の動詞が、
  選んだ Action の過去の語句の動詞にあるかを見る
- **抽象的な段を選んだら** `action_abstract_selected`(P15)
- **名前と定義に様相の語があれば** `action_name_rule`(P16)

## v0.7(第38回)での変更

- **寄せ方を動詞の規則にした**(P27)。既存に寄せるのは、中心の動詞が台帳の過去の
  動詞と一致するときだけ。LLM は抜き出しと同義語の判定だけを行う
- **使役の有無が違う動詞は一致としない**(P28)。「就業」と「就業させる」は別の行為
- **抜き出しの検査**を足した(P29)。条文に台帳の別の動詞が残っていたら人に回す
- **`action_verb_mismatch` を廃止**(P30)。動詞が合わないまま寄せるのは同義語の判定で
  寄せた場合だけなので、`action_synonym_merge`(設計上の確認)に置き換えた
- 手順3 の選択のプロンプト(定義を渡して台帳から選ばせる形)は無くなった。第37回の
  誤統合8件は、定義を読んで「一番近い既存」を選んだ結果だった(前段 7.4節)

## v0.8(第40回)での変更

- **同義語の判定(3c)の候補を具体の段だけにした**(P31)。抽象の Action(提供・取得)
  への誤った寄せを構造で塞ぐ。抽象に寄るのは 3a で動詞が一致したときだけ
- 渡していない名前(抽象の段を含む)が返ってきたら「該当なし」として扱い、
  `SynonymJudgment.off_list` に記録して手順4 へ進める
- プロンプトの文面は変えていない。第39回で、文面の直しは効かないと分かったため
  (dev2 は判定が1件も変わらず、v4 は正しいが12→11に減った)

## v0.9(第42回)での変更

- **同義語の判定(3c)を「寄せ」から「提案」に格下げした**(P33)。3a で動詞が一致
  しなければ、3c が既存の名前を返しても**必ず新規候補(手順4)にする**。3c の答えは
  「既存の〇〇の同義語かもしれない」という提案として Trace に残し、
  `action_synonym_suggested`(設計上の確認)でレビューに添える。人が提案を受け入れれば
  その動詞を過去の語句に足し、次からは 3a で寄る(P30)
- **P31 を廃止した**。3c の候補は抽象・具体の両方の段に戻す。定義は渡さない(W1)。
  プロンプトの文面も変えない
- 理由: 3c の誤りは v0.6 の手順3 で8/8、v0.7 の 3c で6/11、v0.8 の 3c で5/10 と
  一貫して高い。P31 で抽象を外しても LLM は「該当なし」に倒れず、別の具体の Action を
  選び直したので、重大な誤りが4件→6件に増えた(前段 7.6節)。寄せるべき場面では
  当てるので、寄せる力は抜いて人への提案として生かす
- **`action_synonym_merge` を廃止**(P33)。寄せる道が無くなるので `RETIRED_GATES` に
  移した(区分は設計上の確認のまま。過去の生データを数え直すため)

## 判断したこと(設計書に書かれていない点)

- **中心の動詞の比べ方**: 完全一致、またはどちらかがもう片方を含むこと
  (「立ち入る」と「立ち入」のような送り仮名の差を同じ動詞として扱う)。ただし使役の
  有無が違う組は一致としない(P28)。形態素解析は使わない(②と同じく、依存を
  増やさずに済む範囲で済ませる)
- **動詞の一致が2つ以上あったとき**: 宣言順の1つ目に寄せたうえで
  `action_surface_ambiguous` を立てて人に回す(どちらの行為かは人の判断。語句の候補が
  2つのときと同じ扱い)
- **同義語の判定に渡すもの**: 中心の動詞と、台帳の名前・過去の動詞だけ。条文本文も
  定義も渡さない(W1。定義が吸い寄せの原因だったため)
- **出力に使う語句**: 候補が2つ出たときは1つ目を使う。2つとも Trace に残し、
  `action_surface_ambiguous` で人に回す(どちらが規制の対象かは人の判断。P17)
- **選択のプロンプトに渡す語句**: 1つ目の候補(様相を削った後)
- **名前・定義の規則の検査**: 様相の語だけをプログラムで見る(P16)。条件
  (誰が・どこで・いつ)が入っているかは、プログラムでは判定できないので人に回す
- **台帳にない名前を返してきたら**「該当なし」として扱い、理由にその旨を残す(P5)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional, Protocol

from src.stage3_generate.ir_schema import ActionRef, ReviewGates
from src.stage3_generate.registry import ACTION_ABSTRACT, ACTION_CONCRETE

from .action_ledger import NO_MATCH, ActionEntry, ActionLedger, DuplicateCheck
from .modality import (
    MODALITY_WORDS,
    NORMATIVE_MODALITY_WORDS,
    SurfaceCheck,
    check_surface,
    find_normative_modality,
)

# P7: 正規化は1回だけ実行する。再現性のため温度は 0.0(②と同じ方針)。
TEMPERATURE = 0.0
# P17: 行為の語句の候補は2つまで。
MAX_SURFACE_CANDIDATES = 2


class JsonLlm(Protocol):
    """JSON を返す LLM。単体テストでは固定の応答を返す実装に差し替える(5.2節)。"""

    def complete_json(self, prompt: str, *, temperature: float) -> dict: ...


# --------------------------------------------------------------------------
# 出力の型
# --------------------------------------------------------------------------


@dataclass
class SurfaceCandidate:
    """行為の語句の候補1つ(手順1・手順2の結果)。"""

    check: SurfaceCheck
    core_verb: str

    @property
    def surface(self) -> str:
        return self.check.surface

    def to_json(self) -> dict:
        return {**self.check.to_json(), "core_verb": self.core_verb}


@dataclass
class VerbRouting:
    """手順3a の記録: 動詞を比べて寄せる先を決めた過程(P27)。"""

    core_verb: str
    matches: list[dict]
    compared: dict[str, list[str]]
    reason: str

    @property
    def matched_names(self) -> list[str]:
        return [m["name"] for m in self.matches]

    @property
    def single_match(self) -> Optional[str]:
        """一致が1つのときだけその名前を返す。"""
        return self.matches[0]["name"] if len(self.matches) == 1 else None

    @property
    def ambiguous(self) -> bool:
        """一致が2つ以上(人に回す)。"""
        return len(self.matches) > 1

    def to_json(self) -> dict:
        return {
            "core_verb": self.core_verb,
            "matches": [dict(m) for m in self.matches],
            "compared": {k: list(v) for k, v in self.compared.items()},
            "reason": self.reason,
        }


@dataclass
class ExtractionCheck:
    """手順3b の記録: 条文に残っている台帳の動詞(P29)。"""

    core_verb: str
    hits: list[dict]

    @property
    def flagged(self) -> bool:
        return bool(self.hits)

    @property
    def short_hits(self) -> list[dict]:
        """1〜2文字の動詞で当たったもの(誤って当たる恐れがある。報告用)。"""
        return [h for h in self.hits if h["length"] <= 2]

    def to_json(self) -> dict:
        return {
            "core_verb": self.core_verb,
            "hits": [dict(h) for h in self.hits],
            "flagged": self.flagged,
            "short_hits": len(self.short_hits),
        }


@dataclass
class SynonymJudgment:
    """手順3c の記録: LLM の同義語の判定(P27・W1)。"""

    core_verb: str
    offered: dict[str, list[str]]
    answer: Optional[str]
    reason: str
    raw_answer: str = ""
    off_list: bool = False

    def to_json(self) -> dict:
        return {
            "core_verb": self.core_verb,
            "offered": {k: list(v) for k, v in self.offered.items()},
            "answer": self.answer,
            "reason": self.reason,
            "raw_answer": self.raw_answer,
            "off_list": self.off_list,
        }


@dataclass
class NormalizationRun:
    """1回分の結果(設計書4.4 の run)。"""

    temperature: float
    candidates: list[SurfaceCandidate]
    choice: str
    reason: str
    definition_part: str
    # 寄せた手順(P27・P33): "3a"(動詞の一致)・"4"(新規候補)。v0.9 で 3c の答えでは
    # 寄せなくなったので、"3c" は立たない(過去の記録を読み直すために値は残す)
    route: str = "4"
    considered: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "temperature": self.temperature,
            "candidates": [c.to_json() for c in self.candidates],
            "surface": self.candidates[0].surface if self.candidates else "",
            "core_verb": self.candidates[0].core_verb if self.candidates else "",
            "removed_modality": (
                list(self.candidates[0].check.removed_modality) if self.candidates else []
            ),
            "choice": self.choice,
            "reason": self.reason,
            "definition_part": self.definition_part,
            "route": self.route,
            "considered": [dict(c) for c in self.considered],
        }


@dataclass
class NewActionProposal:
    """新規候補の名前・定義・段の案と、親の案(設計書4.4。親の案はここだけ。P6)。"""

    name: str
    definition: str
    kind: str = ACTION_CONCRETE
    parent_suggestion: Optional[str] = None
    basis_quotes: list[str] = field(default_factory=list)
    basis_verified: list[bool] = field(default_factory=list)
    name_modality: list[str] = field(default_factory=list)
    definition_modality: list[str] = field(default_factory=list)

    @property
    def breaks_name_rule(self) -> bool:
        """名前または定義に規範の様相の語がある(P16)。"""
        return bool(self.name_modality or self.definition_modality)

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "definition": self.definition,
            "kind": self.kind,
            "parent_suggestion": self.parent_suggestion,
            "basis_quotes": list(self.basis_quotes),
            "basis_verified": list(self.basis_verified),
            "name_modality": list(self.name_modality),
            "definition_modality": list(self.definition_modality),
        }


@dataclass
class ActionNormalizationTrace:
    """レビューと評価のための記録(設計書4.4)。IR には入れない。"""

    run: NormalizationRun
    verb_routing: Optional[VerbRouting] = None
    extraction_check: Optional[ExtractionCheck] = None
    synonym_judgment: Optional[SynonymJudgment] = None
    candidates_considered: list[dict] = field(default_factory=list)
    new_action_proposal: Optional[NewActionProposal] = None
    duplicate_check: Optional[DuplicateCheck] = None
    elapsed_seconds: float = 0.0
    llm_calls: int = 0

    def to_json(self) -> dict:
        return {
            "run": self.run.to_json(),
            "verb_routing": self.verb_routing.to_json() if self.verb_routing else None,
            "extraction_check": (
                self.extraction_check.to_json() if self.extraction_check else None
            ),
            "synonym_judgment": (
                self.synonym_judgment.to_json() if self.synonym_judgment else None
            ),
            "candidates_considered": [dict(c) for c in self.candidates_considered],
            "new_action_proposal": (
                self.new_action_proposal.to_json() if self.new_action_proposal else None
            ),
            "duplicate_check": (
                self.duplicate_check.to_json() if self.duplicate_check else None
            ),
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "llm_calls": self.llm_calls,
        }


@dataclass
class ActionNormalizationResult:
    """前段の第1要素の出力。IR の ActionRef と、その外側の記録・ゲート。"""

    action: ActionRef
    trace: ActionNormalizationTrace
    gates: ReviewGates
    # 既存を選んだ場合の、その Action の段(台帳から引く)。新規の場合は使わない
    _existing_kind: str = ACTION_CONCRETE

    @property
    def chosen_kind(self) -> str:
        """選んだ(または提案した)Action の段。"""
        proposal = self.trace.new_action_proposal
        if proposal is not None:
            return proposal.kind
        return self._existing_kind

    def to_json(self) -> dict:
        return {
            "action": {
                "surface": self.action.surface,
                "normalized": self.action.normalized,
                "is_new": self.action.is_new,
                "approved_by": self.action.approved_by,
            },
            # 親の案は Trace の新規候補が持つ(IR の action.parent は v1.10 の D78 で
            # 廃止。P6。ここで読むと落ちるので欄ごと外した。第84回 K154)
            "parent_proposal": (
                self.trace.new_action_proposal.parent_suggestion
                if self.trace.new_action_proposal is not None
                else None
            ),
            "kind": self.chosen_kind,
            "trace": self.trace.to_json(),
            "gates": self.gates.gate_names(),
            "gate_reasons": self.gates.reasons(),
        }


# --------------------------------------------------------------------------
# プロンプト(②で効いた形を踏襲: 逐語で根拠の語句を出させる。P11)
# --------------------------------------------------------------------------


def synonym_candidates(ledger: ActionLedger) -> list[ActionEntry]:
    """同義語の判定(手順3c)に渡す候補(P33)。台帳の**全段**を渡す。

    v0.8 では具体の段だけに絞っていた(P31)。抽象の Action への誤った寄せを構造で
    塞ぐつもりだったが、LLM は候補から抽象が消えると「該当なし」に倒れず、別の
    具体の Action を選び直した(前段 7.6節)。v0.9 では 3c の答えで寄せること自体を
    やめた(P33)ので、候補を絞る理由が無くなった。提案は広い候補から選べたほうがよい。
    """
    return list(ledger.entries)


def _verb_block(entries: list[ActionEntry]) -> str:
    """同義語の判定(手順3c)に渡す台帳の一覧(名前と過去の動詞だけ。W1)。

    定義を渡さないのが v0.7 の要点である(P27)。定義を読むと「渡す」「得る」と
    言い換えられる行為がすべて抽象の「提供」に吸い寄せられた(第37回 穴2)。
    v0.8 では渡すのを具体の段だけにしたが(P31)、v0.9 で全段に戻した(P33)。
    """
    if not entries:
        return "（台帳に Action はありません）"
    lines = []
    for i, entry in enumerate(entries, 1):
        verbs = entry.core_verbs()
        shown = "、".join(verbs) if verbs else "（まだ無い）"
        lines.append(f"{i}. {entry.name}（これまでの動詞: {shown}）")
    return "\n".join(lines)


def _context_block(context: Optional[list[dict]]) -> str:
    """出典付きの context をプロンプトに入れる(IR v2 1.4節)。

    context は「条文の外から出典付きで明示的に付与した情報」で、条文本文ではない。
    逐語で抜き出す対象は条文本文だけなので、その区別をプロンプトに書く。
    """
    if not context:
        return ""
    # 欄の名前は正解ファイルによって違う(`text`/`where` と `item`/`value`/`source`)。
    # 第2要素・第3要素と同じ読み方にそろえる(第84回 K154。`text` がある件では
    # 出す文字列は v0.24 までと同じ)
    lines = []
    for entry in context:
        text = entry.get("text") or entry.get("value") or entry.get("item", "")
        where = entry.get("where") or entry.get("source", "不明")
        lines.append(f"- {text}（出典: {where}）")
    return (
        "\n出典付きの補足情報(条文がどこに書かれているかを示すもの。"
        "行為の語句はここからではなく、条文本文から抜き出すこと):\n"
        + "\n".join(lines)
        + "\n"
    )


SURFACE_PROMPT = """あなたは就業規則・情報セキュリティ規程などの業務規程の条文を読み、
その条文が規制している「行為」を取り出すアシスタントです。

条文(参照: {clause_ref}):
\"\"\"{clause_text}\"\"\"
{context_block}
この条文が規制の対象にしている行為を表す語句を、条文本文から**一言一句そのまま**
抜き出してください。次の規則を守ってください。

1. 条文本文に書かれている文字列をそのまま使う(要約・言い換え・語の追加をしない)
2. 「してはならない」「しないこと」などの語尾は、**そのまま付けたままでよい**
   (こちらのプログラムで外します)
3. 誰が・どこで・いつ・どの区分かといった条件は、できるだけ含めない
   (それらは別の欄で扱います)
4. **文末の述語だけを見ないこと。**「〜は」「〜が」の直後にある体言が規制の対象の
   行為であることがあります
   (例:「特権操作は多要素認証を用い、…私有機器を使用しないこと」では、規制の対象の
    行為は文頭の「特権操作」で、「私有機器を使用」はその手段の制約です)
5. どちらが規制の対象か決められない場合に限り、候補を**2つまで**挙げてよい
   (3つ以上は挙げない。1つに決まるならば1つだけ挙げる)
6. それぞれの候補について、その行為の**中心の動詞**を、候補の語句の中から
   一言一句そのまま抜き出す(例:「口頭で伝達」→「伝達」、「放置しない」→「放置」)

出力は必ず次のJSON形式のみで返してください(前後に他のテキストを含めないこと):
{{"candidates": [{{"surface": "条文から一言一句そのまま抜き出した行為の語句",
   "core_verb": "その語句の中心の動詞(語句の中から一言一句そのまま)"}}],
 "rationale": "なぜその語句を選んだかを日本語で1文"}}
"""

SYNONYM_PROMPT = """あなたは業務規程の条文に出てくる行為の動詞が、既存の
「Action 台帳」にある行為の動詞と**同義**かどうかだけを判断するアシスタントです。

条文から抜き出した行為の中心の動詞: 「{core_verb}」

Action 台帳にある行為の名前と、これまでにその行為に正規化された条文の中心の動詞:
{verb_block}

この動詞が、上のどれかと**同じ行為を表す同義語**であるかを判断してください。
次の規則を守ってください。

1. 同義語とは、同じ行為を別の語で言うことです
   (例: 「利用」と「使用」、「伝える」と「伝達」、「転送」と「送信」、
    「共用」と「共有」、「ダウンロード」と「取り出し」)
2. **向きが違う動詞は同義語ではありません**
   (例: 「送信」と「受信」、「持込み」と「持出し」、「取得」と「提供」、
    「立入り」と「離席」)
3. 対象(何を)・権限・場所・宛先・副詞の手段(「口頭で」)が違っても、行為の種類
   (動詞)が同じなら同義語です
4. **使役(させる)の有無が違えば別の行為です**(例: 「就業」と「就業させる」)
5. **上位・下位の関係は同義語ではありません。**より抽象的な行為(渡すことだけを
   言う「提供」など)や、より具体的な行為は、同義語ではありません
   (例: 「保存」と「提供」は同義語ではない。「撮影」と「提供」も同義語ではない)
6. 迷ったときは「{no_match}」を選んでください。誤って既存の Action に寄せると、
   実行時にその条文の規制が別の判定に入ってしまいます

出力は必ず次のJSON形式のみで返してください(前後に他のテキストを含めないこと):
{{"synonym_of": "台帳にある Action の名前、または {no_match}",
 "reason": "同義語と判断した(またはしなかった)理由を日本語で1文"}}
"""


PROPOSAL_PROMPT = """あなたは業務規程の条文に出てくる行為に、新しい Action の名前と
定義を付けるアシスタントです。

条文(参照: {clause_ref}):
\"\"\"{clause_text}\"\"\"
{context_block}
この条文から抜き出した行為の語句: 「{surface}」（中心の動詞: 「{core_verb}」）

既存の Action 台帳(この行為はどれにも当たらないと判断されました):
{ledger_block}

この行為に付ける新しい Action の名前・定義・段の案を出してください。次の規則を
守ってください。

1. 名前は**動詞を体言にした語**にする(例: 操作、使用、提供、伝達、送信)
2. **名前は行為の種類(動詞)だけにする。**対象(何を)・権限・場所・宛先・副詞で
   示される手段(「口頭で」)は名前に入れない。それらは別の欄(決定表の列)で扱います
   (例:「口頭で伝達」→ 伝達、「特権/管理者権限で操作」→ 操作。動詞そのものが手段を
   含む場合(送信 = 電子的に送る)は、その動詞の名前にする)。使役(させる)は動詞の
   一部なので残す(例:「労働に従事させる」→ 労働指示。「就業」とは別の行為)
3. **規範の様相(禁止・不可・不許可など)を名前と定義に入れない。**
   Action は「行為の種類」であって「禁止された行為」ではありません
   (例: ×「区域立ち入り禁止」→ ○「立入り」、×「労働従事禁止」→ ○「労働指示」)
4. **条件(誰が・どこで・いつ・どの区分か)と対象・手段を名前と定義に入れない。**
   それらは別の欄(決定表の列)で扱います
   (例: ×「声で(電話や対面で)相手に伝えること」→ ○「相手に伝えること」、
    ×「酒気を帯びて就業すること」→ ○「業務に就くこと」)
5. 数字は半角にする
6. 定義は1文で、その行為が何を指すかを述べる。条文に出てこない**一般的な言い換えや
   上位の語は使ってよい**(例:「放置」→「情報や物を、管理されない状態で置いたままに
   すること」)。ただし、条文に書かれていない具体例・範囲・業務知識は足さない
   (例: ×「USBメモリやクラウドに送ること」)
7. 定義の根拠にした条文中の語句を、一言一句そのまま basis_quotes に挙げる
8. 段は、この行為の動詞が渡すことだけを言う(手段を問わない)なら "abstract"、
   動詞そのものが渡し方を決めているなら "concrete"
9. 親の案は、既存の Action の名前か、上位の行為の種類を表す体言。思い当たらなければ
   null

出力は必ず次のJSON形式のみで返してください(前後に他のテキストを含めないこと):
{{"name": "新しい Action の名前(体言)",
 "definition": "その行為が何を指すかの1文の定義",
 "kind": "concrete または abstract",
 "parent": "親の案、または null",
 "basis_quotes": ["定義の根拠にした条文中の語句を、一言一句そのまま抜き出したもの"]}}
"""


# --------------------------------------------------------------------------
# 正規化
# --------------------------------------------------------------------------


# P28: 使役の印。「させ」の有無が違う組は、同じ動詞として扱わない
# (「就業」と「就業させる」、「従事」と「従事させ」は別の行為)。「知らせ」「任せる」の
# ような「させ」を含まない語は、この印に当たらない。
CAUSATIVE_MARK = "させ"


def is_causative(verb: str) -> bool:
    """その動詞が使役の形か(「させ」を含むか。P28)。"""
    return CAUSATIVE_MARK in verb


def core_verbs_match(core_verb: str, past_verbs: list[str]) -> tuple[bool, str]:
    """中心の動詞が、過去の語句の動詞のどれかと一致するか(手順3a。P27・P28)。

    完全一致、またはどちらかがもう片方を含むことを「一致」とする。送り仮名の差
    (「立ち入る」と「立ち入」)を同じ動詞として扱うためで、形態素解析は使わない。

    ただし**使役の有無だけが違う組は一致としない**(P28)。「就業」と「就業させる」は
    別の行為(自ら働く／人を働かせる)なので、送り仮名の差と同じには扱えない。
    """
    if not core_verb:
        return False, "中心の動詞が空(抜き出しに失敗している)"
    if not past_verbs:
        return False, "比べる相手の動詞が無い(過去の語句が無い Action)"
    for past in past_verbs:
        if core_verb == past:
            return True, f"過去の語句の動詞 {past!r} と一致"
        if is_causative(core_verb) != is_causative(past):
            # P28: 片方だけが使役。含んでいても別の行為として扱う
            continue
        if core_verb in past or past in core_verb:
            return True, f"過去の語句の動詞 {past!r} と送り仮名の差だけで一致"
    return False, f"過去の語句の動詞 {past_verbs} のどれとも一致しない"


def route_by_verb(core_verb: str, ledger: ActionLedger) -> "VerbRouting":
    """手順3a: 中心の動詞を台帳の過去の動詞と比べ、寄せる先を決める(P27)。

    一致が1つならその Action に寄せる。2つ以上なら人に回す(どちらの行為かは人の
    判断)。1つも無ければ手順3c(同義語の判定)へ進む。
    """
    matches: list[dict] = []
    compared: dict[str, list[str]] = {}
    for entry in ledger.entries:
        verbs = entry.core_verbs()
        compared[entry.name] = list(verbs)
        matched, why = core_verbs_match(core_verb, verbs)
        if matched:
            matches.append({"name": entry.name, "reason": why})
    if len(matches) == 1:
        reason = f"動詞 {core_verb!r} が {matches[0]['name']!r} の過去の動詞と一致"
    elif len(matches) > 1:
        names = "、".join(m["name"] for m in matches)
        reason = f"動詞 {core_verb!r} が2つ以上の Action と一致({names})ので人に回す"
    else:
        reason = f"動詞 {core_verb!r} と一致する過去の動詞が台帳に無い"
    return VerbRouting(
        core_verb=core_verb, matches=matches, compared=compared, reason=reason
    )


def check_extraction(
    clause_text: str, core_verb: str, ledger: ActionLedger
) -> "ExtractionCheck":
    """手順3b: 抜き出した動詞のほかに、台帳の過去の動詞が条文に現れるか(P29)。

    現れたら、抜き出しが条文の別の行為を拾い落としている恐れがあるので人に回す。
    短い動詞(1〜2文字)で偶然当たることがあるため、当たった動詞の文字数も残す。
    """
    hits: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for entry in ledger.entries:
        for verb in entry.core_verbs():
            if not verb or (entry.name, verb) in seen:
                continue
            if core_verbs_match(core_verb, [verb])[0]:
                # 抜き出した動詞そのもの(送り仮名の差を含む)は数えない
                continue
            if verb in clause_text:
                seen.add((entry.name, verb))
                hits.append(
                    {"action": entry.name, "core_verb": verb, "length": len(verb)}
                )
    return ExtractionCheck(core_verb=core_verb, hits=hits)


class ActionNormalizer:
    """Action 正規化の本体。LLM は差し替えられる(単体テスト用。5.2節)。"""

    def __init__(self, llm: JsonLlm, *, temperature: float = TEMPERATURE) -> None:
        self.llm = llm
        self.temperature = temperature
        self.calls = 0

    # ---- 各手順 ----

    def _ask(self, prompt: str) -> dict:
        self.calls += 1
        return self.llm.complete_json(prompt, temperature=self.temperature)

    def _extract_surface(
        self,
        clause_text: str,
        clause_ref: str,
        context: Optional[list[dict]],
    ) -> tuple[list[SurfaceCandidate], str]:
        """手順1と手順2。候補ごとに様相を削り、条文にあるかを確かめる。"""
        prompt = SURFACE_PROMPT.format(
            clause_ref=clause_ref,
            clause_text=clause_text,
            context_block=_context_block(context),
        )
        parsed = self._ask(prompt)
        raw = parsed.get("candidates")
        if not isinstance(raw, list) or not raw:
            # 1つだけ返す形(旧版のプロンプトに合わせた応答)も受ける
            raw = [{"surface": parsed.get("surface", ""), "core_verb": parsed.get("core_verb", "")}]
        candidates: list[SurfaceCandidate] = []
        for item in raw[:MAX_SURFACE_CANDIDATES]:
            if not isinstance(item, dict):
                continue
            check = check_surface(str(item.get("surface", "")), clause_text)
            verb, _removed = _strip_modality_from_verb(str(item.get("core_verb", "")))
            candidates.append(SurfaceCandidate(check=check, core_verb=verb))
        return candidates, str(parsed.get("rationale", ""))

    def _judge_synonym(
        self,
        candidate: SurfaceCandidate,
        ledger: ActionLedger,
    ) -> SynonymJudgment:
        """手順3c: 動詞の一致が無かったときだけ、同義語かを LLM に聞く(P27・W1)。

        渡すのは中心の動詞と、台帳の Action の名前・過去の動詞だけである。**定義は
        渡さない**(W1)。第37回の誤統合8件は、定義を読んで「一番近い既存」を選んだ
        結果だった(抽象の「提供」への寄せが5件。前段 7.4節)。

        v0.9 からは、この答えで既存に寄せることはしない(P33)。答えは提案として
        Trace に残すだけなので、候補は全段に戻してある。
        """
        entries = synonym_candidates(ledger)
        offered = {e.name: e.core_verbs() for e in entries}
        prompt = SYNONYM_PROMPT.format(
            core_verb=candidate.core_verb,
            verb_block=_verb_block(entries),
            no_match=NO_MATCH,
        )
        parsed = self._ask(prompt)
        raw = str(parsed.get("synonym_of", "")).strip()
        answer: Optional[str] = raw if raw in offered else None
        reason = str(parsed.get("reason", ""))
        off_list = bool(raw) and answer is None and raw != NO_MATCH
        if off_list:
            # 閉じた選択を外れた答え(台帳に無い名前)は「提案なし」として扱う(P5)。
            # v0.9 では、どちらにしても出力は新規候補である(P33)
            reason = (
                f"[候補に渡していない名前 {raw!r}(台帳の外)が返されたので"
                "提案なしとして扱った] " + reason
            )
        return SynonymJudgment(
            core_verb=candidate.core_verb,
            offered=offered,
            answer=answer,
            reason=reason,
            raw_answer=raw,
            off_list=off_list,
        )

    def _propose_action(
        self,
        clause_text: str,
        clause_ref: str,
        context: Optional[list[dict]],
        candidate: SurfaceCandidate,
        ledger: ActionLedger,
    ) -> NewActionProposal:
        prompt = PROPOSAL_PROMPT.format(
            clause_ref=clause_ref,
            clause_text=clause_text,
            context_block=_context_block(context),
            surface=candidate.surface,
            core_verb=candidate.core_verb,
            ledger_block=ledger.prompt_block(),
        )
        parsed = self._ask(prompt)
        quotes = [str(q) for q in (parsed.get("basis_quotes") or [])]
        parent = parsed.get("parent")
        name = str(parsed.get("name", "")).strip()
        definition = str(parsed.get("definition", "")).strip()
        kind = str(parsed.get("kind") or ACTION_CONCRETE).strip()
        return NewActionProposal(
            name=name,
            definition=definition,
            kind=kind if kind in (ACTION_CONCRETE, ACTION_ABSTRACT) else ACTION_CONCRETE,
            parent_suggestion=(str(parent) if parent else None),
            basis_quotes=quotes,
            # 定義の根拠の語句が条文に実在するかをプログラムで確かめる(PU4)
            basis_verified=[q.strip().strip("「」") in clause_text for q in quotes],
            # P16: 名前と定義に規範の様相の語が入っていないか。打ち消しだけの
            # 「ない」は見ない(定義は否定で状態を説明することがある。modality.py)
            name_modality=find_normative_modality(name),
            definition_modality=find_normative_modality(definition),
        )

    # ---- 本体 ----

    def normalize(
        self,
        clause_text: str,
        clause_ref: str,
        ledger: ActionLedger,
        *,
        context: Optional[list[dict]] = None,
    ) -> ActionNormalizationResult:
        """1条文を正規化する。台帳は書き換えない(台帳の更新は呼び出し側の判断)。

        手順は v0.7 で変わった(P27。4.7節)。寄せるかどうかは**動詞の規則**で決め、
        LLM は語句と動詞の抜き出し(手順1)と、同義語の判定(手順3c)だけを行う。
        v0.9 では、3c の答えで寄せることをやめた(P33。4.8節)。3a で動詞が一致しなければ
        必ず新規候補にし、3c の答えは提案として Trace に残す。
        """
        started = time.monotonic()
        self.calls = 0

        candidates, _rationale = self._extract_surface(clause_text, clause_ref, context)
        if not candidates:
            # 抜き出しに失敗(応答が空)。条文そのものを語句として扱い、ゲートに乗せる
            candidates = [
                SurfaceCandidate(check=check_surface("", clause_text), core_verb="")
            ]
        primary = candidates[0]

        # 手順3a(プログラム): 動詞を比べる
        routing = route_by_verb(primary.core_verb, ledger)
        # 手順3b(プログラム): 抜き出しを確かめる(P29)
        extraction = check_extraction(clause_text, primary.core_verb, ledger)

        synonym: Optional[SynonymJudgment] = None
        if routing.single_match is not None:
            choice = routing.single_match
            route = "3a"
            reason = routing.reason
        elif routing.ambiguous:
            # 一致が2つ以上。1つ目に寄せたうえで人に回す(どちらの行為かは人の判断)
            choice = routing.matches[0]["name"]
            route = "3a"
            reason = routing.reason
        else:
            # P33: 3c の答えでは寄せない。必ず新規候補(手順4)にし、答えは提案として残す
            synonym = self._judge_synonym(primary, ledger)
            choice = NO_MATCH
            route = "4"
            if synonym.answer is not None:
                reason = (
                    f"{routing.reason}／同義語の提案あり(寄せない。P33): "
                    f"{synonym.answer!r} — {synonym.reason}"
                )
            else:
                reason = f"{routing.reason}／同義語の提案も無い: {synonym.reason}"

        run = NormalizationRun(
            temperature=self.temperature,
            candidates=candidates,
            choice=choice,
            reason=reason,
            # 定義は手順3c に渡していないので、定義のどの部分かは答えさせない(W1)
            definition_part="",
            route=route,
            considered=[],
        )

        proposal: Optional[NewActionProposal] = None
        duplicate: Optional[DuplicateCheck] = None
        existing_kind = ACTION_CONCRETE
        if choice == NO_MATCH:
            # 手順4(旧 手順5): 新規候補の名前・定義・段の案
            proposal = self._propose_action(
                clause_text, clause_ref, context, primary, ledger
            )
            duplicate = ledger.duplicate_check(proposal.name, proposal.definition)
            normalized = proposal.name
            is_new = True
        else:
            normalized = choice
            is_new = False
            entry = ledger.find(choice)
            existing_kind = entry.kind if entry else ACTION_CONCRETE

        action = ActionRef(
            surface=primary.surface,
            normalized=normalized,
            # P6: 前段は親を書かない。v1.10 で IR の parent そのものを廃止した(D78)ので、
            # 新規候補の親の案は Trace の new_action_proposal にだけ置く
            is_new=is_new,
            approved_by=None,  # D53: 承認は人
        )
        gates = ReviewGates(
            new_action_unapproved=is_new and action.approved_by is None,
            action_surface_unverified=not primary.check.ok,
            # 語句の候補が2つ(P17)・動詞の一致が2つ以上(P27)・条文に台帳の別の動詞が
            # 残っている(P29)のいずれか
            action_surface_ambiguous=(
                len(candidates) > 1 or routing.ambiguous or extraction.flagged
            ),
            # P33: 3c の答えでは寄せないので、新規候補にしたうえで提案を添える。
            # action_synonym_merge(v0.8 まで)は廃止した(RETIRED_GATES)
            action_synonym_suggested=synonym is not None and synonym.answer is not None,
            action_abstract_selected=(
                existing_kind == ACTION_ABSTRACT
                if not is_new
                else proposal is not None and proposal.kind == ACTION_ABSTRACT
            ),
            action_name_rule=bool(proposal and proposal.breaks_name_rule),
            action_possible_duplicate=bool(duplicate and duplicate.flagged),
        )
        trace = ActionNormalizationTrace(
            run=run,
            verb_routing=routing,
            extraction_check=extraction,
            synonym_judgment=synonym,
            candidates_considered=[],
            new_action_proposal=proposal,
            duplicate_check=duplicate,
            elapsed_seconds=time.monotonic() - started,
            llm_calls=self.calls,
        )
        return ActionNormalizationResult(
            action=action, trace=trace, gates=gates, _existing_kind=existing_kind
        )


def _strip_modality_from_verb(core_verb: str) -> tuple[str, list[str]]:
    """中心の動詞から様相を落とす(「放置しない」→「放置」)。

    中心の動詞は語句の中から抜き出させるので、禁止の条文では様相が付いてくる。
    動詞の一致の検査(P15)で比べるのは行為の側なので、ここでも落とす。
    """
    from .modality import strip_modality

    cleaned = core_verb.strip().strip("「」『』\"'“” 　\n\t。、").strip()
    return strip_modality(cleaned)


# --------------------------------------------------------------------------
# LLM の実装
# --------------------------------------------------------------------------


class OllamaJsonLlm:
    """②と同じローカルのモデル(Ollama)で動かす(P11)。"""

    def __init__(
        self,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 600,
    ) -> None:
        from src.common.ollama_client import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL

        self.model = model or DEFAULT_MODEL
        self.base_url = (base_url or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        self.timeout = timeout

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        from src.common.ollama_client import call_ollama_json

        return call_ollama_json(
            prompt,
            model=self.model,
            base_url=self.base_url,
            timeout=self.timeout,
            temperature=temperature,
        )


class ScriptedJsonLlm:
    """決められた応答を順に返す LLM(単体テスト用。Ollama なしで通る)。"""

    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.temperatures: list[float] = []

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        self.prompts.append(prompt)
        self.temperatures.append(temperature)
        if not self.responses:
            raise AssertionError("ScriptedJsonLlm: 応答が足りません")
        return self.responses.pop(0)


def modality_examples() -> tuple[str, ...]:
    """プログラムが削る様相の語(報告用)。"""
    return MODALITY_WORDS


def name_rule_words() -> tuple[str, ...]:
    """名前・定義の検査に使う様相の語(報告用。P16)。"""
    return NORMATIVE_MODALITY_WORDS
