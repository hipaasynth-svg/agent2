import pytest
from pydantic import ValidationError

from economics import UnitEconomics


def example(**overrides):
    values = {
        "retail_price": 560, "production_cost": 50, "shipping_cost": 20,
        "packaging_cost": 10, "fixed_fees": 0, "acquisition_cost": 0,
        "refund_reserve": 0, "percentage_fee": 30,
    }
    return UnitEconomics(**(values | overrides))


def test_gallery_contribution():
    item = example()
    assert item.contribution() == pytest.approx(312)
    assert item.margin_percent() == pytest.approx(55.7142857)
    assert item.price_for_contribution(560) == 914.29


def test_unknown_cost_cannot_default_to_zero():
    values = example().model_dump()
    del values["shipping_cost"]
    with pytest.raises(ValidationError):
        UnitEconomics(**values)


@pytest.mark.parametrize("fee", [-1, 100, float("nan")])
def test_invalid_fee(fee):
    with pytest.raises(ValidationError):
        example(percentage_fee=fee)
