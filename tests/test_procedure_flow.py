"""決定表と業務フローをつなぐ最小の形のテスト（第128回 パートB・C）。

- 手で書いた IR 2枚が、型・封筒の検査・配線ジェネレータ・DMN エンジンを通り、
  承認済みの場面（P1〜P9・Q1〜Q5）がすべて一致すること（パートB）。
- 流れの定義（データ）と実行の部品で、承認済みの場面 F01〜F12 がすべて期待どおりに
  なること（パートC）。
- 期限の日付（起算点・30日／60日・土日祝・年末年始閉庁日の繰り下げ）。
- 流れの定義そのものの確かめ（行き先の無い状態・届かない状態・既定の行）。

**このテストは LLM を呼ばない。**事案はすべて架空で、実在の人物・組織は出てこない。
祝日として渡すのは、法律で日付が決まっている 2027-02-11（建国記念の日）と
2027-04-29（昭和の日）だけである（第128回 パートC の4）。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src.procedure.case_flow import FlowRunError, start_case
from src.procedure.deadline import ClosedDays, report_deadline
from src.procedure.flow_def import AUTO_TRIGGER, FlowDef, FlowDefError
from src.procedure.tables import DecisionTables
from src.stage3_generate.registry import Registry
from src.stage3_generate.run_ir_gold import run_one

ROOT = Path(__file__).resolve().parents[1]
FLOW_PATH = "testdata/procedure/leak_report_flow_v0.json"
REPORT_IR_PATH = "testdata/procedure/ppc_3_5_report.json"
DUTY_IR_PATH = "testdata/procedure/ppc_3_5_duty.json"

# 流れの側から渡す祝日（部品は持たない。第128回 パートC の2）
HOLIDAYS = (date(2027, 2, 11), date(2027, 4, 29))

OTHER = "その他"
SENSITIVE = "要配慮個人情報が含まれる"
FINANCIAL = "財産的被害が生じるおそれがある"
UNLAWFUL = "不正の目的をもって行われたおそれがある"
MANY = "1,000人を超える"
PROTECTED = "高度な暗号化その他の個人の権利利益を保護するために必要な措置が講じられている"
ENTRUSTED = "委託している"
NOTIFIED = "委託元に通知した"
# 知らない値（表の possible_values にも「その他」にも無い）
CHECKING = "確認中"
FACT_KEYS = (
    "sensitive_data",
    "financial_risk",
    "unlawful_purpose",
    "affected_count",
    "protection_measure",
    "notified_principal",
    "own_role",
    "entrustment",
)


def facts(**kw) -> dict:
    """事案の事実。書かないものはすべて予約語「その他」にする。"""
    out = {key: OTHER for key in FACT_KEYS}
    out.update(kw)
    return out


# --------------------------------------------------------------------------
# 承認済みの場面 F01〜F12（第128回 付録3.2。S1）
# --------------------------------------------------------------------------
FLOW_SCENARIOS: list[dict] = [
    {
        "id": "F01",
        "説明": "自社・要配慮・措置なし・確報の時点で全事項が判明",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False, "at": date(2027, 3, 4)}),
            ("確報を出した", {"全事項が判明している": True, "at": date(2027, 3, 25)}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": "2027-03-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F02",
        "説明": "自社・第3号（不正の目的）＋要配慮・措置なし → 確報は60日",
        "facts": facts(sensitive_data=SENSITIVE, unlawful_purpose=UNLAWFUL),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": True}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_3",
            "義務者": "自社",
            "確報の期限": "2027-04-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F03",
        "説明": "自社・要配慮・高度な暗号化あり → 報告は不要で終わる",
        "facts": facts(sensitive_data=SENSITIVE, protection_measure=PROTECTED),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "完了",
            "要否": "報告不要",
            "reason": "protected_S078",
            "義務者": None,
            "確報の期限": None,
            "本人への通知": "要らない",
            "記録": [],
        },
    },
    {
        "id": "F04",
        "説明": "自社は委託先・財産的被害・知った2日後に把握分を委託元に通知",
        "facts": facts(financial_risk=FINANCIAL, own_role="委託先", entrustment=ENTRUSTED),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            (
                "委託元に通知した",
                {"委託元は報告義務を負っている": True, "at": date(2027, 3, 3)},
            ),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告不要",
            "reason": "notified_principal_S041",
            "義務者": "委託元だけ（委託先は報告・本人通知とも免除）",
            "確報の期限": None,
            "本人への通知": "免除",
            "記録": ["委託元への通知"],
        },
    },
    {
        "id": "F05",
        "説明": "委託元・双方が取り扱う・1,000人超・委託先は未通知",
        "facts": facts(affected_count=MANY, own_role="委託元", entrustment=ENTRUSTED),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": True}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_4",
            "義務者": "委託元と委託先（連名で報告できる）",
            "確報の期限": "2027-03-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F06",
        "説明": "自社・要配慮・確報の時点で原因が未判明、後で判明 → 追完",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": False, "at": date(2027, 3, 30)}),
            ("追完した", {"全事項が判明している": True, "at": date(2027, 4, 20)}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": "2027-03-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報（把握分）", "追完"],
        },
    },
    {
        "id": "F07",
        "説明": "自社・1,000人超・2027-11-30 に知った（30日目が年末年始閉庁日）",
        "facts": facts(affected_count=MANY),
        "known_at": date(2027, 11, 30),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": True}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_4",
            "義務者": "自社",
            "確報の期限": "2028-01-04",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F08",
        "説明": "自社・財産的被害・2027-05-14 に知った（30日目が土曜、翌日が日曜）",
        "facts": facts(financial_risk=FINANCIAL),
        "known_at": date(2027, 5, 14),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": True}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_2",
            "義務者": "自社",
            "確報の期限": "2027-06-14",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F09",
        "説明": "自社・要配慮・2027-01-13 に知った（30日目が祝日）",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 1, 13),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": True}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": "2027-02-12",
            "本人への通知": "要る",
            "記録": ["速報", "確報"],
        },
    },
    {
        "id": "F10",
        "説明": "自社・本人の数が「約800人と思われるが、まだ数えている」 → 人に確かめる",
        "facts": facts(affected_count="約800人と思われるが、まだ数えている"),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"要否": "escalate", "本人への通知": "決められない"},
            "記録": [],
        },
    },
    {
        "id": "F11",
        "説明": "自社・要配慮・速報の時点で全事項を報告できた（速報と確報を兼ねる）",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": True, "at": date(2027, 3, 4)}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": None,
            "本人への通知": "要る",
            "記録": ["速報（確報を兼ねる）"],
        },
    },
    {
        "id": "F12",
        "説明": "速報の後で、報告対象事態でなかったと判明（本人への通知は未実施）",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False, "at": date(2027, 3, 4)}),
            ("報告対象事態でないと判明した", {}),
        ],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            # 決定表の結論を読まずに決まった通知（S140）は確定のまま残す（付録2.1）
            "本人への通知": "要らない",
            "未確定（参考）": {},
            "記録": ["速報"],
        },
    },
    {
        "id": "F13",
        "説明": "自社・要配慮・措置なし・「委託しているか」が確認中",
        "facts": facts(sensitive_data=SENSITIVE, entrustment=CHECKING),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {
                "要否": "報告要",
                "義務者": "escalate",
                "本人への通知": "要る",
            },
            "記録": [],
        },
    },
    {
        "id": "F14",
        "説明": "委託先・財産的被害・委託元に通知済み・「委託しているか」が確認中",
        "facts": facts(
            financial_risk=FINANCIAL,
            own_role="委託先",
            notified_principal=NOTIFIED,
            entrustment=CHECKING,
        ),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"本人への通知": "決められない"},
            "記録": [],
        },
    },
    {
        "id": "F15",
        "説明": "自社・要配慮・確報（把握分）→追完（一部）→追完（全部）",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": False, "at": date(2027, 3, 30)}),
            ("追完した", {"全事項が判明している": False, "at": date(2027, 4, 20)}),
            ("追完した", {"全事項が判明している": True, "at": date(2027, 5, 18)}),
        ],
        "expect": {
            "状態": "完了",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": "2027-03-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報（把握分）", "追完（一部）", "追完"],
        },
    },
    {
        "id": "F16",
        "説明": "F15 と同じで、「追完した」に全事項が判明しているかを渡さない",
        "facts": facts(sensitive_data=SENSITIVE),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            ("速報を出した", {"全事項を報告できた": False}),
            ("確報を出した", {"全事項が判明している": False}),
            ("追完した", {}),
        ],
        "最後は誤り": "当たる遷移がありません",
        "expect": {
            "状態": "追完待ち",
            "要否": "報告要",
            "reason": "rule7_1",
            "義務者": "自社",
            "確報の期限": "2027-03-30",
            "本人への通知": "要る",
            "記録": ["速報", "確報（把握分）"],
        },
    },
    {
        "id": "F17",
        "説明": "立場は委託先・「委託しているか」はしていない・財産的被害（入力の食い違い）",
        "facts": facts(financial_risk=FINANCIAL, own_role="委託先"),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"要否": "報告要", "本人への通知": "要る"},
            "記録": [],
        },
    },
    {
        "id": "F18",
        "説明": "立場は委託元・「委託しているか」はしていない・要配慮（入力の食い違い）",
        "facts": facts(sensitive_data=SENSITIVE, own_role="委託元"),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"要否": "報告要", "本人への通知": "要る"},
            "記録": [],
        },
    },
    {
        "id": "F19",
        "説明": "立場は無い・「委託している」・要配慮（入力の食い違い）",
        "facts": facts(sensitive_data=SENSITIVE, entrustment=ENTRUSTED),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"要否": "報告要", "本人への通知": "要る"},
            "記録": [],
        },
    },
    {
        "id": "F20",
        "説明": "F04 と同じで、委託元が報告義務を負っているかが「いいえ」",
        "facts": facts(financial_risk=FINANCIAL, own_role="委託先", entrustment=ENTRUSTED),
        "known_at": date(2027, 3, 1),
        "steps": [
            ("要否を判定した", {}),
            (
                "委託元に通知した",
                {"委託元は報告義務を負っている": False, "at": date(2027, 3, 3)},
            ),
        ],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {
                "要否": "報告要",
                "義務者": "委託元と委託先（連名で報告できる）",
                "本人への通知": "要る",
            },
            "記録": [],
        },
    },
    {
        "id": "F21",
        "説明": "委託先・委託している・財産的被害・判定の前から委託元に通知済みと入力",
        "facts": facts(
            financial_risk=FINANCIAL,
            own_role="委託先",
            entrustment=ENTRUSTED,
            notified_principal=NOTIFIED,
        ),
        "known_at": date(2027, 3, 1),
        "steps": [("要否を判定した", {})],
        "expect": {
            "状態": "人に確かめる",
            "要否": None,
            "reason": None,
            "義務者": None,
            "確報の期限": None,
            "本人への通知": None,
            "未確定（参考）": {"本人への通知": "決められない"},
            "記録": [],
        },
    },
]


# --------------------------------------------------------------------------
# 土台
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def flow() -> FlowDef:
    return FlowDef.load(ROOT / FLOW_PATH)


@pytest.fixture(scope="module")
def tables(flow, tmp_path_factory) -> DecisionTables:
    """手書きの IR 2枚を配線ジェネレータへ通す（registry/ には反映しない）。"""
    work = tmp_path_factory.mktemp("procedure_tables")
    return DecisionTables.build(flow, root=ROOT, work_dir=work)


def _run_scenario(flow, tables, scenario: dict) -> dict:
    case = start_case(
        flow,
        tables,
        case_id=scenario["id"],
        facts=scenario["facts"],
        known_at=scenario["known_at"],
        holidays=HOLIDAYS,
    )
    steps = list(scenario["steps"])
    expect_error = scenario.get("最後は誤り")
    if expect_error:
        *steps, last = steps
    for trigger, details in steps:
        case.advance(trigger, **details)
    if expect_error:
        trigger, details = last
        with pytest.raises(FlowRunError, match=expect_error):
            case.advance(trigger, **details)
    status = case.status()
    return {
        "状態": status["状態"],
        "要否": (status["要否"] or {}).get("decision"),
        "reason": (status["要否"] or {}).get("reason_code"),
        "義務者": (status["義務者"] or {}).get("decision"),
        "確報の期限": (status["確報の期限"] or {}).get("期限"),
        "本人への通知": status["本人への通知"]["結論"],
        "未確定（参考）": {
            name: _shown(value) for name, value in status["未確定（参考）"].items()
        },
        "記録": [r["種類"] for r in status["記録"]],
        "_status": status,
        "_case": case,
    }


def _shown(value: dict):
    """「未確定（参考）」に入った欄の値（決定表は decision、本人への通知は 結論）。"""
    return value.get("decision", value.get("結論"))


def _function_code(path: Path, name: str) -> str:
    """その関数の、説明の文を外したコードだけを返す。"""
    import ast

    tree = ast.parse(_code_without_docs(path))
    found = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == name
    )
    return ast.unparse(found)


def _code_without_docs(path: Path) -> str:
    """説明の文（docstring とコメント）を外した、実行されるコードだけを返す。"""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        body = getattr(node, "body", [])
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def scenario_by_id(scenario_id: str) -> dict:
    return next(s for s in FLOW_SCENARIOS if s["id"] == scenario_id)


# --------------------------------------------------------------------------
# パートB：手書きの IR 2枚を通す
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "path, gold_id, scenarios",
    [
        (REPORT_IR_PATH, "procedure_ppc_3_5_report", 9),
        (DUTY_IR_PATH, "procedure_ppc_3_5_duty", 5),
    ],
)
def test_the_hand_written_tables_pass_the_same_checks_as_the_gold_ir(
    path, gold_id, scenarios, tmp_path
):
    """型→封筒の検査→生成器→DMN エンジン→場面を、正解IR と同じ手順で通す。"""
    work_dmn = tmp_path / "dmn"
    import shutil

    shutil.copytree(ROOT / "registry/dmn", work_dmn)
    gold = json.loads((ROOT / path).read_text(encoding="utf-8"))
    registry = Registry.load(ROOT / "registry/registry.json")
    result, _ = run_one(gold, registry, work_dmn, verbose=False)
    assert result.problems == []
    assert result.ok
    assert result.gold_id == gold_id
    assert (result.scenarios_ok, result.scenarios_total) == (scenarios, scenarios)


def test_the_hand_written_tables_are_not_in_the_gold_ir_folder():
    """正解IR の評価（第21条など）とは混ぜない（第128回 パートB の1）。"""
    manifest = json.loads(
        (ROOT / "testdata/ir_gold/manifest.json").read_text(encoding="utf-8")
    )
    files = [entry["file"] for entry in manifest["order"]]
    assert not any("ppc_3_5" in name for name in files)
    assert not list((ROOT / "testdata/ir_gold").glob("ppc_3_5*"))


def test_the_tables_keep_the_approval_in_review_only():
    """承認は review に記録し、IR の中の approved_by は None のまま（D53）。"""
    for path in (REPORT_IR_PATH, DUTY_IR_PATH):
        gold = json.loads((ROOT / path).read_text(encoding="utf-8"))
        assert gold["review"]["status"] == "approved"
        assert gold["review"]["reviewed_by"] == "Kazuhiro"
        assert gold["review"]["reviewed_at"] == "2027-01-02"
        assert gold["ir"]["action"]["approved_by"] is None
        for fact in gold["ir"]["facts"]["new_facts"]:
            assert fact["approved_by"] is None
        assert gold["ir"]["human_review_status"] == "pending"


def test_the_report_table_puts_the_third_item_before_the_others():
    """第3号の行を第1・2・4号の行より前に置く（S107。場面 P8）。"""
    gold = json.loads((ROOT / REPORT_IR_PATH).read_text(encoding="utf-8"))
    rows = gold["ir"]["new_decision_tables"][0]["rule_rows"]
    order = {row["row_id"]: row["position"] for row in rows}
    third = next(r for r in rows if r["outputs"]["reason_code"] == "rule7_3")
    for code in ("rule7_1", "rule7_2", "rule7_4"):
        other = next(r for r in rows if r["outputs"]["reason_code"] == code)
        assert order[third["row_id"]] < order[other["row_id"]]


def test_the_exception_row_also_needs_the_company_to_be_the_contractor():
    """S041 の行は「委託元に通知した」かつ「自社が委託先」（場面 P9。K252 の次の行）。"""
    gold = json.loads((ROOT / REPORT_IR_PATH).read_text(encoding="utf-8"))
    rows = gold["ir"]["new_decision_tables"][0]["rule_rows"]
    row = next(r for r in rows if r["outputs"]["reason_code"] == "notified_principal_S041")
    assert row["conditions"]["notified_principal"] == NOTIFIED
    assert row["conditions"]["own_role"] == "委託先"


# --------------------------------------------------------------------------
# パートC：流れの定義そのもの
# --------------------------------------------------------------------------
def test_the_flow_definition_reads_and_checks_out(flow):
    assert flow.flow_id == "leak_report_flow_v0"
    assert flow.初めの状態 == "発覚"
    assert set(flow.states) == {
        "発覚",
        "要否判定済",
        "速報待ち",
        "委託元へ通知済",
        "確報待ち",
        "追完待ち",
        "完了",
        "人に確かめる",
    }
    assert {s.id for s in flow.states.values() if s.終わり} == {"完了", "人に確かめる"}


def test_every_state_is_handled_by_a_person(flow):
    """この回は AI が行う段を置かない（U12 は決めない。第128回 パートC の1）。"""
    assert {s.担当 for s in flow.states.values()} == {"人"}


def test_the_flow_conditions_only_ask_the_decision_tables_or_the_case(flow):
    """条文の判定に当たる条件は、決定表の出力で書く（第128回 パートC の1）。"""
    heads = {
        path.split(".", 1)[0]
        for t in flow.transitions
        for path in t.条件
    }
    assert heads <= {"要否", "義務者", "事実", "きっかけ", "事案"}
    # 条文の判定そのものは、必ず表に問う
    assert "要否" in heads


def test_the_flow_definition_refuses_a_state_with_no_way_out(flow, tmp_path):
    raw = json.loads((ROOT / FLOW_PATH).read_text(encoding="utf-8"))
    raw["遷移"] = [t for t in raw["遷移"] if t["from"] != "追完待ち"]
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(FlowDefError, match="追完待ち"):
        FlowDef.load(broken)


def test_the_flow_definition_refuses_a_state_nothing_reaches(flow, tmp_path):
    raw = json.loads((ROOT / FLOW_PATH).read_text(encoding="utf-8"))
    raw["遷移"] = [t for t in raw["遷移"] if t["to"] != "追完待ち"]
    raw["遷移"].append(
        {"id": "TX", "from": "追完待ち", "きっかけ": "追完した", "条件": {}, "to": "完了"}
    )
    broken = tmp_path / "unreachable.json"
    broken.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(FlowDefError, match="届かない"):
        FlowDef.load(broken)


def test_the_days_for_the_final_report_come_from_the_reason_code(flow):
    """確報の日数は reason_code から引く（IR の出力の列は足さない。パートB の3）。"""
    assert flow.days_for("rule7_3")["日数"] == 60
    for code in ("rule7_1", "rule7_2", "rule7_4"):
        assert flow.days_for(code)["日数"] == 30


# --------------------------------------------------------------------------
# パートC：期限の日付
# --------------------------------------------------------------------------
def test_the_day_it_was_known_counts_as_the_first_day():
    """起算点は知った日を1日目とする（S109）。"""
    closed = ClosedDays.of()
    got = report_deadline(date(2027, 3, 1), 30, closed)
    assert got.n日目 == date(2027, 3, 30)
    assert got.期限 == date(2027, 3, 30)
    assert got.繰り下げた日数 == 0


def test_weekends_and_holidays_are_counted_in_the_days():
    """土日・祝日も日数に含める（S113）。数え方では飛ばさない。"""
    closed = ClosedDays.of(holidays=HOLIDAYS)
    got = report_deadline(date(2027, 1, 13), 30, closed)
    # 30日目そのものは 2027-02-11（祝日）。数え方では飛ばさず、繰り下げだけする
    assert got.n日目 == date(2027, 2, 11)
    assert got.期限 == date(2027, 2, 12)
    assert got.繰り下げた日数 == 1


@pytest.mark.parametrize(
    "known_at, days, expected, shifted",
    [
        (date(2027, 3, 1), 30, date(2027, 3, 30), 0),
        (date(2027, 3, 1), 60, date(2027, 4, 30), 1),  # 60日目の4-29が祝日
        (date(2027, 5, 14), 30, date(2027, 6, 14), 2),  # 30日目が土、翌日が日
        (date(2027, 11, 30), 30, date(2028, 1, 4), 6),  # 12-29〜1-3 が閉庁日
    ],
)
def test_the_deadline_moves_past_the_closed_days(known_at, days, expected, shifted):
    closed = ClosedDays.of(holidays=HOLIDAYS, year_end=["12-29", "12-30", "12-31", "01-01", "01-02", "01-03"])
    got = report_deadline(known_at, days, closed)
    assert got.期限 == expected
    assert got.繰り下げた日数 == shifted


def test_the_holidays_come_from_the_caller(flow):
    """祝日の一覧は呼ぶ側から渡す（部品に持たない。年ごとに変わるため）。"""
    without = flow.closed_days()
    with_holidays = flow.closed_days(HOLIDAYS)
    assert without.why_closed(date(2027, 4, 29)) == ""
    assert with_holidays.why_closed(date(2027, 4, 29)) == "祝日"
    # 年末年始閉庁日は条文（S114）に日付が書いてあるので、流れの定義が持つ
    assert without.why_closed(date(2027, 12, 29)) == "年末年始閉庁日"
    # 部品の既定は「祝日は無し」。年ごとに変わる祝日の日付を部品に埋めない
    assert ClosedDays.of().holidays == frozenset()
    source = (ROOT / "src/procedure/deadline.py").read_text(encoding="utf-8")
    for day in ("02-11", "04-29", "建国記念", "昭和の日"):
        assert day not in source


def test_the_reading_of_the_next_day_is_written_down(flow):
    """S114 の「その翌日」の読みは私たちの解釈である、と定義に書いてある。"""
    note = flow.期限の読み["繰り下げの根拠"]
    assert "S114" in note
    assert "私たちの解釈" in note
    assert "見つかっていない" in note


# --------------------------------------------------------------------------
# パートC：場面 F01〜F12
# --------------------------------------------------------------------------
@pytest.mark.parametrize("scenario", FLOW_SCENARIOS, ids=[s["id"] for s in FLOW_SCENARIOS])
def test_the_approved_flow_scenarios_all_come_out_as_expected(flow, tables, scenario):
    got = _run_scenario(flow, tables, scenario)
    for key, expected in scenario["expect"].items():
        assert got[key] == expected, f"{scenario['id']} の {key}"


def test_there_are_twenty_one_approved_flow_scenarios():
    assert [s["id"] for s in FLOW_SCENARIOS] == [f"F{n:02d}" for n in range(1, 22)]


def test_the_prompt_report_is_never_given_a_date(flow, tables):
    """速報は日付を出さず、文で返す（S094・S118。条文の言っていない厳密さを与えない）。"""
    case = start_case(
        flow,
        tables,
        case_id="速報の言い方",
        facts=facts(sensitive_data=SENSITIVE),
        known_at=date(2027, 3, 1),
        holidays=HOLIDAYS,
    )
    case.advance("要否を判定した")
    assert case.state == "速報待ち"
    limit = case.期限()
    assert limit["日付"] is None
    assert limit["文"] == "速やかに（目安は概ね3〜5日以内）"


def test_an_unknown_value_stops_the_flow_where_it_is(flow, tables):
    """決定表が人に回したら、流れを進めずに止まる（F10）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F10"))
    case = got["_case"]
    assert case.state == "人に確かめる"
    assert got["_status"]["終わり"] is True
    assert got["_status"]["次に行うこと"] == "人が判断する"
    with pytest.raises(FlowRunError, match="終わり"):
        case.advance("速報を出した", 全事項を報告できた=False)


