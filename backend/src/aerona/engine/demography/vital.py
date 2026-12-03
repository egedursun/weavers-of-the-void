from dataclasses import dataclass, replace

from aerona.catalog.life.demography import BEARING_BANDS, DEATH_RATES
from aerona.catalog.reproduction import SexSpec
from aerona.constants.units import PERCENT
from aerona.db.tables.demography import CohortRow, PeopleBiologyRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.happenings import EventProfileRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.demography import AgeBand, CohortCondition
from aerona.domain.enums.modifier import ModifierOp
from aerona.domain.enums.mortal import HarshnessScale
from aerona.engine.context import TickContext
from aerona.engine.demography.cohorts import CohortKey, age_cohorts, reconcile, row_for, seed, sex_spec, sexes, total
from aerona.engine.environment.years import world_years
from aerona.engine.primitives.harshness import harshness
from aerona.engine.primitives.numbers import apportion, round_half_up
from aerona.engine.primitives.society import class_shares
from aerona.engine.recording.moments import epoch_span
from aerona.engine.recording.terms import explaining, term
from aerona.engine.services.war import ongoing_wars
from aerona.rules.registry import Rules

A = AgeBand


@dataclass(frozen=True)
class Pressures:
    fertility: float
    hunger: float
    crowding: float
    disease: float
    stress: float
    mortality: float
    time: float = 1.0
    calm_disease: float | None = None

    def calm(self) -> "Pressures":
        return replace(self, disease=self.disease if self.calm_disease is None else self.calm_disease)


@dataclass(frozen=True)
class VitalYear:
    births: int
    deaths: dict[AgeBand, int]


async def war_share(ctx: TickContext, community_id: int) -> float:
    start, span = epoch_span(ctx)
    end = start + span
    share = 0.0
    for found in await ongoing_wars(ctx.session, community_id):
        profile = await ctx.session.get(EventProfileRow, found.war.event_entity_id) if found.war.event_entity_id is not None else None
        began = max(start, profile.start_year) if profile is not None and profile.start_year is not None else start
        ended = min(end, profile.end_year) if profile is not None and profile.end_year is not None else end
        fought = found.war.last_clash_epoch == ctx.epoch
        weight = 1.0 if fought else ctx.rules.demography.quiet_war_stress_pct / PERCENT
        share = max(share, max(0, ended - began) / span * weight)
    return min(1.0, share)


async def stress_of(ctx: TickContext, community: EntityRow) -> float:
    rules = ctx.rules
    war = await war_share(ctx, community.id)
    profile = await ctx.session.get(SettlementProfileRow, community.id)
    unrest = (profile.unrest if profile is not None else 0) / PERCENT
    return max(war, min(1.0, unrest * rules.mobility.inequality_crime_pct / PERCENT))


def healed_share(rules: Rules, medicine: int) -> float:
    table = rules.demography
    return max(table.medicine_death_floor_pct / PERCENT, 1 - medicine * table.medicine_death_cut_pct / PERCENT)


def death_rate(rules: Rules, band: AgeBand) -> float:
    table = rules.demography
    rates = {
        A.INFANT: table.infant_mortality_pct,
        A.CHILD: table.child_death_pct_per_year,
        A.YOUTH: table.adult_death_pct_per_year,
        A.ADULT: table.adult_death_pct_per_year,
        A.ELDER: table.elder_death_pct_per_year,
        A.ANCIENT: table.ancient_death_pct_per_year,
    }
    return rates[band] / PERCENT


def one_year(rules: Rules, rows: dict[CohortKey, CohortRow], biology: PeopleBiologyRow | None, pressures: Pressures, spec: SexSpec) -> VitalYear:
    table = rules.demography
    fertility = (biology.fertility_pct if biology is not None else PERCENT) / PERCENT
    bearers = sum(row.count for key, row in rows.items() if key[0] in BEARING_BANDS and key[1] in spec.bearing and key[3] is not CohortCondition.SICK)
    birth_rate = table.birth_pct_per_year / PERCENT * fertility * pressures.fertility
    famine = pressures.hunger**2
    birth_rate *= max(0.0, 1 - famine * table.hunger_birth_pct / PERCENT) * max(0.0, 1 - pressures.stress * table.stress_birth_pct / PERCENT)
    extra = (
        1 + famine * table.hunger_death_pct / PERCENT * harshness(rules, HarshnessScale.FAMINE_DEATH) + pressures.crowding * table.crowding_death_pct / PERCENT
    )
    extra += pressures.disease * table.disease_death_pct / PERCENT * harshness(rules, HarshnessScale.DISEASE_DEATH)
    deaths = {}
    for band in DEATH_RATES:
        people = sum(row.count for key, row in rows.items() if key[0] is band)
        deaths[band] = round_half_up(people * min(1.0, death_rate(rules, band) * extra * pressures.mortality))
    return VitalYear(round_half_up(bearers * birth_rate), deaths)


