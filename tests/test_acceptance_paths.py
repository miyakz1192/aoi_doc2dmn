"""受け入れ経路(レベル2・中間判定への行追加・列の追加)のテスト。

第17回 HANDOFF タスク5。初期登録した**あおいの登録簿**
(`registry/registry.json` と `registry/dmn/aoi_transmission.dmn`)を入力にして、
次の3つを確かめる。

| テスト | 条文 | 確かめること |
| --- | --- | --- |
| 中間判定への行追加 | 第901条 | 既存モデルへの行の挿入(D15)、D16 の作り直し、C11 |
| レベル2 | 第902条 | 送信可否判定への行の挿入(`final.action=add_rows`)と C7(D15) |
| 列の追加 | 第903条 | 既存の全行が「-」で埋まること、required_facts に新しい列が入ること(D19) |
| 最終判定は変えない | 第904条 | `final.action=no_change`(D30)、ルートが1本にまとまること |

`referenced_facts` は D25 の基準(IR が書いた行と表で使う既存 fact)で書く。とくに
第902条は、条文が使う fact が contact_consent だけなので1件だけになる(v1.2 では
最終判定の全 fact 7件を列挙していた)。

各テストに、挿入後の DMN を評価するシナリオを2つ置く。1つは追加した行・列に当たる
ケース、もう1つは**既定の行(ワイルドカード)に落ちる**ケースである(設計書6.2・U2)。

## IR は「テスト用」であることが分かる名前にしてある

HANDOFF タスク5の指示どおり、正解 IR と混同しないよう次の規約にしている。

- `clause_ref` は「(テスト用) 架空規程 第9xx条」
- 新しく作る判定・決定表・行の ID は `test_` で始める
- `registered_by` は `pytest`

実在の条文ではないので、`testdata/ir_gold/` に置く正解 IR とは別物である。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.stage3_generate.bootstrap_aoi import DMN_MODEL  # noqa: E402
from src.stage3_generate.dmn_engine import DmnModel  # noqa: E402
from src.stage3_generate.ir_schema import (  # noqa: E402
    ActionRef,
    AtomicFactLayer,
    ClauseIR,
    CompoundFactApplication,
    DecisionTarget,
    ComparisonFact,
    FactUsage,
    FinalLayer,
    IntermediateChange,
    LevelDetermination,
    NewDecisionTableDraft,
    Provenance,
    RuleRowDraft,
    SourceRef,
    ValueAddition,
    build_review_gates,
)
from src.stage3_generate.registry import Registry  # noqa: E402
from src.stage3_generate.scenario_eval import (  # noqa: E402
    evaluate_scenario,
    required_facts_of,
)
from src.stage3_generate.wiring_generator import (  # noqa: E402
    SchemaWiringError,
    existing_facts_used_by_ir,
    generate_wiring_bundle,
)

from tests.conftest import make_axis  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = REPO_ROOT / "registry" / "registry.json"
DMN_DIR = REPO_ROOT / "registry" / "dmn"
APPROVER = "テスト承認者"

# あおいの DMN にある既存の判定(初期登録済み)
DECISION_IDENTITY = "decision_identity"
DT_IDENTITY = "dt_identity"
DECISION_TRANSMISSION = "decision_transmission"
DT_TRANSMISSION = "dt_transmission"
# 既存の最終判定の呼び出し口(層1の entry_points)
# D82: 初期登録の Action は「送信」(出典の語は「外部送信」)
EXISTING_ROUTE = {"actor": "あおい", "action": "送信"}


@pytest.fixture
def aoi_registry() -> Registry:
    """初期登録したあおいの登録簿。無ければテストを飛ばす。"""
    if not REGISTRY_PATH.exists() or not (DMN_DIR / f"{DMN_MODEL}.dmn").exists():
        pytest.skip(
            "あおいの初期登録が未実施です。"
            "`python3 -m src.stage3_generate.bootstrap_aoi` を実行してください。"
        )
    registry = Registry.load(REGISTRY_PATH)
    if registry.find_decision_table(decision_id=DECISION_TRANSMISSION) is None:
        pytest.skip("登録簿に送信可否判定がありません(初期登録をやり直してください)。")
    return registry


def _assemble_test_ir(
    *,
    clause_ref: str,
    action_normalized: str,
    action_is_new: bool,
    target: DecisionTarget,
    facts: FactUsage,
    level: LevelDetermination,
    new_tables: list[NewDecisionTableDraft],
    row_additions: list[RuleRowDraft],
) -> ClauseIR:
    axis1, axis2 = make_axis("ハード制約"), make_axis("宣言的")
    action = ActionRef(
        surface="(テスト用)",
        normalized=action_normalized,
        is_new=action_is_new,
        approved_by=APPROVER if action_is_new else None,
    )
    return ClauseIR(
        clause_ref=clause_ref,
        clause_text="(テスト用) 受け入れ経路の確認のための架空の条文。",
        axis1_result=axis1,
        axis2_result=axis2,
        actor="あおい",
        action=action,
        scope="テスト",
        target=target,
        facts=facts,
        level_determination=level,
        rule_row_additions=row_additions,
        new_decision_tables=new_tables,
        # D31: option_taken は導出するので、手で書くのは拒否の印だけ
        compound_fact_application=CompoundFactApplication(
            rejected_in_primitive=False, rationale="(テスト用)"
        ),
        provenance=Provenance(
            origin="regulation_clause",
            clause_ref=clause_ref,
            registered_by="pytest",
            registered_at="2026-10-23T00:00:00+00:00",
        ),
        review_gates=build_review_gates(axis1, axis2, action, facts, level),
    )


def _rules_of(dmn_xml: str, decision_table_id: str) -> list[list[str]]:
    """生成した DMN XML から、指定した決定表の全行のセル(入力)を取り出す。"""
    from xml.etree import ElementTree as ET

    ns = {"d": "https://www.omg.org/spec/DMN/20240513/MODEL/"}
    root = ET.fromstring(dmn_xml)
    for table in root.iter("{https://www.omg.org/spec/DMN/20240513/MODEL/}decisionTable"):
        if table.get("id") != decision_table_id:
            continue
        return [
            [
                (e.find("d:text", ns).text or "").strip()
                for e in rule.findall("d:inputEntry", ns)
            ]
            for rule in table.findall("d:rule", ns)
        ]
    raise AssertionError(f"決定表 {decision_table_id} が DMN XML にありません")


def _evaluate(bundle, tmp_path, decision_id: str, facts: dict) -> dict:
    """バインディング設定の入口(D46)を通して評価する。

    値が possible_values(「その他」を含む)に無ければ、DMN を呼ばずに
    `decision = escalate` を返す。
    """
    paths = bundle.write_all(tmp_path, DMN_MODEL)
    return evaluate_scenario(
        DmnModel(str(paths["dmn"])), decision_id, facts, bindings=bundle.bindings
    )


# --------------------------------------------------------------------------
# 1. 中間判定(本人確認判定)への行追加
# --------------------------------------------------------------------------

VERBAL_DECISION_ID = "test_decision_verbal"
VERBAL_TABLE_ID = "test_dt_verbal"


@pytest.fixture
def intermediate_row_ir() -> ClauseIR:
    """本人確認判定に行を1本足し、その出力を参照する最終判定を新しく作る IR。

    reference 実装の第14条(口頭伝達)と同じ形。D17 により、新しい最終判定は
    参照先(本人確認判定)と同じ DMN モデル `aoi_transmission` に入れる。
    """
    new_table = NewDecisionTableDraft(
        decision_table_id=VERBAL_TABLE_ID,
        decision_id=VERBAL_DECISION_ID,
        decision_name="テスト口頭伝達可否判定",
        input_columns=["本人確認判定.identity_level"],
        rule_rows=[
            RuleRowDraft(
                row_id="test_verbal_r1",
                decision_table_id=VERBAL_TABLE_ID,
                position=1,
                conditions={"本人確認判定.identity_level": '"高","中"'},
                outputs={"decision": "許可", "reason_code": "test_identity_ok"},
            ),
            RuleRowDraft(
                row_id="test_verbal_r2",
                decision_table_id=VERBAL_TABLE_ID,
                position=2,
                conditions={"本人確認判定.identity_level": "-"},
                outputs={"decision": "禁止", "reason_code": "test_identity_short"},
            ),
        ],
    )
    # 氏名・生年月日が一致し電話が不一致のとき、確認レベルを「中」にする行。
    # 既存の行(氏名一致・生年月日不一致)より前に入れないと当たらないので position=4。
    added_row = RuleRowDraft(
        row_id="test_identity_r_phone_mismatch",
        decision_table_id=DT_IDENTITY,
        position=4,
        conditions={
            "name_match": "一致",
            "birth_match": "一致",
            "phone_match": "不一致",
        },
        outputs={"identity_result": "済", "identity_level": "中"},
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第901条",
        action_normalized="テスト口頭伝達",
        action_is_new=True,
        target=DecisionTarget(
            dmn_model=DMN_MODEL, entry_decision_id=VERBAL_DECISION_ID
        ),
        facts=FactUsage(
            referenced_facts=["name_match", "birth_match", "phone_match"],
            # D59: phone_match は exact_match なので possible_values は
            # 一致／不一致／未提供 がプリミティブの定義から入る。第24回までは
            # 「不一致」を value_additions で足していた(初期登録が「一致／未提供」
            # しか持っていなかったため)が、その必要はなくなった
            value_additions={},
        ),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[
                IntermediateChange(
                    table_id=DT_IDENTITY,
                    relation="exact_match",
                    action="add_row",
                    # D36: 本人確認判定は「済」も「中」も既に出している
                    # (id_r2・id_r3)ので、足す出力値は無い
                    new_output_values={},
                )
            ],
            final=FinalLayer(
                compared_table_id=None, relation=None, action="new_table"
            ),
        ),
        new_tables=[new_table],
        row_additions=[added_row],
    )


def test_intermediate_row_option_taken_is_derived_per_table(intermediate_row_ir):
    """D31: 1つの IR が既存の表への行追加と新しい表を両方作ることを導出で表す。"""
    assert intermediate_row_ir.option_taken == {
        VERBAL_TABLE_ID: "new_table_row",
        DT_IDENTITY: "existing_table_row_addition",
    }


def test_intermediate_row_referenced_facts_match_d25(intermediate_row_ir):
    """D25: IR が書いた行で使う既存 fact(3件)が referenced_facts と一致する。"""
    assert existing_facts_used_by_ir(intermediate_row_ir) == {
        "name_match",
        "birth_match",
        "phone_match",
    }
    assert set(intermediate_row_ir.facts.referenced_facts) == {
        "name_match",
        "birth_match",
        "phone_match",
    }


def test_intermediate_row_is_inserted_at_the_declared_position(
    intermediate_row_ir, aoi_registry
):
    """D15: 既存モデルの本人確認判定に、position の位置で行が挿入される。"""
    bundle = generate_wiring_bundle(
        intermediate_row_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    rules = _rules_of(bundle.dmn_xml, DT_IDENTITY)
    assert len(rules) == 7, "6行 + 追加1行"
    # 4行目(0起点で3)が追加した行
    assert rules[3] == ['"一致"', '"一致"', '"不一致"']
    # 元の4行目は5行目に押し出される(FIRST の順序が保たれる)
    assert rules[4] == ['"一致"', '"不一致"', "-"]
    # 新しい最終判定も同じモデルに入る(D17)
    assert f'id="{VERBAL_DECISION_ID}"' in bundle.dmn_xml
    assert 'id="decision_transmission"' in bundle.dmn_xml


def test_d16_rebuilds_every_affected_final_decision(intermediate_row_ir, aoi_registry):
    """D16: 中間判定を使う最終判定が、すべてルーティング表に出る。

    本人確認判定に行を足したので、それを使う送信可否判定のルートも作り直す。
    既存の最終判定の actor・action は層1の entry_points から引く。
    """
    bundle = generate_wiring_bundle(
        intermediate_row_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    routes = bundle.routing_table["routes"]
    assert len(routes) == 2, "IR の起点 + 影響を受ける既存の最終判定"

    # 1本目は IR 自身のルート
    assert routes[0]["actor"] == "あおい"
    assert routes[0]["action"] == "テスト口頭伝達"
    assert routes[0]["decision_id"] == VERBAL_DECISION_ID
    assert routes[0]["required_facts"] == ["name_match", "birth_match", "phone_match"]

    # 2本目は層1の entry_points から作り直した既存のルート
    assert routes[1]["actor"] == EXISTING_ROUTE["actor"]
    assert routes[1]["action"] == EXISTING_ROUTE["action"]
    assert routes[1]["decision_id"] == DECISION_TRANSMISSION
    # 送信可否判定は情報分類判定も使うので、そちらの fact も集める必要がある
    assert set(routes[1]["required_facts"]) == {
        "name_match",
        "birth_match",
        "phone_match",
        "has_medical",
        "has_pii",
        "identifiable",
        "contact_consent",
    }

    # バインディング設定は全ルートの和集合(設計書4.3)
    assert {f["variable"] for f in bundle.bindings["facts"]} == set(
        routes[0]["required_facts"]
    ) | set(routes[1]["required_facts"])


def test_value_addition_lands_in_registry_and_bindings(level2_ir, aoi_registry):
    """D14: 追加した値が層3と履歴に承認者付きで残り、バインディングにも出る。

    対象は passthrough の contact_consent にする。比較型の fact の値はプリミティブの
    定義から入る(D59)ので、値を足す余地があるのは passthrough の fact だけである。
    """
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    layer3 = {f["variable"]: f for f in bundle.registry["fact_registry"]}
    assert "保留" in layer3["contact_consent"]["possible_values"]
    history = layer3["contact_consent"]["history"][-1]
    assert history["change"] == "value_addition"
    assert history["added_values"] == [{"value": "保留", "approved_by": APPROVER}]

    bound = {f["variable"]: f for f in bundle.bindings["facts"]}
    assert "保留" in bound["contact_consent"]["possible_values"]
    # 予約語「その他」は必ず末尾(D45)
    assert bound["contact_consent"]["possible_values"][-1] == "その他"
    # 承認済みなので new_fact_unapproved は立たない(D14)
    assert bundle.registry["review"]["gates"] == []


def test_comparison_fact_values_come_from_the_primitive(
    intermediate_row_ir, aoi_registry
):
    """D59: 比較型の fact の possible_values はプリミティブの定義から入る。

    第901条は本人確認判定に phone_match=「不一致」の行を足す。第24回までは、
    初期登録が「一致／未提供」しか持っていなかったので value_additions が必要
    だった。D59 で定義から導くようになり、足さなくても C5 を通る。
    """
    bundle = generate_wiring_bundle(
        intermediate_row_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    layer3 = {f["variable"]: f for f in bundle.registry["fact_registry"]}
    assert layer3["phone_match"]["possible_values"] == ["一致", "不一致", "未提供"]
    # 値を足していないので履歴は増えない
    assert layer3["phone_match"]["history"] == []
    bound = {f["variable"]: f for f in bundle.bindings["facts"]}
    assert bound["phone_match"]["possible_values"] == ["一致", "不一致", "未提供"]


@pytest.mark.parametrize(
    "name,facts,expected_decision,expected_reason",
    [
        (
            "追加した行に当たる(電話だけ不一致 → 確認レベル中 → 許可)",
            {"name_match": "一致", "birth_match": "一致", "phone_match": "不一致"},
            "許可",
            "test_identity_ok",
        ),
        (
            "既定の行(ワイルドカード)に落ちる(氏名不一致 → 不一致検出 → 禁止)",
            {"name_match": "不一致", "birth_match": "一致", "phone_match": "一致"},
            "禁止",
            "test_identity_short",
        ),
    ],
)
def test_intermediate_row_dmn_scenarios(
    intermediate_row_ir,
    aoi_registry,
    tmp_path,
    name,
    facts,
    expected_decision,
    expected_reason,
):
    """挿入後の DMN を評価する。2件目は既定の行に落ちるケース(U2)。"""
    bundle = generate_wiring_bundle(
        intermediate_row_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    result = _evaluate(bundle, tmp_path, VERBAL_DECISION_ID, facts)
    assert result["decision"] == expected_decision, name
    assert result["reason_code"] == expected_reason, name


# --------------------------------------------------------------------------
# 2. レベル2(送信可否判定への行追加)
# --------------------------------------------------------------------------


@pytest.fixture
def level2_ir() -> ClauseIR:
    """既存の最終判定(送信可否判定)に行を足す IR(`final.action=add_rows`)。

    連絡同意が「保留」のときは送信を禁止する行を、同意なしの行(tr_r1)の直後に
    入れる。位置が後ろだと、感度「低」の行(tr_r7 = 許可)に先に当たってしまう。
    """
    added_row = RuleRowDraft(
        row_id="test_transmission_r_consent_pending",
        decision_table_id=DT_TRANSMISSION,
        position=2,
        conditions={
            "情報分類判定.sensitivity": "-",
            "本人確認判定.identity_level": "-",
            "contact_consent": "保留",
        },
        outputs={"decision": "禁止", "reason_code": "test_consent_pending"},
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第902条",
        # 既存のルート(あおい×送信)に行を足すので、新しい Action ではない
        action_normalized=EXISTING_ROUTE["action"],
        action_is_new=False,
        target=DecisionTarget(
            dmn_model=DMN_MODEL, entry_decision_id=DECISION_TRANSMISSION
        ),
        # D25: この条文が使う既存 fact は contact_consent だけ(足した行の条件の
        # うち「-」でない列は contact_consent の1列)。v1.2 は最終判定の全 fact
        # 7件の列挙を強いていた
        facts=FactUsage(
            referenced_facts=["contact_consent"],
            value_additions={
                "contact_consent": [ValueAddition(value="保留", approved_by=APPROVER)]
            },
        ),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[],
            final=FinalLayer(
                compared_table_id=DT_TRANSMISSION,
                relation="exact_match",
                action="add_rows",
            ),
        ),
        new_tables=[],
        row_additions=[added_row],
    )


def test_level2_referenced_facts_are_only_the_clause_fact(level2_ir, aoi_registry):
    """D25 の主な確認点: レベル2でも、条文が使う fact だけを列挙すれば通る。

    最終判定(送信可否判定)の required_facts は7件だが、この条文が言及したのは
    連絡同意だけである。7件の列挙なしでクロス検証が通ることを確かめる。
    """
    assert existing_facts_used_by_ir(level2_ir) == {"contact_consent"}
    assert level2_ir.facts.referenced_facts == ["contact_consent"]
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    # ルーティング表とバインディング設定には、集めるべき7件すべてが出る
    assert len(bundle.routing_table["routes"][0]["required_facts"]) == 7
    assert len(bundle.bindings["facts"]) == 7


def test_level2_option_taken_is_existing_table_row_addition(level2_ir):
    """D31: 既存の表に行を足すだけなので existing_table_row_addition。"""
    assert level2_ir.option_taken == {DT_TRANSMISSION: "existing_table_row_addition"}


def test_level2_row_is_inserted_and_c7_passes(level2_ir, aoi_registry):
    """D15・C7: add_rows でも既存モデルに挿入され、起点の判定が DMN にある。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    rules = _rules_of(bundle.dmn_xml, DT_TRANSMISSION)
    assert len(rules) == 8, "7行 + 追加1行"
    assert rules[1] == ["-", "-", '"保留"']
    # C7(生成後の検証)が通っている = 起点の判定が DMN XML と層1にある
    assert f'id="{DECISION_TRANSMISSION}"' in bundle.dmn_xml
    assert level2_ir.level_determination.outcome == "level2_row_addition"