def test_the_records_of_one_case_stay_in_order(flow, tables):
    """同じ事案の報告の記録を並べて残す（F06：速報→確報（把握分）→追完）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F06"))
    records = got["_status"]["記録"]
    assert [r["種類"] for r in records] == ["速報", "確報（把握分）", "追完"]
    assert [r["日付"] for r in records] == [None, "2027-03-30", "2027-04-20"]
    assert records[1]["遷移"] == "T11"
    assert "S111" in records[2]["根拠"]


def test_the_withdrawn_case_keeps_the_report_it_already_made(flow, tables):
    """F12：結論は取り下げても、出した速報の記録は残る。"""
    got = _run_scenario(flow, tables, scenario_by_id("F12"))
    assert [r["種類"] for r in got["_status"]["記録"]] == ["速報"]
    assert sorted(got["_status"]["取り消した"]) == sorted(["要否", "義務者", "確報の期限"])
    assert got["_status"]["本人への通知"]["結論"] == "要らない"
    assert "S140" in got["_status"]["本人への通知"]["根拠"]


def test_the_contractor_that_notified_is_excused_from_telling_the_person(flow, tables):
    """F04：委託元に通知した委託先は、報告も本人への通知も免除（S116・S129）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F04"))
    assert got["本人への通知"] == "免除"
    assert got["_status"]["跡"] == ["T01", "T02", "T05", "T06"]


