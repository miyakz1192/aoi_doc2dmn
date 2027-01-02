"""通則編 3-5 を既存の前段に流す試しのテスト（第132回 パートA）。

**このテストは LLM を呼ばない。**偽の LLM（手書きの IR 2枚から答えを作る口）と、
採点の関数だけを確かめる。本物の LLM で流す口が、手書きの IR 2枚・
`testdata/procedure/` のファイルを読まないことも、開いたファイルを見張って確かめる
（パートA の3）。
"""
from __future__ import annotations

import builtins
import json
import re
from pathlib import Path

import pytest

from src.common import mem_guard
from src.trials import ppc_3_5_frontstage as trial

ROOT = Path(__file__).resolve().parents[1]

# 付録1.1 の表（単位・文・字数・属する表）。承認済み
APPENDIX_UNITS: tuple[tuple[str, str, int, str], ...] = (
    ("U01", "S041", 138, "要否"),
    ("U02", "S043", 141, "要否"),
    ("U03", "S044", 60, "要否"),
    ("U04", "S045", 140, "要否"),
    ("U05", "S046", 128, "要否"),
    ("U06", "S078", 117, "要否"),
    ("U07", "S079", 66, "義務者"),
    ("U08", "S081", 117, "義務者"),
    ("U09", "S082", 28, "義務者"),
    ("U10", "S083", 82, "義務者"),
    ("U11", "S116", 156, "義務者"),
    ("U12", "S129", 102, "義務者"),
)

# 付録1.4 の枠の数（U07・U09 は条件を挙げていない文なので0）
APPENDIX_FRAMES: dict[str, int] = {
    "U01": 2, "U02": 1, "U03": 1, "U04": 1, "U05": 1, "U06": 1,
    "U07": 0, "U08": 1, "U09": 0, "U10": 2, "U11": 2, "U12": 2,
    "W1": 7, "W2": 3,
}


# --------------------------------------------------------------------------
# 単位（付録1.1）
# --------------------------------------------------------------------------


def test_the_units_match_the_appendix() -> None:
    """単位・文・字数・属する表が付録1.1 の表と一致する。"""
    sentences = trial.load_sentences(ROOT)
    got = tuple(
        (u.unit_id, u.sentences[0], len(trial.unit_text(u, sentences)), u.table)
        for u in trial.UNITS
        if not u.is_whole
    )
    assert got == APPENDIX_UNITS


def test_the_two_whole_units_are_the_six_sentences_each() -> None:
    """まとめた2件は、同じ6文をつないだ 724字・551字である。"""
    sentences = trial.load_sentences(ROOT)
    whole = {u.unit_id: trial.unit_text(u, sentences) for u in trial.UNITS if u.is_whole}
    assert len(whole["W1"]) == 724
    assert len(whole["W2"]) == 551
    # 1文ずつの12件をつないだものと同じ（流す文は1つの書き起こしから作る）
    assert whole["W1"] == "".join(sentences[s] for s in trial.REPORT_SENTENCES)
    assert whole["W2"] == "".join(sentences[s] for s in trial.DUTY_SENTENCES)


def test_the_clause_ref_keeps_the_form_of_the_appendix() -> None:
    sentences = trial.load_sentences(ROOT)
    first = trial.clause_input(trial.UNITS_BY_ID["U01"], sentences)
    assert first.clause_ref == "個人情報保護法ガイドライン（通則編）3-5（S041）"
    assert first.actor == "あおい"
    whole = trial.clause_input(trial.UNITS_BY_ID["W1"], sentences)
    assert whole.clause_ref == (
        "個人情報保護法ガイドライン（通則編）3-5（S041・S043・S044・S045・S046・S078）"
    )


# --------------------------------------------------------------------------
# 採点の表（付録1.4）
# --------------------------------------------------------------------------


def test_the_frames_match_the_approved_table() -> None:
    """枠の数が付録1.4 と一致し、1文ずつの12件の合計が14である。"""
    assert {k: len(v) for k, v in trial.FRAMES.items()} == APPENDIX_FRAMES
    assert trial.TOTAL_FRAMES == 14


def test_the_words_of_each_frame_are_in_the_sentence() -> None:
    """枠の語句は、その文にそのまま現れる（U05 の数字の言い換えだけが例外）。"""
    sentences = trial.load_sentences(ROOT)
    paraphrases = {"1,000人", "1000人", "秘匿化"}
    for unit in trial.UNITS:
        if unit.is_whole:
            continue
        text = trial.unit_text(unit, sentences)
        for frame in trial.FRAMES[unit.unit_id]:
            in_text = [w for w in frame if w in text]
            assert in_text, f"{unit.unit_id} の枠 {frame} の語句が文に無い"
            for word in frame:
                if word not in text:
                    assert word in paraphrases, f"{unit.unit_id}: {word}"


