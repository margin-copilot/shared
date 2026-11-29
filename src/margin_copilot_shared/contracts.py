"""Contracts between services. Agent output is untrusted: receivers validate it here (D-029)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictStr, StringConstraints, model_validator

MAX_ANSWER_CHARS = 4_000
Refusal = Literal["out_of_scope", "no_access", "no_data"]
Citation = Annotated[str, StringConstraints(pattern=r"^PP-\d{2}(-[NCS])? §\d+(\.\d+)?$")]


class AgentReply(BaseModel):
    """An agent's reply over A2A. `refusal` is set only when nothing could be answered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    answer: StrictStr = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    refusal: Refusal | None = None
    citations: list[Citation] = Field(default_factory=list, max_length=12)


Region = Literal["N", "C", "S"]
Money = Annotated[Decimal, Field(gt=0, max_digits=9, decimal_places=2)]


class DraftRequest(BaseModel):
    """The action agent's draft for proposals-api. Tier and current price are deliberately absent:
    proposals-api reads them itself, as the user."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    product: StrictStr = Field(min_length=2, max_length=80)
    region: Region | None = None
    new_price: Money | None = None
    change_pct: Annotated[Decimal, Field(ge=-50, le=100, decimal_places=2)] | None = None

    @model_validator(mode="after")
    def _one_of_price_or_percent(self) -> Self:
        if (self.new_price is None) == (self.change_pct is None):
            raise ValueError("give exactly one of new_price and change_pct")
        return self


class Proposal(BaseModel):
    """A price-change proposal as proposals-api stores it. `approver` is decided at draft time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
    region: Region
    sku: StrictStr = Field(min_length=1, max_length=20)
    product: StrictStr = Field(min_length=1, max_length=80)
    tier: Literal["A", "B", "C"]
    current_price: Money
    new_price: Money
    change_pct: Annotated[Decimal, Field(decimal_places=2)]  # for display; rules use exact values
    approver: Literal["manager", "director"]
    clause: Citation
    status: Literal["pending", "approved", "rejected"]
    proposed_by: StrictStr = Field(min_length=1, max_length=64)
    proposed_at: datetime
    decided_by: StrictStr | None = Field(default=None, max_length=64)
    decided_at: datetime | None = None


class ProposalError(BaseModel):
    """proposals-api's error body."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    error: StrictStr = Field(min_length=1, max_length=300)
    clause: Citation | None = None
    matches: list[Annotated[StrictStr, Field(max_length=80)]] = Field(
        default_factory=list, max_length=10
    )


Category = Literal["Bakery", "Beverages", "Dairy", "Grocery", "Household", "Produce"]
DataRefusal = Literal["no_access", "no_data"]
Mad = Annotated[Decimal, Field(max_digits=16, decimal_places=2)]
Pct = Annotated[Decimal, Field(max_digits=7, decimal_places=1)]
Name = Annotated[StrictStr, Field(min_length=1, max_length=80)]
Sku = Annotated[StrictStr, Field(min_length=1, max_length=20)]
Tier = Literal["A", "B", "C"]
Share = Annotated[int, Field(ge=0, le=100)]
MAX_ROWS = 50


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MarginRequest(_Contract):
    start: date
    end: date
    region: Region
    category: Category

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.start > self.end:
            raise ValueError("start must not be after end")
        return self


class MarginFigures(_Contract):
    net_sales_mad: Mad
    cogs_mad: Mad
    margin_pct: Pct


class MarginResult(_Contract):
    refusal: DataRefusal | None = None
    figures: MarginFigures | None = None

    @model_validator(mode="after")
    def _figures_iff_no_refusal(self) -> Self:
        if (self.refusal is None) != (self.figures is not None):
            raise ValueError("figures if and only if there is no refusal")
        return self


class MarginChangeRequest(_Contract):
    before_start: date
    before_end: date
    after_start: date
    after_end: date
    region: Region
    category: Category

    @model_validator(mode="after")
    def _periods_in_order(self) -> Self:
        if not self.before_start <= self.before_end < self.after_start <= self.after_end:
            raise ValueError("periods must be ordered and must not overlap")
        return self


class ProductChange(_Contract):
    sku: Sku
    product_name: Name
    net_sales_before_mad: Mad | None
    margin_before_pct: Pct | None
    net_sales_after_mad: Mad | None
    margin_after_pct: Pct | None
    margin_change_pp: Pct | None


class CostChange(_Contract):
    sku: Sku
    product_name: Name
    tier: Tier
    supplier_id: Sku
    effective_from: date
    previous_cost_mad: Mad | None
    unit_cost_mad: Mad
    change_pct: Pct | None


class PromotionRow(_Contract):
    promo_id: Sku
    sku: Sku
    product_name: Name
    start_date: date
    end_date: date
    discount_pct: Share
    supplier_funded_pct: Share


class PriceChange(_Contract):
    sku: Sku
    product_name: Name
    effective_date: date
    old_price_mad: Mad
    new_price_mad: Mad
    change_pct: Pct
    reason_code: Sku


class MarginChangeResult(_Contract):
    refusal: DataRefusal | None = None
    before: MarginFigures | None = None
    after: MarginFigures | None = None
    products: list[ProductChange] = Field(default_factory=list, max_length=MAX_ROWS)
    cost_changes: list[CostChange] = Field(default_factory=list, max_length=MAX_ROWS)
    promotions: list[PromotionRow] = Field(default_factory=list, max_length=MAX_ROWS)
    price_changes: list[PriceChange] = Field(default_factory=list, max_length=MAX_ROWS)

    @model_validator(mode="after")
    def _empty_iff_refusal(self) -> Self:
        empty = self.before is None and self.after is None
        rows = self.products or self.cost_changes or self.promotions or self.price_changes
        if self.refusal is None:
            if self.before is None or self.after is None:
                raise ValueError("both figures are required without a refusal")
        elif not empty or rows:
            raise ValueError("a refusal carries no figures and no rows")
        return self


class RulesCheck(_Contract):
    product: StrictStr = Field(min_length=2, max_length=80)
    region: Region
    change_pct: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]


Limit = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=2)]


class RulesVerdict(_Contract):
    """The reply to /rules/check. With `refusal` set (code decides it from the token's region),
    every verdict field is absent; otherwise all but approver and the limits are required."""

    refusal: Literal["no_access"] | None = None
    product: Name | None = None
    tier: Tier | None = None
    region: Region | None = None
    current_price: Money | None = None
    new_price: Money | None = None
    change_pct: (
        Annotated[Decimal, Field(ge=-100, le=100, max_digits=7, decimal_places=2)] | None
    ) = None
    verdict: Literal["allowed", "needs_director", "not_allowed"] | None = None
    approver: Literal["manager", "director"] | None = None
    manager_limit_pct: Limit | None = None
    cap_pct: Limit | None = None
    clause: Citation | None = None

    @model_validator(mode="after")
    def _verdict_or_refusal(self) -> Self:
        required = (
            self.product, self.tier, self.region, self.current_price, self.new_price,
            self.change_pct, self.verdict, self.clause,
        )  # fmt: skip
        optional = (self.approver, self.manager_limit_pct, self.cap_pct)
        if self.refusal is not None:
            if any(v is not None for v in (*required, *optional)):
                raise ValueError("a refusal carries no verdict")
        elif any(v is None for v in required):
            raise ValueError("a verdict needs every verdict field")
        elif (self.approver is None) != (self.verdict == "not_allowed"):
            raise ValueError("approver is absent if and only if the verdict is not_allowed")
        return self
