from collections.abc import Callable

from aerona.constants.units import PERCENT
from aerona.domain.enums.mortal import HarshnessProfile, HarshnessScale
from aerona.rules.registry import Rules
from aerona.rules.registry.harshness import HarshnessRules


def harshness_profile(rules: Rules) -> HarshnessProfile:
    return HarshnessProfile(max(HarshnessProfile.HEROIC, min(HarshnessProfile.BRUTAL, int(rules.harshness.profile))))


PROFILE_VALUES: dict[HarshnessProfile, dict[HarshnessScale, Callable[[HarshnessRules], int]]] = {
    HarshnessProfile.HEROIC: {
        HarshnessScale.WOUND_LETHALITY: lambda table: table.heroic_wound_lethality_pct,
        HarshnessScale.INFECTION: lambda table: table.heroic_infection_pct,
        HarshnessScale.PERMANENT_INJURY: lambda table: table.heroic_permanent_injury_pct,
        HarshnessScale.DISEASE_DEATH: lambda table: table.heroic_disease_death_pct,
        HarshnessScale.FAMINE_DEATH: lambda table: table.heroic_famine_death_pct,
        HarshnessScale.CHILDBIRTH_DEATH: lambda table: table.heroic_childbirth_death_pct,
        HarshnessScale.BATTLE_LOSS: lambda table: table.heroic_battle_loss_pct,
        HarshnessScale.NOTABLE_SURVIVAL: lambda table: table.heroic_notable_survival_pct,
    },
    HarshnessProfile.REALISTIC: {
        HarshnessScale.WOUND_LETHALITY: lambda table: table.realistic_wound_lethality_pct,
        HarshnessScale.INFECTION: lambda table: table.realistic_infection_pct,
        HarshnessScale.PERMANENT_INJURY: lambda table: table.realistic_permanent_injury_pct,
        HarshnessScale.DISEASE_DEATH: lambda table: table.realistic_disease_death_pct,
        HarshnessScale.FAMINE_DEATH: lambda table: table.realistic_famine_death_pct,
        HarshnessScale.CHILDBIRTH_DEATH: lambda table: table.realistic_childbirth_death_pct,
        HarshnessScale.BATTLE_LOSS: lambda table: table.realistic_battle_loss_pct,
        HarshnessScale.NOTABLE_SURVIVAL: lambda table: table.realistic_notable_survival_pct,
    },
    HarshnessProfile.BRUTAL: {
        HarshnessScale.WOUND_LETHALITY: lambda table: table.brutal_wound_lethality_pct,
        HarshnessScale.INFECTION: lambda table: table.brutal_infection_pct,
        HarshnessScale.PERMANENT_INJURY: lambda table: table.brutal_permanent_injury_pct,
        HarshnessScale.DISEASE_DEATH: lambda table: table.brutal_disease_death_pct,
        HarshnessScale.FAMINE_DEATH: lambda table: table.brutal_famine_death_pct,
        HarshnessScale.CHILDBIRTH_DEATH: lambda table: table.brutal_childbirth_death_pct,
        HarshnessScale.BATTLE_LOSS: lambda table: table.brutal_battle_loss_pct,
        HarshnessScale.NOTABLE_SURVIVAL: lambda table: table.brutal_notable_survival_pct,
    },
}


def harshness(rules: Rules, scale: HarshnessScale) -> float:
    return max(0.0, PROFILE_VALUES[harshness_profile(rules)][scale](rules.harshness) / PERCENT)


def harsh_chance(rules: Rules, scale: HarshnessScale, chance: float) -> float:
    return max(0.0, min(float(PERCENT), chance * harshness(rules, scale)))