def test_a_value_that_copies_the_whole_sentence_hits_one_frame_only() -> None:
    """(i) 文を丸ごと写した値が1つだけのとき、当たりは1つ。"""
    sentences = trial.load_sentences(ROOT)
    whole = trial.unit_text(trial.UNITS_BY_ID["U01"], sentences)
    scored = trial.score_values("U01", [whole])
    assert scored["枠"] == 2
    assert scored["当たり"] == 1
    assert scored["余分な取り出し"] == []


def test_the_count_is_the_assignment_that_hits_the_most() -> None:
    """(ii) 1つの値が2つの枠の語句を含み、ほかの値が片方だけを含むとき、両方当たる。"""
    # 「委託先に通知した」は ［委託先］ と ［通知］ の両方を含み、「委託先」は片方だけ
    scored = trial.score_values("U10", ["委託先に通知した", "委託先"])
    assert scored["当たり"] == 2
    assert sorted(h["枠"] for h in scored["当たった値と枠"]) == sorted(
        ["［委託先］", "［通知］"]
    )
    assert scored["余分な取り出し"] == []
    # 値の順を入れ替えても同じ数になる（最大マッチング）
    assert trial.score_values("U10", ["委託先", "委託先に通知した"])["当たり"] == 2


def test_a_word_only_in_the_quote_does_not_hit() -> None:
    """(iii) 引用にだけ語句があり、値に無いときは当たらない。"""
    result = {
        "elements": {
            "element2": {
                "trace": {
                    "conditions": [
                        {"quote": "要配慮個人情報が含まれる個人データ", "value": "個人データ"}
                    ]
                }
            }
        }
    }
    assert trial.condition_values(result) == ["個人データ"]
    scored = trial.score_values("U02", trial.condition_values(result))
    assert scored["当たり"] == 0
    assert scored["余分な取り出し"] == ["個人データ"]


def test_a_value_cannot_take_two_frames() -> None:
    """1つの値で当てられる枠は1つ（値が1つなら当たりも1つ）。"""
    assert trial.score_values("U10", ["委託先に通知した"])["当たり"] == 1


def test_the_verdict_follows_the_appendix() -> None:
    """付録1.5 の区分の境目。"""
    assert trial.verdict(12, 12) == "成功"
    assert trial.verdict(12, 11) == "部分的な成功"
    assert trial.verdict(11, 12) == "部分的な成功"
    assert trial.verdict(8, 8) == "部分的な成功"
    assert trial.verdict(7, 8) == "失敗"
    assert trial.verdict(8, 7) == "失敗"


