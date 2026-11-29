from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from margin_copilot_shared.contracts import (
    MAX_ANSWER_CHARS,
    AgentReply,
    CostChange,
    DraftRequest,
    MarginChangeRequest,
    MarginChangeResult,
    MarginFigures,
    MarginRequest,
    MarginResult,
    PriceChange,
    ProductChange,
    PromotionRow,
    Proposal,
    ProposalError,
    RulesCheck,
    RulesVerdict,
)


def test_a_reply_carries_an_answer_and_an_optional_refusal():
    assert AgentReply(answer="21.3%").refusal is None
    assert AgentReply(answer="That's the South.", refusal="no_access").refusal == "no_access"


@pytest.mark.parametrize(
    "raw",
    [
        {"answer": ""},
        {"answer": "x" * (MAX_ANSWER_CHARS + 1)},
        {"answer": "ok", "refusal": "maybe"},
        {"answer": "ok", "approved": True},
        {"refusal": "no_data"},
        {"answer": 42},
    ],
)
def test_malformed_replies_are_rejected(raw):
    with pytest.raises(ValidationError):
        AgentReply.model_validate(raw)


def test_a_reply_can_carry_citations():
    reply = AgentReply(answer="x", citations=["PP-04 §3.2", "PP-05-N §2"])
    assert reply.citations == ["PP-04 §3.2", "PP-05-N §2"]
    assert AgentReply(answer="x").citations == []


@pytest.mark.parametrize(
    "citations", [["PP-4 §3"], ["see PP-04"], ["PP-04 §3.2"] * 13, ["PP-05-X §1"]]
)
def test_bad_citations_are_rejected(citations):
    with pytest.raises(ValidationError):
        AgentReply(answer="x", citations=citations)


@pytest.mark.parametrize(
    ("fields", "valid"),
    [
        ({"new_price": Decimal("7.25")}, True),
        ({"change_pct": Decimal("7")}, True),
        ({"new_price": Decimal("7.25"), "change_pct": Decimal("3.6")}, False),
        ({}, False),
    ],
)
def test_a_draft_names_a_new_price_or_a_percent(fields, valid):
    if valid:
        DraftRequest(product="UHT milk 1 L", region="N", **fields)
    else:
        with pytest.raises(ValidationError):
            DraftRequest(product="UHT milk 1 L", region="N", **fields)


@pytest.mark.parametrize("extra", [{"tier": "C"}, {"current_price": Decimal("1.00")}])
def test_a_draft_request_cannot_carry_tier_or_price(extra):
    with pytest.raises(ValidationError):
        DraftRequest(product="Fresh milk 1 L", new_price=Decimal("6.60"), **extra)


def test_money_has_two_decimals():
    with pytest.raises(ValidationError):
        DraftRequest(product="UHT milk 1 L", new_price=Decimal("7.255"))


def _proposal(**overrides):
    fields = {
        "id": "0" * 32,
        "region": "N",
        "sku": "DAI-002",
        "product": "UHT milk 1 L",
        "tier": "B",
        "current_price": Decimal("7.00"),
        "new_price": Decimal("7.25"),
        "change_pct": Decimal("3.57"),
        "approver": "manager",
        "clause": "PP-04 §3.2",
        "status": "pending",
        "proposed_by": "oid-1",
        "proposed_at": datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
    }
    return Proposal(**(fields | overrides))


def test_a_proposal_round_trips_as_json():
    proposal = _proposal()
    assert '"current_price":"7.00"' in proposal.model_dump_json()
    assert Proposal.model_validate_json(proposal.model_dump_json()) == proposal


def test_proposal_errors_cap_their_matches():
    ProposalError(error="several products match", matches=["a"] * 10)
    with pytest.raises(ValidationError):
        ProposalError(error="several products match", matches=["a"] * 11)


# --- the fast lane's tool contracts ---

D = date
FIG = {
    "net_sales_mad": Decimal("1000.00"),
    "cogs_mad": Decimal("787.00"),
    "margin_pct": Decimal("21.3"),
}
BASE = {"start": D(2026, 3, 1), "end": D(2026, 3, 31), "region": "N", "category": "Dairy"}


@pytest.mark.parametrize(
    "change",
    [
        {"start": D(2026, 4, 1)},
        {"region": "X"},
        {"category": "Meat"},
        {"sku": "A1"},
    ],
)
def test_a_margin_request_needs_a_region_a_category_and_ordered_dates(change):
    assert MarginRequest(**BASE).region == "N"
    with pytest.raises(ValidationError):
        MarginRequest(**{**BASE, **change})


def test_a_margin_result_has_figures_only_without_a_refusal():
    assert MarginResult(refusal=None, figures=MarginFigures(**FIG)).refusal is None
    assert MarginResult(refusal="no_access").figures is None
    with pytest.raises(ValidationError):
        MarginResult(refusal="no_access", figures=MarginFigures(**FIG))
    with pytest.raises(ValidationError):
        MarginResult(refusal=None)


CHANGE = {
    "before_start": D(2026, 3, 1),
    "before_end": D(2026, 3, 31),
    "after_start": D(2026, 4, 1),
    "after_end": D(2026, 4, 30),
    "region": "C",
    "category": "Grocery",
}


