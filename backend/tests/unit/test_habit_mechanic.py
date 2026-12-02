from dataclasses import replace
from types import SimpleNamespace
from typing import cast

from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.economy import CommodityKind
from aerona.domain.enums.society import ResourceMechanic
from aerona.engine.primitives.mechanics import _rolled, fits
from aerona.rules.registry import Rules


def test_only_goods_that_can_form_a_habit_draw_the_addictive_mechanic() -> None:
    assert not fits(ResourceMechanic.ADDICTIVE, None, CommodityKind.LIVESTOCK)
    assert not fits(ResourceMechanic.ADDICTIVE, None, CommodityKind.TIMBER)
    assert fits(ResourceMechanic.ADDICTIVE, None, CommodityKind.HERBS)
    base = Rules()
    weights = {field: 0 for field in ("weight_decaying", "weight_sentient", "weight_depletion_price", "weight_fixed", "weight_sacred")}
    rules = replace(base, mechanics=replace(base.mechanics, resource_die_chance=100, weight_addictive=100, **weights))
    herds = [_rolled(rules, cast(EntityRow, SimpleNamespace(id=index)), None, CommodityKind.LIVESTOCK) for index in range(1, 40)]
    herbs = [_rolled(rules, cast(EntityRow, SimpleNamespace(id=index)), None, CommodityKind.HERBS) for index in range(1, 40)]
    assert all(ResourceMechanic.ADDICTIVE not in rolled for rolled in herds)
    assert all(rolled == [ResourceMechanic.ADDICTIVE] for rolled in herbs)
