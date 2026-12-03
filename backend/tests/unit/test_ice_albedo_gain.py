from aerona.constants.units import PERCENT
from aerona.rules.registry import Rules

COOL_WORLD = 279.0
BARE_ALBEDO = 25.0
FIRST_ICE = 5.0


def settled_temperature(rules: Rules, start: float) -> float:
    table = rules.planetary_climate
    ice, albedo, temperature = FIRST_ICE, BARE_ALBEDO, start
    for _ in range(400):
        target = max(0.0, min(float(PERCENT), (table.thaw_kelvin - temperature) * table.ice_per_kelvin))
        step = max(-table.ice_step, min(table.ice_step, target - ice))
        ice += step
        before = albedo
        albedo = min(95.0, albedo + step * table.albedo_per_ice_pct / PERCENT)
        temperature *= ((PERCENT - albedo) / (PERCENT - before)) ** 0.25
    return temperature


def test_a_cool_world_finds_a_livable_balance_between_its_ice_and_its_warmth() -> None:
    rules = Rules()
    assert settled_temperature(rules, COOL_WORLD) >= rules.orbits.livable_low_kelvin


def test_the_ice_and_brightness_loop_damps_itself() -> None:
    table = Rules().planetary_climate
    kelvin_per_point = COOL_WORLD / (4 * (PERCENT - BARE_ALBEDO))
    assert table.ice_per_kelvin * table.albedo_per_ice_pct / PERCENT * kelvin_per_point < 0.5