def take(rows: dict[CohortKey, CohortRow], band: AgeBand, amount: int) -> int:
    keys = sorted((key for key in rows if key[0] is band and rows[key].count > 0), key=lambda key: (-rows[key].count, tuple(part.value for part in key)))
    parts = apportion(amount, {key: float(rows[key].count) for key in keys})
    done = 0
    for key in keys:
        taken = max(0, min(rows[key].count, parts.get(key, 0)))
        rows[key].count -= taken
        done += taken
    return done


async def give_births(ctx: TickContext, community: EntityRow, rows: dict[CohortKey, CohortRow], births: int, spec: SexSpec) -> int:
    if births <= 0:
        return 0
    shares = await class_shares(ctx.session, ctx.rules, community.id)
    weight = sum(max(0.0, value) for value in shares.values()) or 1.0
    kinds = sexes(ctx.rules, spec)
    placed = 0
    slots = [(sex, social_class, max(0.0, share) / weight * sex_share) for sex, sex_share in kinds.items() for social_class, share in shares.items()]
    slots = [slot for slot in slots if slot[2] > 0]
    counts = apportion(births, {(sex, social_class): part for sex, social_class, part in slots})
    for sex, social_class, _part in slots:
        count = max(0, min(counts.get((sex, social_class), 0), births - placed))
        row_for(ctx.session, rows, community.id, (A.INFANT, sex, social_class, CohortCondition.NONE), ctx.epoch).count += count
        placed += count
    return placed


def yearly_rate(year: VitalYear, people: int) -> float:
    return 1 + (year.births - sum(year.deaths.values())) / people if people > 0 else 1.0


def easing(rules: Rules, rows: dict[CohortKey, CohortRow], biology: PeopleBiologyRow | None, pressures: Pressures, spec: SexSpec) -> float:
    people = total(rows)
    pressed = yearly_rate(one_year(rules, rows, biology, pressures, spec), people)
    calm = yearly_rate(one_year(rules, rows, biology, pressures.calm(), spec), people)
    return calm / pressed if pressed > 0 else 1.0


async def demographic_step(ctx: TickContext, community: EntityRow, biology: PeopleBiologyRow | None, pressures: Pressures) -> int:
    rows = await seed(ctx.session, ctx.rules, community, ctx.epoch)
    if not rows:
        return 0
    await reconcile(ctx.session, ctx.rules, community, rows, ctx.epoch)
    before = total(rows)
    sampled = len(world_years(ctx.environment, community.world_id or 0, "births"))
    births = 0
    deaths = 0
    table = ctx.rules.peoples
    spans = (biology.maturity_years, biology.adult_years) if biology is not None else (table.maturity_years, table.adult_years)
    spec = await sex_spec(ctx.session, community)
    with explaining():
        explain_pressures(community.id, pressures, sampled)
        for _ in range(sampled):
            year = one_year(ctx.rules, rows, biology, pressures, spec)
            births += await give_births(ctx, community, rows, year.births, spec)
            deaths += sum(take(rows, band, amount) for band, amount in year.deaths.items())
            age_cohorts(ctx.session, community, rows, spans, ctx.epoch)
        remaining = round_half_up(ctx.rules.time.years_per_epoch * pressures.time) - sampled
        after = total(rows)
        if remaining > 0 and sampled > 0 and before > 0 and after > 0:
            yearly = (after / before) ** (1 / sampled) * easing(ctx.rules, rows, biology, pressures, spec)
            factor = yearly**remaining
            term("demography.unsampled_years", remaining, source_node_id=community.id)
            term("demography.yearly_growth", factor, ModifierOp.MULTIPLY, source_node_id=community.id)
            for row in rows.values():
                row.count = max(0, round_half_up(row.count * factor))
    return total(rows) - before


def explain_pressures(community_id: int, pressures: Pressures, sampled: int) -> None:
    term("demography.sampled_years", sampled, source_node_id=community_id)
    for name in ("fertility", "hunger", "crowding", "disease", "stress", "mortality", "time"):
        term(f"demography.pressure.{name}", getattr(pressures, name), ModifierOp.MULTIPLY, source_node_id=community_id)