def test_a_trigger_the_state_does_not_know_is_refused(flow, tables):
    case = start_case(
        flow,
        tables,
        case_id="知らないきっかけ",
        facts=facts(sensitive_data=SENSITIVE),
        known_at=date(2027, 3, 1),
        holidays=HOLIDAYS,
    )
    with pytest.raises(FlowRunError, match="当たる遷移がありません"):
        case.advance("確報を出した", 全事項が判明している=True)


def test_the_automatic_states_do_not_wait_for_a_trigger(flow, tables):
    """判定の結果で次が決まる段は、きっかけを待たずに進む。"""
    auto = [s.id for s in flow.states.values() if s.自動]
    assert auto == ["要否判定済", "委託元へ通知済"]
    for state in auto:
        assert all(
            t.きっかけ == AUTO_TRIGGER for t in flow.transitions_from(state)
        )
    case = start_case(
        flow,
        tables,
        case_id="自動の段",
        facts=facts(sensitive_data=SENSITIVE),
        known_at=date(2027, 3, 1),
        holidays=HOLIDAYS,
    )
    case.advance("要否を判定した")
    assert case.state == "速報待ち"
    assert [s.遷移 for s in case.跡] == ["T01", "T02"]


# --------------------------------------------------------------------------
# 変えていないこと
# --------------------------------------------------------------------------
def test_the_flow_does_not_touch_the_registry(flow, tmp_path):
    """registry/ には反映しない（第128回 パートB の2。D43 と同じ持ち回り）。"""
    before = {
        path.name: path.read_bytes()
        for path in sorted((ROOT / "registry").rglob("*"))
        if path.is_file()
    }
    DecisionTables.build(flow, root=ROOT, work_dir=tmp_path / "work")
    after = {
        path.name: path.read_bytes()
        for path in sorted((ROOT / "registry").rglob("*"))
        if path.is_file()
    }
    assert before == after


