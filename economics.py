"""Unit economics with explicit inputs; unknown costs are not zero."""

from decimal import Decimal, ROUND_CEILING
from math import isfinite

from pydantic import BaseModel, Field


class UnitEconomics(BaseModel):
    retail_price: float = Field(gt=0, allow_inf_nan=False)
    production_cost: float = Field(ge=0, allow_inf_nan=False)
    shipping_cost: float = Field(ge=0, allow_inf_nan=False)
    packaging_cost: float = Field(ge=0, allow_inf_nan=False)
    fixed_fees: float = Field(ge=0, allow_inf_nan=False)
    acquisition_cost: float = Field(ge=0, allow_inf_nan=False)
    refund_reserve: float = Field(ge=0, allow_inf_nan=False)
    percentage_fee: float = Field(ge=0, lt=100, allow_inf_nan=False)

    def contribution(self) -> float:
        return self.retail_price * (1 - self.percentage_fee / 100) - self.variable_cost()

    def variable_cost(self) -> float:
        return sum((
            self.production_cost, self.shipping_cost, self.packaging_cost,
            self.fixed_fees, self.acquisition_cost, self.refund_reserve,
        ))

    def margin_percent(self) -> float:
        return 100 * self.contribution() / self.retail_price

    def price_for_contribution(self, target: float) -> float:
        if not isfinite(target) or target < 0:
            raise ValueError("Target must be finite and nonnegative")
        costs = sum(Decimal(str(v)) for v in (
            self.production_cost, self.shipping_cost, self.packaging_cost,
            self.fixed_fees, self.acquisition_cost, self.refund_reserve,
        ))
        fee = Decimal(str(self.percentage_fee)) / 100
        price = (costs + Decimal(str(target))) / (1 - fee)
        return float(price.quantize(Decimal("0.01"), rounding=ROUND_CEILING))
