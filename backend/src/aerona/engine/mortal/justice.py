from contextlib import nullcontext

from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.anatomy import MUTILATIONS
from aerona.catalog.crimes import CRIMES, PENALTY_WORDS
from aerona.catalog.ethics import CRIME_ACTS, HONOUR_MODELS
from aerona.catalog.laws import PENALTY_CRUELTY
from aerona.catalog.life.mortal import MUTILATION_KINDS
from aerona.catalog.thoughts import THOUGHTS
from aerona.constants.units import PERCENT
from aerona.db.tables.customs import BodyMarkRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import closing_the_ended
from aerona.domain.enums.body import BodyPart, DamageType, HarmCause
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.customs import MarkKind, MarkMeaning
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.mind import ActKind, ThoughtKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import CrimeKind, DeathCause, PunishmentKind
from aerona.domain.enums.polity import LawKind
from aerona.engine.belonging.refuge import sheltered
from aerona.engine.body.bands import banded
from aerona.engine.body.hits import Harm
from aerona.engine.childhood.standing import below_responsibility
from aerona.engine.constructs.remaking import may_remake, remake
from aerona.engine.context import TickContext
from aerona.engine.customs.marks import read_mark
from aerona.engine.factions.estates import immune
from aerona.engine.law.prisons import imprison
from aerona.engine.law.sentences import SENTENCES, weigh
from aerona.engine.lifecycle.mortal_death import die
from aerona.engine.lifecycle.wounds import apply_hits
from aerona.engine.mind.ethics import culture_of, honour_of
from aerona.engine.mind.hooks import judged
from aerona.engine.mind.thoughts import think
from aerona.engine.minds.sentences import MIND_PUNISHMENTS, suffer_in_mind
from aerona.engine.mortal.standing import add_infamy, add_wealth
from aerona.engine.polity.laws import LawBook, law_param
from aerona.engine.primitives.maturity import of_age
from aerona.engine.primitives.queries import active_bonds, add_flag, living_entity
from aerona.engine.recording.record import FactInput, RoleValue, record

JUDGED_CRIMES = frozenset({CrimeKind.THEFT, CrimeKind.BLASPHEMY, CrimeKind.TREASON})
CODE_PUNISHMENTS = PENALTY_WORDS
CRIME_TEXT = {kind: spec.text for kind, spec in CRIMES.items()}


def cruelty_of(punishment: PunishmentKind) -> int:
    name = next((name for name, kind in CODE_PUNISHMENTS.items() if kind is punishment), None)
    return PENALTY_CRUELTY.get(name, 0) if name is not None else 0


async def community_ruler(session: AsyncSession, community_id: int | None) -> EntityRow | None:
    if community_id is None:
        return None
    for bond in await active_bonds(session, [BondKind.RULES], targets=[community_id]):
        ruler = await living_entity(session, bond.source_node_id)
        if ruler is not None and ruler.entity_type is EntityType.MORTAL:
            return ruler
    return None


async def code_punishment(ctx: TickContext, community_id: int | None, crime: CrimeKind) -> PunishmentKind:
    value = await law_param(ctx.session, community_id, LawKind.PENAL_CODE, crime.value) if community_id is not None else None
    chosen = CODE_PUNISHMENTS.get(str(value), CRIMES[crime].punishment) if value is not None else CRIMES[crime].punishment
    table = ctx.rules.punishment
    if chosen in MUTILATIONS and community_id is not None and ctx.rng(f"mercy.{community_id}.{crime.value}").chance(table.exile_chance):
        return PunishmentKind.EXILE
    if chosen is PunishmentKind.DEATH and crime is CrimeKind.TREASON and not table.death_for_treason:
        return PunishmentKind.EXILE
    if chosen is PunishmentKind.DEATH and crime is CrimeKind.BLASPHEMY and not table.death_for_blasphemy:
        return PunishmentKind.TONGUE
    cruel = chosen in MUTILATIONS or chosen is PunishmentKind.DEATH
    if cruel and await may_remake(ctx, community_id) and ctx.rng(f"remake.{community_id}.{crime.value}").chance(ctx.rules.punitive_remaking.remake_chance):
        return PunishmentKind.REMAKING
    return chosen


async def shame_publicly(ctx: TickContext, culprit: EntityRow, judge: EntityRow | None) -> None:
    culture = await culture_of(ctx.session, culprit.id)
    spec = HONOUR_MODELS[await honour_of(ctx.session, culture.id if culture is not None else None)]
    await add_infamy(ctx.session, culprit.id, ctx.rules.ethics.pillory_infamy * spec.public_shame_pct / PERCENT, ctx.epoch, rules=ctx.rules)
    size = THOUGHTS[ThoughtKind.WAS_SHAMED].intensity * spec.public_shame_pct / PERCENT
    await think(ctx.session, ctx.rules, culprit.id, ThoughtKind.WAS_SHAMED, ctx.epoch, subject_id=judge.id if judge is not None else None, intensity=size)


async def jailed_or_fined(ctx: TickContext, culprit: EntityRow, punishment: PunishmentKind, case_id: int | None, judge_id: int | None) -> PunishmentKind:
    if punishment in MIND_PUNISHMENTS:
        punishment = await suffer_in_mind(ctx, culprit, punishment, judge_id)
    if punishment is PunishmentKind.IMPRISONMENT and await imprison(ctx, culprit, case_id=case_id) is None:
        return PunishmentKind.FINE
    if punishment is PunishmentKind.REMAKING:
        await remake(ctx, culprit, case_id)
    if punishment in SENTENCES:
        await SENTENCES[punishment](ctx, culprit, case_id)
    return punishment


