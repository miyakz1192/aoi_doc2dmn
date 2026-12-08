"""事実の抽出の保留用の候補の追加(testdata/candidates/candidates_round6.json)のテスト。

第62回パートB。round5 の20件のうち**評価に入れられたのは6件だけ**だった
（14件は、許可の取得が主の規範の型9件と、出来事をきっかけにする型5件）。
評価に入れられる件を15件前後にするために15件足した。

| 確かめること | 根拠 |
| --- | --- |
| 15件で、id の重なりが無い | パートB1 |
| round3〜round5、および正解を作った条文と、本文が重ならない | パートB1・P20 |
| （この候補から作った正解は、自分自身との衝突なので比べる相手に入れない） | 第64回パートA |
| 正解の案・②の分類器の結果が入っていない | P20 |
| 外す型（許可の取得・出来事のきっかけ・評価の判断・「/」・空欄）に当たらない | パートB2 |
| 原典の .docx から逐語で写してある（落としたのは番号だけ） | パートB1 |
| 既存の行為の見込みが半分以上 | パートB3 |
| 同じ話題の条文が2〜3件ずつ続く | パートB3 |
| 1件ずつ、外す型に当たらない理由が note にある | パートB4 |
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
CAND_DIR = ROOT / "testdata" / "candidates"
ROUND6_PATH = CAND_DIR / "candidates_round6.json"

FORBIDDEN_KEYS = (
    "expected",
    "expected_alternatives",
    "oracle",
    "oracle_labels",
    "classifier_result",
    "alt_labels",
    "review",
    "ledger_updates",
    "facts",
    "ir",
    "action_gold",
)

#: パートB2 で抜き出さないと決めた型の語
ESCALATION_WORDS = ("許可を得", "許可を受け", "承認を得", "承認を受け", "許可制",
                    "承認が必要", "許可が必要", "届け出る", "届出る")
TRIGGER_WORDS = ("があったとき", "があった場合", "請求があ", "申出", "申し出",
                 "採用するとき", "採用の際", "退職した", "の際に", "定期的に",
                 "発生した場合", "発生したとき")
JUDGMENT_WORDS = ("社会通念", "相当な範囲", "公序良俗", "不審な", "十分な強度",
                  "盗み見", "必要最低限", "やむを得ない", "良識の範囲")

#: 既存の行為（この時点の層3が使っている11個のうち、候補に出うるもの）
EXISTING_ACTIONS = ("使用", "保存", "送信", "操作", "共有", "放置", "立入り",
                    "労働指示", "伝達", "同伴", "提供")

#: P35: 取り出す条件の4種類
CONDITION_KINDS = ("対象", "主体の属性", "状況", "状態")


@pytest.fixture(scope="module")
def round6() -> dict:
    return json.loads(ROUND6_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def previous() -> set[str]:
    """これまでの候補と、正解を作った条文の本文。"""
    out: set[str] = set()

    def collect(obj):
        if isinstance(obj, dict):
            # この候補ファイルから作った正解（第64回パートA の保留用13件・外した8件）は
            # 「これまでの条文」ではない。自分自身との衝突になるので飛ばす
            source = obj.get("source")
            if isinstance(source, dict) and str(
                source.get("candidates", "")
            ).endswith("candidates_round6.json"):
                return
            for key, value in obj.items():
                if key in ("text_raw", "text", "clause_text") and isinstance(value, str):
                    out.add(value.strip())
                else:
                    collect(value)
        elif isinstance(obj, list):
            for value in obj:
                collect(value)

    for pattern in (
        "candidates/candidates_round*.json",
        "clauses/*.json",
        "action_gold/*.json",
        "ir_gold/*.json",
        "fact_gold/*.json",
    ):
        for path in (ROOT / "testdata").glob(pattern):
            if path.name == "candidates_round6.json":
                continue
            collect(json.loads(path.read_text(encoding="utf-8")))
    return out


def test_there_are_fifteen_candidates_with_unique_ids(round6):
    """パートB1: 15件で、id の重なりが無い。"""
    cands = round6["candidates"]
    assert len(cands) == 15
    ids = [c["candidate_id"] for c in cands]
    assert len(set(ids)) == 15
    locators = [c["source"]["locator"] for c in cands]
    assert len(set(locators)) == 15
    assert round6["_meta"]["counts"]["candidates"] == 15
    assert round6["_meta"]["task"] == "round62_partB"
    assert all(c["task"] == "round62_partB" for c in cands)


def test_no_candidate_repeats_an_earlier_clause(round6, previous):
    """P20: これまでの候補・正解と本文が重ならない（部分一致も見る）。"""
    problems = []
    for c in round6["candidates"]:
        text = c["text_raw"]
        for old in previous:
            if old and (text in old or old in text):
                problems.append((c["candidate_id"], old))
    assert problems == []


def test_no_answer_is_attached(round6):
    """P20: 正解の案・②の分類器の結果が入っていない（保留用として使うため）。"""
    blob = json.dumps(round6, ensure_ascii=False)
    for c in round6["candidates"]:
        for key in FORBIDDEN_KEYS:
            assert key not in c, (c["candidate_id"], key)
    # 軸1・軸2（②の分類器の出力）も入れていない
    assert "axis1" not in blob and "axis2" not in blob
    assert round6["_meta"]["status"] == "pending_human_review"
    assert len(round6["_meta"]["not_run"]) >= 3


def test_the_excluded_types_are_not_in_the_candidates(round6):
    """パートB2: 許可の取得・出来事のきっかけ・評価の判断の型を入れていない。"""
    problems = []
    for c in round6["candidates"]:
        text = c["text_raw"]
        for word in ESCALATION_WORDS + TRIGGER_WORDS + JUDGMENT_WORDS:
            if word in text:
                problems.append((c["candidate_id"], word))
    assert problems == []


def test_no_slash_choice_or_blank_remains(round6):
    """D72・空欄: 選択肢が残る条文、空欄を含む条文を入れていない。"""
    for c in round6["candidates"]:
        text = c["text_raw"]
        assert "/" not in text, c["candidate_id"]
        assert "／" not in text, c["candidate_id"]
        assert "　　" not in text, c["candidate_id"]
        assert "○" not in text, c["candidate_id"]
        assert text[0] not in "・※①②③④⑤⑥⑦⑧⑨⑩", c["candidate_id"]
        assert not re.match(r"^第[０-９一二三四五六七八九十]+条", text)
        assert text.endswith("。"), c["candidate_id"]
        assert text.strip() == text


def test_no_candidate_points_at_another_article(round6):
    """1文で読めること（前項・前条・「以下のとおり」で他を参照しない）。"""
    for c in round6["candidates"]:
        for word in ("前項", "前条", "前各号", "以下のとおり", "次のとおり", "上記",
                     "参照のこと", "以下の内容を含む"):
            assert word not in c["text_raw"], (c["candidate_id"], word)


def test_the_clause_text_is_verbatim_from_the_source(round6):
    """パートB1: 原典の .docx から読み直して照合する（落としたのは番号だけ）。"""
    docx = pytest.importorskip("docx")
    docs = {
        "IPA": docx.Document(
            ROOT / "testdata" / "sources" / "ipa_security_regulations_sample.docx"
        ),
        "厚生労働省": docx.Document(
            ROOT / "testdata" / "sources" / "mhlw_model_rules_sample.docx"
        ),
    }
    for c in round6["candidates"]:
        loc = c["source"]["locator"]
        key = "IPA" if c["source"]["name"].startswith("IPA") else "厚生労働省"
        doc = docs[key]
        if loc.startswith("P"):
            para_no, sent_no = loc[1:].split(".")
            text = doc.paragraphs[int(para_no) - 1].text.strip()
            parts = [s.strip() for s in re.split(r"(?<=。)", text) if s.strip()]
            source_line = parts[int(sent_no) - 1]
        else:
            m = re.match(r"T(\d+)\.R(\d+)\.C(\d+)\.L(\d+)", loc)
            assert m, loc
            ti, ri, ci, li = (int(g) for g in m.groups())
            source_line = doc.tables[ti - 1].rows[ri - 1].cells[ci - 1].text.split(
                "\n"
            )[li - 1].strip()
        assert c["text_raw"] in source_line, (c["candidate_id"], source_line)
        dropped = source_line.replace(c["text_raw"], "")
        assert re.fullmatch(r"[第０-９条　 ①-⑭]*", dropped), (
            c["candidate_id"],
            dropped,
        )


def test_the_source_fields_are_filled(round6):
    """出典（文書・節・URL・位置・抜き出しの注記）がそろっている。"""
    for c in round6["candidates"]:
        src = c["source"]
        assert src["name"].startswith(("IPA", "厚生労働省"))
        assert src["section"].strip()
        assert src["url"].startswith("https://")
        assert src["locator"][0] in "PT"
        assert src["extraction_note"].strip()


def test_most_candidates_point_at_an_existing_action(round6):
    """パートB3: 既存の行為の見込みが半分以上（既存の列の再利用を測るため）。"""
    cands = round6["candidates"]
    existing = [c for c in cands if "新規" not in c["expected_action_hint"]]
    assert len(existing) >= len(cands) / 2
    assert len(existing) == 13
    assert round6["_meta"]["counts"]["existing_action_hint"] == 13
    assert round6["_meta"]["counts"]["new_action_hint"] == 2
    for c in existing:
        assert c["expected_action_hint"] in EXISTING_ACTIONS, c["candidate_id"]


def test_the_topics_come_in_groups_of_two_or_three(round6):
    """パートB3: 同じ話題の条文が2〜3件ずつ続く。"""
    topics = round6["_meta"]["topics"]
    assert len(topics) >= 5
    for t in topics:
        assert t["reason"].strip()
        assert t["count"] == sum(
            1 for c in round6["candidates"] if c["topic"] == t["topic"]
        )
        assert 1 <= t["count"] <= 3, t
    assert sum(t["count"] for t in topics) == len(round6["candidates"])
    # 1件だけの話題は1つまで
    assert sum(1 for t in topics if t["count"] == 1) <= 1
    # 同じ話題は続いて並んでいる
    order = [c["topic"] for c in round6["candidates"]]
    assert len(set(order)) == len([
        t for i, t in enumerate(order) if i == 0 or order[i - 1] != t
    ])


def test_the_four_condition_kinds_are_covered(round6):
    """P35: 対象・主体の属性・状況・状態の4種類が入る。"""
    kinds = round6["_meta"]["condition_kinds"]
    assert set(kinds) == set(CONDITION_KINDS)
    ids = {c["candidate_id"] for c in round6["candidates"]}
    for kind, listed in kinds.items():
        assert listed, kind
        assert set(listed) <= ids
    for c in round6["candidates"]:
        assert c["condition_kinds_hint"]
        assert set(c["condition_kinds_hint"]) <= set(CONDITION_KINDS)


def test_every_candidate_says_why_it_is_not_an_excluded_type(round6):
    """パートB4: 1件ずつ、外す型に当たらない理由を一言 note に書く。"""
    for c in round6["candidates"]:
        assert len(c["note"]) >= 15, c["candidate_id"]
    assert round6["_meta"]["excluded_types"]
    assert round6["_meta"]["preferred_type"].strip()
    assert round6["_meta"]["document_split_note"].strip()