# --------------------------------------------------------------------------
# 偽の LLM で最後まで通る（パートA の完了の条件）
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def fake_run(tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("ppc_3_5_fake")
    result = trial.run_units(
        trial.UNITS, llm=trial.fake_llm(ROOT), out_dir=out, verbose=False
    )
    result["out_dir"] = str(out)
    return result


def test_every_unit_runs_to_the_end_with_the_fake_llm(fake_run: dict) -> None:
    """14単位すべてが第1要素から第4要素まで通り、型と生成器も通る。"""
    assert fake_run["止めた理由"] is None
    assert len(fake_run["単位"]) == len(trial.UNITS)
    for unit in fake_run["単位"]:
        assert unit["error"] is None, unit["単位"]
        assert unit["result"] is not None
        assert unit["配線"]["型"] is True, unit["単位"]
        assert unit["配線"]["生成器"] is True, unit["単位"]


def test_the_score_can_be_recounted_from_the_saved_files(fake_run: dict) -> None:
    """採点は保存した結果から数え直せる（LLM を呼ばずに同じ数が出る）。"""
    first = trial.score_dir(fake_run["out_dir"])
    second = trial.score_dir(fake_run["out_dir"])
    assert first == second
    assert first["まとめ"]["1文ずつの件数"] == 12
    assert first["まとめ"]["枠"] == 14
    # 保存したファイルから数えた当たりは、結果の中の値から数えたものと同じ
    for row in first["行"]:
        saved = json.loads(
            (Path(fake_run["out_dir"]) / f"{row['単位']}.json").read_text(
                encoding="utf-8"
            )
        )
        values = trial.condition_values(saved["result"])
        assert row["当たり"] == trial.score_values(row["単位"], values)["当たり"]


def test_the_registry_is_fresh_for_every_unit(fake_run: dict) -> None:
    """単位ごとにまっさらな登録簿から始める（条文の間の教え込みをしない）。

    登録簿は Action「送信」1件・fact 0件なので、どの単位でも「寄せ先の候補」は
    同じ1件である。教え込んでいれば、後の単位ほど台帳が増える。
    """
    for unit in fake_run["単位"]:
        trace = unit["result"]["elements"]["element1"]["trace"]
        assert list(trace["verb_routing"]["compared"]) == ["送信"]


def test_the_registry_on_disk_is_not_touched(tmp_path) -> None:
    """`registry/` には反映しない（D43 と同じ持ち回り）。"""
    path = ROOT / trial.REGISTRY_PATH
    before = path.read_bytes()
    trial.run_units(
        (trial.UNITS_BY_ID["U01"],),
        llm=trial.fake_llm(ROOT),
        out_dir=tmp_path,
        verbose=False,
    )
    assert path.read_bytes() == before
    # 流す前の登録簿は Action「送信」1件（条文から作った fact はまだ無い）
    registry = json.loads(before.decode("utf-8"))
    assert [a["name"] for a in registry["action_ledger"]] == ["送信"]
    assert all(
        f.get("defined_by", "").startswith("あおいの既存DMN")
        for f in registry["fact_registry"]
    )


# --------------------------------------------------------------------------
# 本物の口は手書きの IR を読まない（パートA の3）
# --------------------------------------------------------------------------


class _StubLlm:
    """本物の口の代わりに置く、何も読まない LLM（答えは空）。"""

    model = "stub"

    def complete_json(self, prompt: str, *, temperature: float) -> dict:
        if trial.SURFACE_PROMPT_MARKER in prompt:
            return {"candidates": [{"surface": "報告", "core_verb": "報告"}]}
        if trial.ROW_PROMPT_MARKER in prompt:
            return {"columns": {}, "rows": [], "level": "禁止"}
        return {}


def _watch_opened_files(monkeypatch) -> list[str]:
    """開いたファイルの名前を集める（`open` と `Path` の口の両方を見張る）。"""
    opened: list[str] = []
    real_open = builtins.open
    real_path_open = Path.open
    real_read_text = Path.read_text
    real_read_bytes = Path.read_bytes

    def note(target) -> None:
        opened.append(str(target))

    def watched_open(file, *args, **kwargs):
        note(file)
        return real_open(file, *args, **kwargs)

    def watched_path_open(self, *args, **kwargs):
        note(self)
        return real_path_open(self, *args, **kwargs)

    def watched_read_text(self, *args, **kwargs):
        note(self)
        return real_read_text(self, *args, **kwargs)

    def watched_read_bytes(self, *args, **kwargs):
        note(self)
        return real_read_bytes(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", watched_open)
    monkeypatch.setattr(Path, "open", watched_path_open)
    monkeypatch.setattr(Path, "read_text", watched_read_text)
    monkeypatch.setattr(Path, "read_bytes", watched_read_bytes)
    return opened


def test_the_real_mouth_does_not_read_the_handwritten_ir(monkeypatch, tmp_path) -> None:
    """本物の LLM で流す口は、手書きの IR 2枚・`testdata/procedure/` を読まない。"""
    called: dict = {}
    monkeypatch.setattr(
        mem_guard, "check", lambda *a, **k: called.setdefault("mem_guard", True)
    )
    monkeypatch.setattr(trial, "OllamaJsonLlm", lambda **kwargs: _StubLlm())
    llm = trial.real_llm(verbose=False)
    assert called.get("mem_guard") is True  # 流す前に呼ぶ（K193）

    opened = _watch_opened_files(monkeypatch)
    trial.run_units(
        (trial.UNITS_BY_ID["U01"], trial.UNITS_BY_ID["W2"]),
        llm=llm,
        out_dir=tmp_path,
        verbose=False,
    )
    forbidden = [p for p in opened if "testdata/procedure" in p.replace("\\", "/")]
    assert forbidden == []
    for name in trial.HANDWRITTEN_IR_FILES:
        assert not [p for p in opened if Path(name).name in p]


def test_the_fake_mouth_does_read_the_handwritten_ir(monkeypatch) -> None:
    """逆に、偽の口は2枚を読む（見張りが働いていることの確かめ）。"""
    opened = _watch_opened_files(monkeypatch)
    trial.fake_llm(ROOT)
    read = {p for p in opened if "testdata/procedure" in p.replace("\\", "/")}
    assert {Path(p).name for p in read} == {
        Path(name).name for name in trial.HANDWRITTEN_IR_FILES
    }


def test_the_real_mouth_is_the_only_one_that_calls_mem_guard() -> None:
    """`real_llm` は `mem_guard.check` を呼んでから Ollama の口を作る。"""
    source = Path(trial.__file__).read_text(encoding="utf-8")
    body = source.split("def real_llm(")[1].split("\ndef ")[0]
    assert "mem_guard.check" in body
    assert body.index("mem_guard.check") < body.index("OllamaJsonLlm(")


def test_the_trial_does_not_live_in_the_frontstage() -> None:
    """試しのコードは `src/stage3_frontstage/` の外に置く（前段は変えない）。"""
    assert Path(trial.__file__).parent.name == "trials"