@pytest.mark.parametrize(
    "change",
    [
        {"after_start": D(2026, 3, 31)},
        {"before_start": D(2026, 4, 1), "before_end": D(2026, 3, 1)},
        {"after_end": D(2026, 3, 31)},
    ],
)
def test_a_margin_change_request_needs_periods_in_order(change):
    assert MarginChangeRequest(**CHANGE).category == "Grocery"
    with pytest.raises(ValidationError):
        MarginChangeRequest(**{**CHANGE, **change})


def promo(i=1):
    return PromotionRow(
        promo_id=f"PR{i}",
        sku="S1",
        product_name="Milk",
        start_date=D(2026, 3, 5),
        end_date=D(2026, 3, 9),
        discount_pct=10,
        supplier_funded_pct=50,
    )


def test_a_margin_change_result_round_trips_as_json():
    result = MarginChangeResult(
        refusal=None,
        before=MarginFigures(**FIG),
        after=MarginFigures(**FIG),
        products=[
            ProductChange(
                sku="S1",
                product_name="Milk",
                net_sales_before_mad=Decimal("10.00"),
                margin_before_pct=Decimal("21.3"),
                net_sales_after_mad=None,
                margin_after_pct=None,
                margin_change_pp=None,
            )
        ],
        cost_changes=[
            CostChange(
                sku="S1",
                product_name="Milk",
                tier="A",
                supplier_id="SUP1",
                effective_from=D(2026, 3, 10),
                previous_cost_mad=None,
                unit_cost_mad=Decimal("4.50"),
                change_pct=None,
            )
        ],
        promotions=[promo()],
        price_changes=[
            PriceChange(
                sku="S1",
                product_name="Milk",
                effective_date=D(2026, 3, 12),
                old_price_mad=Decimal("6.00"),
                new_price_mad=Decimal("6.50"),
                change_pct=Decimal("8.3"),
                reason_code="COST",
            )
        ],
    )
    back = MarginChangeResult.model_validate_json(result.model_dump_json())
    assert back == result
    assert back.before.margin_pct == Decimal("21.3")


def test_a_margin_change_result_caps_its_sections():
    MarginChangeResult(
        refusal=None,
        before=MarginFigures(**FIG),
        after=MarginFigures(**FIG),
        promotions=[promo(i) for i in range(50)],
    )
    with pytest.raises(ValidationError):
        MarginChangeResult(
            refusal=None,
            before=MarginFigures(**FIG),
            after=MarginFigures(**FIG),
            promotions=[promo(i) for i in range(51)],
        )


def test_a_margin_change_result_with_a_refusal_is_empty():
    assert MarginChangeResult(refusal="no_data").promotions == []
    with pytest.raises(ValidationError):
        MarginChangeResult(refusal="no_data", promotions=[promo()])
    with pytest.raises(ValidationError):
        MarginChangeResult(refusal=None)


@pytest.mark.parametrize("pct", ["0", "-1", "100.01", "3.555"])
def test_a_rules_check_needs_a_positive_percent_up_to_100(pct):
    with pytest.raises(ValidationError):
        RulesCheck(product="Milk", region="N", change_pct=Decimal(pct))


def test_a_rules_check_accepts_a_valid_percent():
    assert RulesCheck(product="Milk", region="N", change_pct=Decimal("3.6")).change_pct == Decimal(
        "3.6"
    )


VERDICT = {
    "product": "Milk",
    "tier": "A",
    "region": "N",
    "current_price": Decimal("6.00"),
    "new_price": Decimal("6.20"),
    "change_pct": Decimal("3.33"),
    "verdict": "allowed",
    "approver": "manager",
    "manager_limit_pct": Decimal("5"),
    "cap_pct": Decimal("10"),
    "clause": "PP-04 §3.2",
}


def test_a_rules_verdict_names_an_approver_unless_not_allowed():
    assert RulesVerdict(**VERDICT).approver == "manager"
    assert RulesVerdict(**{**VERDICT, "verdict": "not_allowed", "approver": None}).approver is None
    with pytest.raises(ValidationError):
        RulesVerdict(**{**VERDICT, "verdict": "not_allowed"})
    with pytest.raises(ValidationError):
        RulesVerdict(**{**VERDICT, "approver": None})


def test_a_no_access_reply_carries_no_verdict():
    reply = RulesVerdict(refusal="no_access")
    assert reply.verdict is None
    with pytest.raises(ValidationError):
        RulesVerdict(refusal="no_access", **VERDICT)
    with pytest.raises(ValidationError):
        RulesVerdict(refusal=None)
    assert RulesVerdict(**VERDICT).refusal is None


@pytest.mark.parametrize(
    "change",
    [
        {"change_pct": Decimal("100.01")},
        {"change_pct": Decimal("-100.01")},
        {"change_pct": Decimal("3.333")},
        {"change_pct": Decimal("NaN")},
        {"manager_limit_pct": Decimal("100.01")},
        {"manager_limit_pct": Decimal("-1")},
        {"manager_limit_pct": Decimal("5.123")},
        {"manager_limit_pct": Decimal("1" * 40)},
        {"manager_limit_pct": Decimal("NaN")},
        {"cap_pct": Decimal("100.01")},
        {"cap_pct": Decimal("-1")},
        {"cap_pct": Decimal("10.001")},
        {"cap_pct": Decimal("NaN")},
    ],
)
def test_a_rules_verdict_bounds_its_percentages(change):
    with pytest.raises(ValidationError):
        RulesVerdict(**{**VERDICT, **change})