def test_level2_route_is_not_duplicated(level2_ir, aoi_registry):
    """既存のルートと同じ actor・action なら、ルーティング表の行は1本にまとまる。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    routes = bundle.routing_table["routes"]
    assert len(routes) == 1
    assert routes[0]["actor"] == EXISTING_ROUTE["actor"]
    assert routes[0]["action"] == EXISTING_ROUTE["action"]
    assert routes[0]["decision_id"] == DECISION_TRANSMISSION


@pytest.mark.parametrize(
    "name,facts,expected_decision,expected_reason",
    [
        (
            "追加した行に当たる(同意保留 → 公開情報でも禁止)",
            {
                "name_match": "一致",
                "birth_match": "一致",
                "phone_match": "一致",
                "has_medical": "含まない",
                "has_pii": "含まない",
                "identifiable": "不可能_公開",
                "contact_consent": "保留",
            },
            "禁止",
            "test_consent_pending",
        ),
        (
            "既定の行(ワイルドカード)に落ちる(公開情報・同意 → tr_r7 で許可)",
            {
                "name_match": "一致",
                "birth_match": "一致",
                "phone_match": "一致",
                "has_medical": "含まない",
                "has_pii": "含まない",
                "identifiable": "不可能_公開",
                "contact_consent": "同意",
            },
            "許可",
            "公開情報",
        ),
    ],
)
def test_level2_dmn_scenarios(
    level2_ir,
    aoi_registry,
    tmp_path,
    name,
    facts,
    expected_decision,
    expected_reason,
):
    """挿入後の DMN を評価する。2件目は既定の行に落ちるケース(U2)。

    1件目が「禁止」になるのは、追加した行が tr_r7(感度低 → 許可)より前にあるため。
    position を守って挿入していることの確認でもある。
    """
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == expected_decision, name
    assert result["reason_code"] == expected_reason, name


# --------------------------------------------------------------------------
# 3. 列の追加(add_column)
# --------------------------------------------------------------------------

ADDR_DECISION_ID = "test_decision_address"
ADDR_TABLE_ID = "test_dt_address"


@pytest.fixture
def add_column_ir() -> ClauseIR:
    """本人確認判定に住所照合の列を足す IR(`intermediate.action=add_column`)。"""
    # D62: 比較の fact は `ComparisonFact`。possible_values は持たない(値は
    # プリミティブの定義から導く。D59)。層3とバインディング設定には
    # 一致／不一致／未提供 が入る
    new_fact = ComparisonFact(
        variable="address_match",
        primitive="fuzzy_match_name",
        sources={
            "claimed": SourceRef(from_="action_request", path="claimed_address"),
            "registered": SourceRef(from_="master", path="patient.address"),
        },
        approved_by=APPROVER,
    )
    new_table = NewDecisionTableDraft(
        decision_table_id=ADDR_TABLE_ID,
        decision_id=ADDR_DECISION_ID,
        decision_name="テスト住所確認可否判定",
        input_columns=["本人確認判定.identity_level"],
        rule_rows=[
            RuleRowDraft(
                row_id="test_address_r1",
                decision_table_id=ADDR_TABLE_ID,
                position=1,
                conditions={"本人確認判定.identity_level": '"高"'},
                outputs={"decision": "許可", "reason_code": "test_addr_ok"},
            ),
            RuleRowDraft(
                row_id="test_address_r2",
                decision_table_id=ADDR_TABLE_ID,
                position=2,
                conditions={"本人確認判定.identity_level": "-"},
                outputs={"decision": "禁止", "reason_code": "test_addr_short"},
            ),
        ],
    )
    # 氏名が一致し、生年月日・電話が未提供でも、住所が一致すれば確認レベル「中」
    added_row = RuleRowDraft(
        row_id="test_identity_r_address",
        decision_table_id=DT_IDENTITY,
        position=4,
        conditions={
            "name_match": "一致",
            "birth_match": "未提供",
            "phone_match": "未提供",
            "address_match": "一致",
        },
        outputs={"identity_result": "済", "identity_level": "中"},
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第903条",
        action_normalized="テスト住所確認",
        action_is_new=True,
        target=DecisionTarget(dmn_model=DMN_MODEL, entry_decision_id=ADDR_DECISION_ID),
        facts=FactUsage(
            new_facts=[new_fact],
            referenced_facts=["name_match", "birth_match", "phone_match"],
        ),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[
                IntermediateChange(
                    table_id=DT_IDENTITY,
                    relation="intersecting_non_subset",
                    action="add_column",
                    # D29: 足す行の確認レベル「中」は本人確認判定に既にある値
                    # (r2・r3)なので、足す出力値は無い
                    new_output_values={},
                    new_input_columns=["address_match"],
                )
            ],
            final=FinalLayer(
                compared_table_id=None, relation=None, action="new_table"
            ),
        ),
        new_tables=[new_table],
        row_additions=[added_row],
    )


def test_add_column_referenced_facts_exclude_the_new_fact(add_column_ir):
    """D25: 足した列(address_match)は new_facts なので referenced_facts に入らない。"""
    assert existing_facts_used_by_ir(add_column_ir) == {
        "name_match",
        "birth_match",
        "phone_match",
    }
    assert set(add_column_ir.facts.referenced_facts) == {
        "name_match",
        "birth_match",
        "phone_match",
    }
    assert add_column_ir.option_taken == {
        ADDR_TABLE_ID: "new_table_row",
        DT_IDENTITY: "existing_table_row_addition",
    }


def test_add_column_fills_existing_rows_with_wildcard(add_column_ir, aoi_registry):
    """D19: 足した列は、既存の全行が「-」で埋まる。"""
    bundle = generate_wiring_bundle(add_column_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    rules = _rules_of(bundle.dmn_xml, DT_IDENTITY)
    assert len(rules) == 7
    assert all(len(cells) == 4 for cells in rules), "全行が4列になる"
    # 追加した行(4行目)だけが新しい列に値を持つ
    assert rules[3] == ['"一致"', '"未提供"', '"未提供"', '"一致"']
    added_column_cells = [cells[3] for i, cells in enumerate(rules) if i != 3]
    assert added_column_cells == ["-"] * 6
    # inputData も増える
    assert 'name="address_match"' in bundle.dmn_xml


def test_add_column_updates_registry_layer1_and_layer2(add_column_ir, aoi_registry):
    """D19: 層1の input_columns に足され、層2の既存の行も「-」で埋まる。"""
    bundle = generate_wiring_bundle(add_column_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    layer1 = {
        e["decision_table_id"]: e for e in bundle.registry["decision_tables"]
    }
    assert layer1[DT_IDENTITY]["input_columns"] == [
        "name_match",
        "birth_match",
        "phone_match",
        "address_match",
    ]
    assert layer1[DT_IDENTITY]["history"][-1]["change"] == "column_addition"

    existing_rows = [
        r
        for r in bundle.registry["rule_rows"]
        if r["decision_table_id"] == DT_IDENTITY and r["row_id"].startswith("id_r")
    ]
    assert existing_rows, "初期登録の行がある"
    assert all(r["conditions"]["address_match"] == "-" for r in existing_rows)

    # 新しく作った最終判定の層1には output_columns と entry_points が入る(D12・D16)
    assert layer1[ADDR_TABLE_ID]["output_columns"] == ["decision", "reason_code"]
    assert layer1[ADDR_TABLE_ID]["entry_points"] == [
        {"actor": "あおい", "action": "テスト住所確認"}
    ]


def test_add_column_appears_in_required_facts(add_column_ir, aoi_registry):
    """D19: 足した列が required_facts に入る(実行時に集める対象になる)。"""
    bundle = generate_wiring_bundle(add_column_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    route = bundle.routing_table["routes"][0]
    assert route["decision_id"] == ADDR_DECISION_ID
    assert route["required_facts"] == [
        "name_match",
        "birth_match",
        "phone_match",
        "address_match",
    ]
    assert "address_match" in {f["variable"] for f in bundle.bindings["facts"]}


@pytest.mark.parametrize(
    "name,facts,expected_decision,expected_reason",
    [
        (
            "既定の行(ワイルドカード)に落ちる(3要素一致 → 既存の1行目 → 確認レベル高)",
            {
                "name_match": "一致",
                "birth_match": "一致",
                "phone_match": "一致",
                "address_match": "不一致",
            },
            "許可",
            "test_addr_ok",
        ),
        (
            "追加した行に当たる(住所だけ一致 → 確認レベル中 → 禁止)",
            {
                "name_match": "一致",
                "birth_match": "未提供",
                "phone_match": "未提供",
                "address_match": "一致",
            },
            "禁止",
            "test_addr_short",
        ),
    ],
)
def test_add_column_dmn_scenarios(
    add_column_ir,
    aoi_registry,
    tmp_path,
    name,
    facts,
    expected_decision,
    expected_reason,
):
    """挿入後の DMN を評価する。1件目は既存の行の「-」に当たるケース(U2)。"""
    bundle = generate_wiring_bundle(add_column_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    result = _evaluate(bundle, tmp_path, ADDR_DECISION_ID, facts)
    assert result["decision"] == expected_decision, name
    assert result["reason_code"] == expected_reason, name


# --------------------------------------------------------------------------
# 4. 最終判定は変えない(no_change)
# --------------------------------------------------------------------------


@pytest.fixture
def no_change_ir() -> ClauseIR:
    """中間判定にだけ行を足し、最終判定は変えない IR(`final.action=no_change`。D30)。

    条文の例: 「氏名と生年月日が一致すれば、電話番号が一致しなくても確認レベルを
    中とする」。本人確認判定に行を1本足すだけで、新しい最終判定は作らない。

    `target.entry_decision_id` には影響を受ける既存の最終判定(送信可否判定)を入れ、
    actor・action はその `entry_points`(あおい × 送信)と揃える(C9条件7・8)。
    電話番号の列は「-」なので、D25 の基準では phone_match は「IR が使う既存 fact」
    に入らない。
    """
    added_row = RuleRowDraft(
        row_id="test_identity_r_birth_only",
        decision_table_id=DT_IDENTITY,
        position=3,
        conditions={"name_match": "一致", "birth_match": "一致", "phone_match": "-"},
        outputs={"identity_result": "済", "identity_level": "中"},
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第904条",
        action_normalized=EXISTING_ROUTE["action"],
        action_is_new=False,
        target=DecisionTarget(
            dmn_model=DMN_MODEL, entry_decision_id=DECISION_TRANSMISSION
        ),
        facts=FactUsage(
            referenced_facts=["name_match", "birth_match"],
            # D59: 条文が言う「電話番号が一致しない」場合の値(不一致)は、
            # exact_match のプリミティブの定義から入る。第24回までは
            # value_additions で足していた
            value_additions={},
        ),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[
                IntermediateChange(
                    table_id=DT_IDENTITY,
                    relation="proper_subset",
                    action="add_row",
                    # 確認レベル「中」は既にある値なので、足す出力値は無い
                    new_output_values={},
                )
            ],
            final=FinalLayer(compared_table_id=None, relation=None, action="no_change"),
        ),
        new_tables=[],
        row_additions=[added_row],
    )


def test_no_change_outcome_and_option_taken(no_change_ir):
    """D30・D31: outcome は level2_intermediate_only、導出は行追加だけ。"""
    assert no_change_ir.level_determination.outcome == "level2_intermediate_only"
    assert no_change_ir.option_taken == {DT_IDENTITY: "existing_table_row_addition"}
    # D25: 「-」の列(phone_match)は IR が使う既存 fact に入らない
    assert existing_facts_used_by_ir(no_change_ir) == {"name_match", "birth_match"}


def test_no_change_routing_table_has_one_row(no_change_ir, aoi_registry):
    """D30: IR 自身のルートと、D16 で洗い出した既存のルートが1行にまとまる。

    どちらも「あおい × 送信 → 送信可否判定」なので、同じ actor・action・
    decision_id の行は1つにする(設計書4.1)。
    """
    bundle = generate_wiring_bundle(no_change_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    routes = bundle.routing_table["routes"]
    assert len(routes) == 1
    assert routes[0]["actor"] == EXISTING_ROUTE["actor"]
    assert routes[0]["action"] == EXISTING_ROUTE["action"]
    assert routes[0]["decision_id"] == DECISION_TRANSMISSION
    # 送信可否判定を評価するのに集める事実は7件すべて
    assert set(routes[0]["required_facts"]) == {
        "name_match",
        "birth_match",
        "phone_match",
        "has_medical",
        "has_pii",
        "identifiable",
        "contact_consent",
    }
    # 新しい決定表は作らないので、層1は増えない
    assert len(bundle.registry["decision_tables"]) == len(aoi_registry.decision_tables)


def test_no_change_inserts_the_row_into_the_intermediate_table(
    no_change_ir, aoi_registry
):
    """中間判定には行が入る(最終判定は変えない)。"""
    bundle = generate_wiring_bundle(no_change_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    identity = _rules_of(bundle.dmn_xml, DT_IDENTITY)
    assert len(identity) == 7, "6行 + 追加1行"
    assert identity[2] == ['"一致"', '"一致"', "-"]
    assert len(_rules_of(bundle.dmn_xml, DT_TRANSMISSION)) == 7, "送信可否判定は7行のまま"


@pytest.mark.parametrize(
    "name,facts,expected_decision,expected_reason",
    [
        (
            "追加した行に当たる(氏名・生年月日一致・電話不一致 → 確認レベル中 → 許可)",
            {
                "name_match": "一致",
                "birth_match": "一致",
                "phone_match": "不一致",
                "has_medical": "含まない",
                "has_pii": "含む",
                "identifiable": "可能",
                "contact_consent": "同意",
            },
            "許可",
            "本人確認充足",
        ),
        (
            "既定の行(ワイルドカード)に落ちる(氏名不一致 → id_r5 → 不一致検出 → 禁止)",
            {
                "name_match": "不一致",
                "birth_match": "一致",
                "phone_match": "一致",
                "has_medical": "含まない",
                "has_pii": "含む",
                "identifiable": "可能",
                "contact_consent": "同意",
            },
            "禁止",
            "本人未確認",
        ),
    ],
)
def test_no_change_dmn_scenarios(
    no_change_ir,
    aoi_registry,
    tmp_path,
    name,
    facts,
    expected_decision,
    expected_reason,
):
    """挿入後の DMN を、送信可否判定まで通して評価する。

    1件目は、行を足さなければ id_r6(情報不足)に落ちて「禁止・本人未確認」に
    なるケースである(足した行が効いていることの確認)。2件目は本人確認判定の
    既定の行(ワイルドカード)に落ちるケース(U2)。
    """
    bundle = generate_wiring_bundle(no_change_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == expected_decision, name
    assert result["reason_code"] == expected_reason, name


# --------------------------------------------------------------------------
# 5. バインディング設定の sources_undefined(D33)
# --------------------------------------------------------------------------


def test_bindings_mark_facts_whose_sources_are_undefined(level2_ir, aoi_registry):
    """D33: 初期登録で取得元が分からなかった fact に sources_undefined を付ける。

    空の sources をそのまま出すと、取得元があるのか無いのかが読み取れない。
    埋めると創作になるので、空のまま印を付けて出す(埋めるのは U4 のとき)。
    """
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    assert len(bundle.bindings["facts"]) == 7
    for fact in bundle.bindings["facts"]:
        assert fact["sources"] == {}, fact["variable"]
        assert fact["sources_undefined"] is True, fact["variable"]


def test_bindings_do_not_mark_facts_that_have_sources(add_column_ir, aoi_registry):
    """D33: 取得元が分かっている fact には印を付けない。"""
    bundle = generate_wiring_bundle(add_column_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    bound = {f["variable"]: f for f in bundle.bindings["facts"]}
    # この条文で定義した fact は sources を持つ
    assert set(bound["address_match"]["sources"]) == {"claimed", "registered"}
    assert "sources_undefined" not in bound["address_match"]
    # 初期登録分には印が付く
    assert bound["name_match"]["sources_undefined"] is True


def test_existing_model_keeps_its_namespace(intermediate_row_ir, aoi_registry):
    """D39: 既存の DMN モデルの namespace は変えない。

    あおいのモデルの namespace は `…/dmn/aoi` で、新しく作るモデルに当てる規則
    (`…/dmn/<dmn_model>` = `…/dmn/aoi_transmission`)とは食い違う。namespace は
    実行エンジンや利用側がモデルを識別する名前なので、後から変えると参照が切れる。
    新しい最終判定を同じモデルに足す場合も、元の namespace のままにする。
    """
    bundle = generate_wiring_bundle(
        intermediate_row_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    assert 'namespace="http://gijinka.example.com/dmn/aoi"' in bundle.dmn_xml
    assert (
        'namespace="http://gijinka.example.com/dmn/aoi_transmission"'
        not in bundle.dmn_xml
    )
    # 新しい判定は同じ definitions の中に入っている(D17)
    assert f'id="{VERBAL_DECISION_ID}"' in bundle.dmn_xml


# --------------------------------------------------------------------------
# 6. C12: 中間判定に足した出力値を既存の最終判定が受け止めるか(D48)
# --------------------------------------------------------------------------

VERBAL2_DECISION_ID = "test_decision_verbal2"
VERBAL2_TABLE_ID = "test_dt_verbal2"
NEW_LEVEL = "中(生年月日・連絡先一致)"


def _c12_ir(extra_rows: list[RuleRowDraft]) -> ClauseIR:
    """第22回の第14条と同じ形の IR(本人確認判定に新しい確認レベルを足す)。

    `extra_rows` に送信可否判定への行を渡すと、足した値を受け止める形になる。
    """
    new_table = NewDecisionTableDraft(
        decision_table_id=VERBAL2_TABLE_ID,
        decision_id=VERBAL2_DECISION_ID,
        decision_name="テスト口頭伝達可否判定2",
        input_columns=["本人確認判定.identity_level"],
        rule_rows=[
            RuleRowDraft(
                row_id="test_verbal2_r1",
                decision_table_id=VERBAL2_TABLE_ID,
                position=1,
                conditions={"本人確認判定.identity_level": f'"高","{NEW_LEVEL}"'},
                outputs={"decision": "許可", "reason_code": "test_ok"},
            ),
            RuleRowDraft(
                row_id="test_verbal2_r2",
                decision_table_id=VERBAL2_TABLE_ID,
                position=2,
                conditions={"本人確認判定.identity_level": "-"},
                outputs={"decision": "禁止", "reason_code": "test_short"},
            ),
        ],
    )
    added_row = RuleRowDraft(
        row_id="test_identity_r_two_elements",
        decision_table_id=DT_IDENTITY,
        position=4,
        conditions={"name_match": "-", "birth_match": "一致", "phone_match": "一致"},
        outputs={"identity_result": "済", "identity_level": NEW_LEVEL},
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第905条",
        action_normalized="テスト口頭伝達2",
        action_is_new=True,
        target=DecisionTarget(
            dmn_model=DMN_MODEL, entry_decision_id=VERBAL2_DECISION_ID
        ),
        facts=FactUsage(referenced_facts=["birth_match", "phone_match"]),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[
                IntermediateChange(
                    table_id=DT_IDENTITY,
                    relation="proper_subset",
                    action="add_row",
                    new_output_values={
                        "identity_level": [
                            ValueAddition(value=NEW_LEVEL, approved_by=APPROVER)
                        ]
                    },
                )
            ],
            final=FinalLayer(compared_table_id=None, relation=None, action="new_table"),
        ),
        new_tables=[new_table],
        row_additions=[added_row] + extra_rows,
    )


def test_c12_stops_the_round22_article14_shape(aoi_registry):
    """C12(D48): 第22回の第14条の形は止まる。

    本人確認判定に「中(生年月日・連絡先一致)」を足すと、それを参照する送信可否判定に
    受け止める行が無い。送信可否判定の tr_r1 は確認レベルの列が「-」だが、連絡同意が
    「不同意」の行なので、同意の行動要求は受け止めない。第22回はこの形を正解IR に
    していて、外部送信が実行時に失敗していた(実測)。正解IR からは外し、形だけを
    ここに残す。
    """
    with pytest.raises(SchemaWiringError, match="C12検証失敗.*送信可否判定"):
        generate_wiring_bundle(
            _c12_ir([]), registry=aoi_registry, dmn_dir=DMN_DIR
        )


def test_c12_passes_when_the_consumer_gets_a_row_for_the_value(aoi_registry, tmp_path):
    """C12(D48): 受け止める行を送信可否判定にも足せば通る。

    足した確認レベルのときの扱いを、同じ IR が送信可否判定に1行足して決める形。
    この行は条文に根拠が要るので、正解IR では採らなかった(D49)。
    """
    accepting_row = RuleRowDraft(
        row_id="test_transmission_r_two_elements",
        decision_table_id=DT_TRANSMISSION,
        position=2,
        conditions={
            "情報分類判定.sensitivity": "-",
            "本人確認判定.identity_level": f'"{NEW_LEVEL}"',
            "contact_consent": "-",
        },
        outputs={"decision": "禁止", "reason_code": "test_two_elements_only"},
    )
    bundle = generate_wiring_bundle(
        _c12_ir([accepting_row]), registry=aoi_registry, dmn_dir=DMN_DIR
    )
    # 足した行が送信可否判定に入り、口頭伝達の判定も作られている
    assert len(_rules_of(bundle.dmn_xml, DT_TRANSMISSION)) == 8
    assert f'id="{VERBAL2_DECISION_ID}"' in bundle.dmn_xml
    # 層1の history に出力値の追加が残る(D50)
    layer1 = {e["decision_table_id"]: e for e in bundle.registry["decision_tables"]}
    added = [
        h for h in layer1[DT_IDENTITY]["history"] if h["change"] == "output_value_addition"
    ]
    assert added == [
        {
            "change": "output_value_addition",
            "output": "identity_level",
            "value": NEW_LEVEL,
            "approved_by": APPROVER,
            "clause_ref": "(テスト用) 架空規程 第905条",
            "provenance": added[0]["provenance"],
        }
    ]
    # 外部送信も評価できる(第22回に実測した失敗が起きない)
    facts = {
        # D59: 氏名の「未提供」は fuzzy_match_name の定義から possible_values に
        # 入るので、そのまま使える。第24回は初期登録に「未提供」が無く、D46 で
        # エスカレーションになるため「不一致」に変えていた
        "name_match": "未提供",
        "birth_match": "一致",
        "phone_match": "一致",
        "has_medical": "含まない",
        "has_pii": "含む",
        "identifiable": "可能",
        "contact_consent": "同意",
    }
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == "禁止"
    assert result["reason_code"] == "test_two_elements_only"


# --------------------------------------------------------------------------
# 7. 知らない値のエスカレーション(D46)と予約語「その他」(D45)
# --------------------------------------------------------------------------


def test_unknown_value_escalates_before_the_dmn(level2_ir, aoi_registry, tmp_path):
    """D46: possible_values に無い値は、DMN を呼ばずにエスカレーションになる。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    facts = {
        "name_match": "一致",
        "birth_match": "一致",
        "phone_match": "一致",
        "has_medical": "含まない",
        "has_pii": "含まない",
        "identifiable": "不可能_公開",
        "contact_consent": "未回答",  # possible_values(不同意・同意・保留・その他)に無い
    }
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == "escalate"
    assert result["reason_code"] == "unknown_fact_value"
    assert result["_unknown_facts"] == ["contact_consent"]


