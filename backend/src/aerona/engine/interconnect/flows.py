from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum


class FlowCategory(StrEnum):
    BIRTH = "birth"
    GROWTH = "growth"
    DEATH = "death"
    CASUALTY = "casualty"
    DISASTER = "disaster"
    FAMINE = "famine"
    PLAGUE = "plague"
    MIGRATION = "migration"
    LEVY = "levy"
    JOURNEY = "journey"
    CAPTIVE = "captive"
    CONVERSION = "conversion"
    MERGE = "merge"
    CREATION = "creation"
    DIVINE = "divine"
    PLAYER = "player"
    TRANSFORMATION = "transformation"
    UNSPECIFIED = "unspecified"


TRANSFERS = frozenset({FlowCategory.MIGRATION, FlowCategory.LEVY, FlowCategory.JOURNEY, FlowCategory.MERGE})
SOURCES = frozenset({FlowCategory.BIRTH, FlowCategory.GROWTH, FlowCategory.CREATION, FlowCategory.CONVERSION, FlowCategory.CAPTIVE})
SINKS = frozenset({FlowCategory.DEATH, FlowCategory.CASUALTY, FlowCategory.DISASTER, FlowCategory.FAMINE, FlowCategory.PLAGUE, FlowCategory.TRANSFORMATION})

FLOW_CATEGORY: ContextVar[FlowCategory | None] = ContextVar("flow_category", default=None)


@contextmanager
def flowing(category: FlowCategory) -> Iterator[None]:
    token = FLOW_CATEGORY.set(category)
    try:
        yield
    finally:
        FLOW_CATEGORY.reset(token)


def current_category(phase: str) -> FlowCategory:
    explicit = FLOW_CATEGORY.get()
    if explicit is not None:
        return explicit
    return PHASE_FLOWS.get(phase, FlowCategory.UNSPECIFIED)


C = FlowCategory
PHASE_FLOWS: dict[str, FlowCategory] = {
    "wizards": C.DEATH,
    "crowds": C.CASUALTY,
    "creator_mood": C.DIVINE,
    "ruins": C.MIGRATION,
    "fossils": C.CONVERSION,
    "rite_cycles": C.DEATH,
    "mass_weapons": C.CASUALTY,
    "diplomacy": C.LEVY,
    "settle_modes": C.DEATH,
    "war_upkeep": C.LEVY,
    "estates": C.LEVY,
    "veterans": C.MIGRATION,
    "order_of_battle": C.LEVY,
    "gatherings": C.LEVY,
    "folk_spirits": C.DISASTER,
    "fortune": C.DISASTER,
    "mysteries": C.CASUALTY,
    "constructs": C.CASUALTY,
    "campaigns": C.CASUALTY,
    "prisoners": C.CAPTIVE,
    "war_casualties": C.CASUALTY,
    "ethnic_relations": C.CASUALTY,
    "travel": C.JOURNEY,
    "exploration": C.MIGRATION,
    "famine_migration": C.MIGRATION,
    "agrarian_cycles": C.MIGRATION,
    "refugees": C.MIGRATION,
    "population_policy": C.MIGRATION,
    "settlement_cycles": C.MIGRATION,
    "institution_cycles": C.MERGE,
    "schisms": C.MERGE,
    "resource_mechanics": C.DEATH,
    "resource_economy": C.DISASTER,
    "trade_flow": C.DISASTER,
    "price_of_magic": C.DEATH,
    "horror": C.DEATH,
    "beyond": C.DEATH,
    "curse_decay": C.DEATH,
    "monster_raids": C.CASUALTY,
    "beast_cycles": C.CASUALTY,
    "creature_rebellion": C.CASUALTY,
    "life_seed": C.CREATION,
    "convoys": C.MIGRATION,
    "vaccination": C.PLAGUE,
    "plague_responses": C.PLAGUE,
    "natural_disasters": C.DISASTER,
    "climate_transition": C.DISASTER,
    "planetary_climate": C.DISASTER,
    "impacts": C.DISASTER,
    "cosmic_features": C.DISASTER,
    "star_lives": C.DISASTER,
    "research_cycles": C.DISASTER,
    "event_phases": C.FAMINE,
    "danger_harm": C.DISASTER,
    "terrain_hazards": C.DISASTER,
    "settlement_life": C.DISASTER,
    "treaty_cycles": C.LEVY,
    "polity_cycles": C.LEVY,
    "affairs": C.LEVY,
    "resilience": C.MIGRATION,
    "people_cycles": C.MERGE,
    "society_mobility": C.MIGRATION,
    "labour_regimes": C.MIGRATION,
    "society_economy": C.FAMINE,
    "epidemics": C.PLAGUE,
    "disaster_casualties": C.DISASTER,
    "spontaneous_births": C.BIRTH,
    "couple_births": C.BIRTH,
    "hero_births": C.BIRTH,
    "population_growth": C.GROWTH,
    "population_baseline": C.GROWTH,
    "religion_spread": C.CONVERSION,
    "faith_cycles": C.DEATH,
    "world_balance": C.CONVERSION,
    "god_power": C.DIVINE,
    "gods_fate": C.DIVINE,
}