async def softened(ctx: TickContext, culprit: EntityRow, punishment: PunishmentKind) -> PunishmentKind | None:
    young = await below_responsibility(ctx.session, culprit)
    if young is None:
        return punishment
    return None if young.protected else PunishmentKind.PUBLIC_SHAMING


async def grown_judge(ctx: TickContext, judge: EntityRow | None) -> EntityRow | None:
    return judge if judge is not None and await of_age(ctx.session, judge.id) else None


async def sentence(
    ctx: TickContext, culprit: EntityRow, crime: CrimeKind, punishment: PunishmentKind, *, judge: EntityRow | None = None, case_id: int | None = None
) -> bool:
    return await sentenced(ctx, culprit, crime, punishment, judge=judge, case_id=case_id) is not None


async def sentenced(
    ctx: TickContext, culprit: EntityRow, crime: CrimeKind, punishment: PunishmentKind, *, judge: EntityRow | None = None, case_id: int | None = None
) -> PunishmentKind | None:
    table = ctx.rules.punishment
    reason = f"punished for {CRIME_TEXT[crime]}"
    judge = await grown_judge(ctx, judge)
    softer = await softened(ctx, culprit, punishment)
    if softer is None or await immune(ctx, culprit) or await sheltered(ctx.session, culprit.id):
        return None
    punishment = softer
    await think(ctx.session, ctx.rules, culprit.id, ThoughtKind.WAS_PUNISHED, ctx.epoch, subject_id=judge.id if judge is not None else None)
    await add_infamy(ctx.session, culprit.id, CRIMES[crime].severity * ctx.rules.sentences.severity_infamy_pct / PERCENT, ctx.epoch, rules=ctx.rules)
    if crime in JUDGED_CRIMES:
        await judged(ctx, culprit.id, culprit.id, CRIME_ACTS[crime])
    if punishment is PunishmentKind.PUBLIC_SHAMING:
        await shame_publicly(ctx, culprit, judge)
    punishment = await jailed_or_fined(ctx, culprit, punishment, case_id, judge.id if judge is not None else None)
    if punishment is PunishmentKind.FINE:
        await add_wealth(ctx.session, culprit.id, -table.fine_wealth, ctx.epoch)
    elif punishment is PunishmentKind.FLOGGING:
        await apply_hits(
            ctx,
            culprit,
            Harm(
                ctx.rules.crime.punishment_hp,
                HarmCause.PUNISHMENT,
                reason,
                damage_type=DamageType.BLUNT,
                severity=banded(ctx, ctx.rules.harm_bands.flogging, culprit.id),
            ),
            lethal=False,
        )
    elif punishment is PunishmentKind.EXILE:
        culprit.location_id = None
        await add_flag(ctx.session, culprit.id, EntityFlag.EXILE, ctx.epoch)
    elif punishment is PunishmentKind.BRANDING:
        await apply_hits(
            ctx,
            culprit,
            Harm(
                ctx.rules.crime.punishment_hp,
                HarmCause.PUNISHMENT,
                reason,
                damage_type=DamageType.FIRE,
                part=BodyPart.FACE,
                severity=banded(ctx, ctx.rules.harm_bands.branding, culprit.id),
            ),
            lethal=False,
        )
        await add_infamy(ctx.session, culprit.id, table.branding_infamy, ctx.epoch, rules=ctx.rules)
        ctx.session.add(BodyMarkRow(holder_node_id=culprit.id, kind=MarkKind.BRAND, meaning=MarkMeaning.CRIME, placed_epoch=ctx.epoch, locked=[]))
        await read_mark(ctx, culprit, MarkMeaning.CRIME)
    elif punishment in MUTILATIONS:
        for part in MUTILATIONS[punishment]:
            harm = Harm(
                ctx.rules.crime.punishment_hp,
                HarmCause.PUNISHMENT,
                reason,
                damage_type=DamageType.CUT,
                part=part,
                kind=MUTILATION_KINDS[punishment],
                severity=table.mutilation_severity,
                killer_id=judge.id if judge is not None else None,
            )
            await apply_hits(ctx, culprit, harm, lethal=False)
        if judge is not None:
            await add_infamy(ctx.session, judge.id, table.cruelty_infamy, ctx.epoch, rules=ctx.rules)
            await judged(ctx, judge.id, culprit.id, ActKind.MUTILATION)
    elif punishment is PunishmentKind.DEATH:
        if judge is not None:
            await judged(ctx, judge.id, culprit.id, ActKind.EXECUTION)
        await die(
            ctx, culprit, cause=f"executed for {CRIME_TEXT[crime]}", manner=DeathCause.EXECUTION, killer_id=judge.id if judge is not None else None, forced=True
        )
    town = culprit.location_id
    await weigh(ctx, punishment, town, (await LawBook.load(ctx.session)).member_of.get(town) if town is not None else None)
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.ACCUSED: culprit.id, IncidentRole.JUDGE: judge.id if judge is not None else None}
    facts: dict[str, FactInput] = {"crime": crime, "punishment": punishment, "severity": CRIMES[crime].severity}
    with closing_the_ended() if culprit.status is not EntityStatus.CANON else nullcontext():
        await record(ctx, f"justice.{punishment.value}", roles=roles, facts=facts, place=town)
    return punishment