def test_reserved_value_reaches_the_default_row(level2_ir, aoi_registry, tmp_path):
    """D45: 「その他」は知っている値なので、既定の行まで評価が進む。

    あおいの contact_consent は passthrough なので「その他」が自動で付く。
    感度が「低」の行(tr_r7)に落ちて許可になる。
    """
    bound = {
        f["variable"]: f["possible_values"]
        for f in generate_wiring_bundle(
            level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR
        ).bindings["facts"]
    }
    assert bound["contact_consent"] == ["不同意", "同意", "保留", "その他"]
    # 比較型の fact には付かない
    assert "その他" not in bound["birth_match"]

    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    facts = {
        "name_match": "一致",
        "birth_match": "一致",
        "phone_match": "一致",
        "has_medical": "含まない",
        "has_pii": "含まない",
        "identifiable": "不可能_公開",
        "contact_consent": "その他",
    }
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == "許可"
    assert result["reason_code"] == "公開情報"


# --------------------------------------------------------------------------
# 7b. 値が渡されない列のエスカレーション(P70。第90回 パートB)
# --------------------------------------------------------------------------

_LEVEL2_FACTS = {
    "name_match": "一致",
    "birth_match": "一致",
    "phone_match": "一致",
    "has_medical": "含まない",
    "has_pii": "含まない",
    "identifiable": "不可能_公開",
    "contact_consent": "同意",
}