def test_the_new_parts_do_not_call_an_llm():
    """この回は LLM を呼ばない（第128回「この回でしないこと」）。"""
    for path in sorted((ROOT / "src/procedure").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for word in ("ollama", "claude_cli", "subprocess", "requests", "urllib"):
            assert word not in text, f"{path.name} に {word} があります"


def test_the_new_files_hold_no_private_path_or_address():
    for name in (
        FLOW_PATH,
        REPORT_IR_PATH,
        DUTY_IR_PATH,
        "src/procedure/case_flow.py",
        "src/procedure/flow_def.py",
        "src/procedure/deadline.py",
        "src/procedure/tables.py",
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        for word in ("/home/", "/tmp/claude", "miyakz", "gmail"):
            assert word not in text, f"{name} に {word} があります"


def test_the_flow_says_what_it_does_not_cover(flow):
    """扱わないことを、流れの定義そのものに書いておく。"""
    text = "／".join(flow.raw["この流れで扱わないこと"])
    for word in ("代替措置", "取り下げ", "S070", "U12"):
        assert word in text


# --------------------------------------------------------------------------
# 第130回 パートA：直した流れと、部品に足した一般の検査
# --------------------------------------------------------------------------
def test_the_flow_has_the_transitions_the_handoff_asked_for(flow):
    """付録1 の最終の形（遷移24）。並びも付録1 のとおり。"""
    assert len(flow.transitions) == 24
    assert [t.id for t in flow.transitions_from("要否判定済")] == [
        "T16",
        "T16b",
        "T18",
        "T19",
        "T20",
        "T02",
        "T03",
        "T04",
    ]
    assert [t.id for t in flow.transitions_from("委託元へ通知済")] == [
        "T06",
        "T17",
        "T17b",
        "T07",
    ]
    assert [t.id for t in flow.transitions_from("追完待ち")] == ["T12", "T21", "T15"]
    notified = [
        t.id for t in flow.transitions_from("速報待ち") if t.きっかけ == "委託元に通知した"
    ]
    assert notified == ["T05", "T22"]


def test_the_rows_stand_in_for_conditions_the_table_cannot_say(flow):
    """条件は「等しい」しか書けないので、「〜でない」は行を並べて表す。"""
    clash = [t for t in flow.transitions if t.id in ("T18", "T19", "T20")]
    assert len(clash) == 3
    for t in clash:
        assert set(t.条件) == {"事実.own_role", "事実.entrustment"}
        assert t.to_state == "人に確かめる"


def test_a_detail_no_transition_reads_is_refused(flow, tables):
    """どの遷移の条件も読まない中身を黙って捨てない（パートA の2(a)）。"""
    case = start_case(
        flow,
        tables,
        case_id="読まれない中身",
        facts=facts(sensitive_data=SENSITIVE),
        known_at=date(2027, 3, 1),
        holidays=HOLIDAYS,
    )
    case.advance("要否を判定した")
    with pytest.raises(FlowRunError, match="読みません"):
        case.advance("速報を出した", 全事項を報告できた=False, まだ全部は分かっていない=True)
    # 止めるだけで、状態も記録も動かさない
    assert case.state == "速報待ち"
    assert case.記録 == []
    # 読む中身だけなら通る
    case.advance("速報を出した", 全事項を報告できた=False)
    assert case.state == "確報待ち"


def test_a_trigger_the_state_has_no_transition_for_keeps_the_old_message(flow, tables):
    """そのきっかけの遷移がそもそも無い状態では、(a) の検査は口を出さない。"""
    case = start_case(
        flow,
        tables,
        case_id="きっかけが無い",
        facts=facts(sensitive_data=SENSITIVE),
        known_at=date(2027, 3, 1),
        holidays=HOLIDAYS,
    )
    with pytest.raises(FlowRunError, match="当たる遷移がありません"):
        case.advance("確報を出した", 全事項が判明している=True)


def test_the_stop_carries_the_hint_about_the_unknown_value(flow, tables):
    """「人に確かめる」で止まったら、参考を添える（パートA の2(b)。判断 (A')）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F13"))
    hint = got["_status"]["参考"]
    assert [h["fact"] for h in hint] == ["entrustment"]
    assert hint[0]["表"] == "義務者"
    assert hint[0]["いまの値"] == CHECKING
    trials = {t["値"]: t["結論"] for t in hint[0]["差し替えて問い直した結論"]}
    assert trials == {
        "委託している": "委託元と委託先（連名で報告できる）",
        OTHER: "自社",
    }
    # 流れは進まない（参考は人が読むためだけのもの）
    assert got["状態"] == "人に確かめる"
    assert got["_case"].facts["entrustment"] == CHECKING


def test_a_case_that_did_not_stop_carries_no_hint(flow, tables):
    got = _run_scenario(flow, tables, scenario_by_id("F01"))
    assert got["_status"]["参考"] == []


def test_the_hint_is_turned_on_by_the_definition_not_by_the_code(flow):
    """参考を添える状態は、流れの定義のデータで決める。"""
    marked = {s["id"] for s in flow.raw["状態"] if s.get("参考を添える")}
    assert marked == {"人に確かめる"}
    assert "参考を添える" in (ROOT / "src/procedure/case_flow.py").read_text(
        encoding="utf-8"
    )
    # 状態の名前も場面の名前も、部品の**コード**には書かない（説明の文は別）
    code = _code_without_docs(ROOT / "src/procedure/case_flow.py")
    for word in ("人に確かめる", "要否判定済", "F13", "rule7_", "S041", "entrustment"):
        assert word not in code, f"case_flow.py のコードに {word} があります"


def test_every_notice_row_is_marked_as_not_yet_a_table(flow):
    """本人への通知の5行は「まだ表にしていない条文の判定」（K254。要判断2 (B')）。"""
    rows = flow.本人への通知
    assert len(rows) == 5
    assert {row["印"] for row in rows} == {"まだ表にしていない条文の判定"}
    assert all(row.get("根拠") for row in rows)


# --------------------------------------------------------------------------
# 第132回 パートC：止まったときの表示（付録2.1）と、記録に残すきっかけの中身
# --------------------------------------------------------------------------
def test_the_stopped_case_shows_no_conclusion(flow, tables):
    """止まったら、要否・義務者・本人への通知を結論として出さない（付録2.1）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F13"))
    status = got["_status"]
    assert status["要否"] is None
    assert status["義務者"] is None
    assert status["本人への通知"]["結論"] is None
    # 移した値は「未確定（参考）」の側にある（結論の欄とは別の欄）
    assert status["未確定（参考）"]["要否"]["decision"] == "報告要"
    assert status["未確定（参考）"]["義務者"]["decision"] == "escalate"
    assert status["未確定（参考）"]["本人への通知"]["結論"] == "要る"
    # 参考（値を差し替えて問い直した結論）とは別の欄のままである
    assert [h["fact"] for h in status["参考"]] == ["entrustment"]


def test_a_withdrawn_conclusion_is_in_neither_column(flow, tables):
    """取り消した結論は、結論の欄にも「未確定（参考）」にも出さない（F14）。"""
    status = _run_scenario(flow, tables, scenario_by_id("F14"))["_status"]
    assert sorted(status["取り消した"]) == sorted(["要否", "義務者"])
    assert status["要否"] is None and status["義務者"] is None
    assert list(status["未確定（参考）"]) == ["本人への通知"]


def test_the_notice_that_reads_no_table_stays_a_conclusion(flow, tables):
    """決定表の結論を読まずに決まった通知は、止まっても確定のまま残す（F12。S140）。"""
    status = _run_scenario(flow, tables, scenario_by_id("F12"))["_status"]
    assert status["本人への通知"]["結論"] == "要らない"
    assert status["未確定（参考）"] == {}
    # その行が読むのは「事案.」の記しだけ（決定表の結論を読まない）
    assert list(status["本人への通知"]["当たった条件"]) == ["事案.報告対象事態でないと判明"]


def test_the_cases_that_did_not_stop_keep_their_conclusions(flow, tables):
    """完了・追完待ちで終わる場面の表示は変えない（付録2.1）。"""
    ended = [
        s for s in FLOW_SCENARIOS if s["expect"]["状態"] in ("完了", "追完待ち")
    ]
    assert [s["id"] for s in ended] == [
        "F01", "F02", "F03", "F04", "F05", "F06", "F07", "F08", "F09", "F11",
        "F15", "F16",
    ]
    for scenario in ended:
        got = _run_scenario(flow, tables, scenario)
        assert got["未確定（参考）"] == {}, scenario["id"]
        assert got["本人への通知"] is not None, scenario["id"]


def test_the_pending_column_is_turned_on_by_the_definition_not_by_the_code(flow, tables):
    """どの状態でこの表示にするかは、流れの定義のデータで決める（パートC の3）。"""
    marked = {s["id"] for s in flow.raw["状態"] if s.get("結論を未確定にする")}
    assert marked == {"人に確かめる"}
    code = _code_without_docs(ROOT / "src/procedure/case_flow.py")
    assert "結論を未確定にする" in code
    for word in ("人に確かめる", "報告対象事態でないと判明"):
        assert word not in code, f"case_flow.py のコードに {word} があります"
    # 欄の名前（要否・義務者）も、今の姿を組むところには書かない（定義の決定表から取る）
    shown = _function_code(ROOT / "src/procedure/case_flow.py", "status")
    for name in flow.決定表:
        assert name not in shown, f"status() のコードに {name} があります"
    # 欄は定義の決定表の名前で出る
    status = _run_scenario(flow, tables, scenario_by_id("F13"))["_status"]
    assert set(flow.決定表) <= set(status)



def test_the_record_keeps_the_details_of_its_trigger(flow, tables):
    """報告の記録に、そのきっかけで渡された中身を残す（パートC の4）。"""
    got = _run_scenario(flow, tables, scenario_by_id("F04"))
    records = got["_status"]["記録"]
    assert [r["種類"] for r in records] == ["委託元への通知"]
    assert records[0]["きっかけの中身"] == {"委託元は報告義務を負っている": True}
    # 自動の段で残る記録は無い（中身は空のまま）
    sent = _run_scenario(flow, tables, scenario_by_id("F01"))["_status"]["記録"]
    assert [r["きっかけの中身"] for r in sent] == [
        {"全事項を報告できた": False},
        {"全事項が判明している": True},
    ]