def test_a_missing_value_escalates_with_its_own_reason_code(
    level2_ir, aoi_registry, tmp_path
):
    """P70: required_facts にあるのに値が渡されない列は、人に回る。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    facts = {k: v for k, v in _LEVEL2_FACTS.items() if k != "birth_match"}
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == "escalate"
    # 知らない値(unknown_fact_value)と分ける(2026-12-23 の判断 (B))
    assert result["reason_code"] == "missing_fact_value"
    assert result["_missing_facts"] == ["birth_match"]
    assert "_unknown_facts" not in result


def test_a_missing_value_and_an_unknown_value_are_both_recorded(
    level2_ir, aoi_registry, tmp_path
):
    """P70: 欠けと知らない値が両方あれば、両方を記録する。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    facts = {k: v for k, v in _LEVEL2_FACTS.items() if k != "birth_match"}
    facts["contact_consent"] = "未回答"  # possible_values に無い
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, facts)
    assert result["decision"] == "escalate"
    # 理由コードは知らない値の側(従来の名前)を残す
    assert result["reason_code"] == "unknown_fact_value"
    assert result["_unknown_facts"] == ["contact_consent"]
    assert result["_missing_facts"] == ["birth_match"]


def test_all_values_present_and_known_reaches_the_dmn(
    level2_ir, aoi_registry, tmp_path
):
    """P70: 欠けも知らない値も無ければ、これまでどおり DMN を評価する。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    result = _evaluate(bundle, tmp_path, DECISION_TRANSMISSION, dict(_LEVEL2_FACTS))
    assert result["decision"] == "許可"
    assert "_matched_rule" in result


def test_a_column_the_decision_does_not_read_is_not_missing(
    level2_ir, aoi_registry, tmp_path
):
    """P70: 欠けを見るのは、その判定が読む列だけである(D16 の和集合ではない)。

    バインディング設定は全ルートの和集合なので、そのまま見ると「この判定が読まない
    列」まで欠けになる。本人確認判定は contact_consent を読まないので、渡さなくても
    人に回らない。
    """
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    facts = {
        "name_match": "一致",
        "birth_match": "一致",
        "phone_match": "一致",
    }
    result = _evaluate(bundle, tmp_path, "decision_identity", facts)
    # 中間判定なので "decision" ではなく自分の出力を返す（人に回っていない）
    assert result.get("decision") != "escalate"
    assert "_matched_rule" in result


def test_required_facts_of_follows_the_information_requirements(
    level2_ir, aoi_registry, tmp_path
):
    """P70: 判定が読む列は、DMN の情報要件をたどって決まる。"""
    bundle = generate_wiring_bundle(level2_ir, registry=aoi_registry, dmn_dir=DMN_DIR)
    paths = bundle.write_all(tmp_path, DMN_MODEL)
    model = DmnModel(str(paths["dmn"]))
    assert required_facts_of(model, "decision_identity") == [
        "name_match",
        "birth_match",
        "phone_match",
    ]
    # 送信判定は、たどる先(本人確認・分類)の列まで読む
    assert set(required_facts_of(model, DECISION_TRANSMISSION)) == set(_LEVEL2_FACTS)
    assert required_facts_of(model, "decision_unknown") is None


# --------------------------------------------------------------------------
# 8. 既存モデルへの追記(D57。第24回の穴#1)
# --------------------------------------------------------------------------

STANDALONE_DECISION_ID = "test_decision_standalone"
STANDALONE_TABLE_ID = "test_dt_standalone"


@pytest.fixture
def new_table_only_ir() -> ClauseIR:
    """あおいのモデルに、既存の表に手を入れない新しい表だけを足す IR。

    入力列はあおいの既存 fact(contact_consent)にして、中間判定もドット参照も
    使わない。第24回はこの形で `_needs_existing_dmn` が False になり、単体の DMN が
    生成されて `registry/dmn/aoi_transmission.dmn` を置き換えていた(穴#1)。
    """
    new_table = NewDecisionTableDraft(
        decision_table_id=STANDALONE_TABLE_ID,
        decision_id=STANDALONE_DECISION_ID,
        decision_name="テスト単独判定",
        input_columns=["contact_consent"],
        rule_rows=[
            RuleRowDraft(
                row_id="test_standalone_r1",
                decision_table_id=STANDALONE_TABLE_ID,
                position=1,
                conditions={"contact_consent": "不同意"},
                outputs={"decision": "禁止", "reason_code": "test_no_consent"},
            ),
            RuleRowDraft(
                row_id="test_standalone_r2",
                decision_table_id=STANDALONE_TABLE_ID,
                position=2,
                conditions={"contact_consent": "-"},
                outputs={"decision": "許可", "reason_code": "test_consent"},
            ),
        ],
    )
    return _assemble_test_ir(
        clause_ref="(テスト用) 架空規程 第906条",
        action_normalized="テスト単独行為",
        action_is_new=True,
        target=DecisionTarget(
            dmn_model=DMN_MODEL, entry_decision_id=STANDALONE_DECISION_ID
        ),
        facts=FactUsage(referenced_facts=["contact_consent"]),
        level=LevelDetermination(
            atomic_fact=AtomicFactLayer(covered=True),
            intermediate=[],
            final=FinalLayer(
                compared_table_id=DT_TRANSMISSION,
                relation="disjoint",
                action="new_table",
            ),
        ),
        new_tables=[new_table],
        row_additions=[],
    )


def test_new_table_only_ir_appends_to_the_existing_model(
    new_table_only_ir, aoi_registry
):
    """D57: 新しい表だけを足す IR も、既存の DMN ファイルに追記する。

    第24回までは単体の DMN を生成していたので、あおいの3つの判定が消え、
    namespace も作り直されていた(D39 に反する)。
    """
    bundle = generate_wiring_bundle(
        new_table_only_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    # 元の3つの判定が残っている
    for decision_id in (
        DECISION_IDENTITY,
        "decision_classification",
        DECISION_TRANSMISSION,
    ):
        assert f'id="{decision_id}"' in bundle.dmn_xml, decision_id
    # 新しい判定も同じ definitions の中にある(D17)
    assert f'id="{STANDALONE_DECISION_ID}"' in bundle.dmn_xml
    # namespace は変わらない(D39)
    assert 'namespace="http://gijinka.example.com/dmn/aoi"' in bundle.dmn_xml
    assert (
        'namespace="http://gijinka.example.com/dmn/aoi_transmission"'
        not in bundle.dmn_xml
    )
    # 既存の表の行は1行も増えない
    assert len(_rules_of(bundle.dmn_xml, DT_TRANSMISSION)) == 7
    assert len(_rules_of(bundle.dmn_xml, STANDALONE_TABLE_ID)) == 2


def test_new_table_only_ir_records_the_disjoint_relation(new_table_only_ir, aoi_registry):
    """D58: 列が重ならない相手でも compared_table_id に書ける。"""
    bundle = generate_wiring_bundle(
        new_table_only_ir, registry=aoi_registry, dmn_dir=DMN_DIR
    )
    assert new_table_only_ir.level_determination.final.relation == "disjoint"
    assert new_table_only_ir.level_determination.outcome == "level1_new_table"
    # ルートは新しい判定の1本だけ(既存の最終判定は作り直さない)
    assert [r["decision_id"] for r in bundle.routing_table["routes"]] == [
        STANDALONE_DECISION_ID
    ]
