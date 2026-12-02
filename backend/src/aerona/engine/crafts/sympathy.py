from dataclasses import dataclass

from sqlalchemy import delete, select

from aerona.catalog.life.crafts import BURN_AND_FADE_LINK_TOKENS, GUARDED_TOKENS, TOKEN_STRENGTH, TOKENS_WITHIN_REACH_LINK_TOKENS
from aerona.constants.units import PERCENT
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.crafts import MaterialAffinityRow, SympatheticLinkRow
from aerona.db.tables.culture import ArtworkProfileRow, ItemHistoryRow, RiteEffectRow, RiteProfileRow
from aerona.db.tables.customs import EvidenceRow
from aerona.db.tables.economy import WorldMaterialRow
from aerona.db.tables.entities import EntityFlagRow, EntityRow
from aerona.db.tables.folkways import AccusationRow
from aerona.db.tables.intrigue import TrueNameRow
from aerona.db.tables.mind import MemoryRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.crafts import AffinityMode, LinkToken
from aerona.domain.enums.culture import MagicSchool, RiteEffectKind
from aerona.domain.enums.customs import EvidenceKind
from aerona.domain.enums.economy import MaterialFamily
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.folkways import AccusationOutcome
from aerona.domain.enums.mind import ValueAxis
from aerona.engine.body.customs import people_of
from aerona.engine.context import TickContext
from aerona.engine.lore.rites import schools_for
from aerona.engine.mind.book import values_for
from aerona.engine.primitives.naming import seed_of
from aerona.engine.primitives.queries import active_bonds, has_flag

MAGICAL = frozenset({MaterialFamily.PRECIOUS, MaterialFamily.EXOTIC})


async def token_strength(ctx: TickContext, token: LinkToken, target_id: int) -> int:
    strength = TOKEN_STRENGTH[token](ctx.rules)
    if token not in GUARDED_TOKENS:
        return strength
    target = await ctx.session.get(EntityRow, target_id)
    people = await people_of(ctx.session, target) if target is not None else None
    values = await values_for(ctx.session, people.id) if people is not None else {}
    guarded = values.get(ValueAxis.SUPERSTITION, 0) > 0 or values.get(ValueAxis.TRADITION, 0) > 0
    return strength * (PERCENT - ctx.rules.links.guarded_tokens_cut) // PERCENT if guarded else strength


async def tokens_within_reach(ctx: TickContext, caster_id: int, target_id: int) -> list[LinkToken]:
    found = list(TOKENS_WITHIN_REACH_LINK_TOKENS)
    portrait = await ctx.session.scalar(select(ArtworkProfileRow.artwork_entity_id).where(ArtworkProfileRow.subject_node_id == target_id).limit(1))
    if portrait is not None:
        found.append(LinkToken.PORTRAIT)
    owned = select(BondRow.target_node_id).where(BondRow.source_node_id == caster_id, BondRow.kind == BondKind.OWNS, BondRow.state == BondState.ACTIVE)
    touched = await ctx.session.scalar(
        select(ItemHistoryRow.id).where(ItemHistoryRow.item_entity_id.in_(owned), ItemHistoryRow.actor_entity_id == target_id).limit(1)
    )
    if touched is not None:
        found.append(LinkToken.FRAGMENT)
    kept = await ctx.session.scalar(
        select(BondRow.target_node_id)
        .join(EntityRow, EntityRow.id == BondRow.target_node_id)
        .where(BondRow.source_node_id == target_id, BondRow.kind == BondKind.OWNS, BondRow.state == BondState.ACTIVE, EntityRow.entity_type == EntityType.ITEM)
        .limit(1)
    )
    if kept is not None:
        found.append(LinkToken.POSSESSION)
    return found


@dataclass
class SympathyTally:
    affinities: int = 0
    taken: int = 0
    burned: int = 0
    faded: int = 0
    evidence: int = 0


async def keep_affinities(ctx: TickContext, tally: SympathyTally) -> None:
    table = ctx.rules.affinities
    known = set(await ctx.session.scalars(select(MaterialAffinityRow.material_id)))
    for material in list(await ctx.session.scalars(select(WorldMaterialRow).where(WorldMaterialRow.family.in_(MAGICAL)).order_by(WorldMaterialRow.id))):
        if material.id in known:
            continue
        rng = ctx.rng(seed_of("affinity", material.id))
        if not rng.chance(table.seed_chance):
            continue
        ctx.session.add(MaterialAffinityRow(material_id=material.id, school=rng.pick(list(MagicSchool)), mode=rng.pick(list(AffinityMode)), locked=[]))
        tally.affinities += 1


async def casters(ctx: TickContext) -> list[EntityRow]:
    cursing = set(await ctx.session.scalars(select(RiteEffectRow.rite_entity_id).where(RiteEffectRow.effect == RiteEffectKind.CURSE)))
    if not cursing:
        return []
    bonds = await active_bonds(ctx.session, [BondKind.OWNS], targets=sorted(cursing))
    schools = set(await ctx.session.scalars(select(RiteProfileRow.school).where(RiteProfileRow.rite_entity_id.in_(sorted(cursing)))))
    wizards = await ctx.session.scalars(
        select(EntityRow)
        .join(EntityFlagRow, EntityFlagRow.entity_id == EntityRow.id)
        .where(EntityFlagRow.flag == EntityFlag.WIZARD, EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
        .order_by(EntityRow.id)
    )
    practised = [wizard.id for wizard in list(wizards) if schools & set(await schools_for(ctx, wizard))]
    ids = sorted({bond.source_node_id for bond in bonds} | set(practised))
    rows = await ctx.session.scalars(
        select(EntityRow)
        .where(EntityRow.id.in_(ids), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
        .order_by(EntityRow.id)
    )
    return [row for row in rows if not held(row.id)]


async def take_links(ctx: TickContext, tally: SympathyTally) -> None:
    table = ctx.rules.sympathy
    for caster in await casters(ctx):
        grudge = await ctx.session.scalar(
            select(MemoryRow)
            .join(EntityRow, EntityRow.id == MemoryRow.subject_node_id)
            .where(
                MemoryRow.holder_node_id == caster.id,
                MemoryRow.magnitude < 0,
                EntityRow.location_id == caster.location_id,
                EntityRow.status == EntityStatus.CANON,
            )
            .order_by(MemoryRow.magnitude, MemoryRow.id)
            .limit(1)
        )
        if grudge is None or grudge.subject_node_id is None or held(grudge.subject_node_id):
            continue
        rng = ctx.rng(seed_of("sympathy", caster.id, ctx.epoch))
        if not rng.chance(table.take_chance):
            continue
        token = rng.pick(await tokens_within_reach(ctx, caster.id, grudge.subject_node_id))
        true_name = await ctx.session.get(TrueNameRow, grudge.subject_node_id)
        if true_name is not None and caster.id in true_name.known_by:
            token = LinkToken.TRUE_NAME
        ctx.session.add(
            SympatheticLinkRow(
                holder_node_id=caster.id,
                target_node_id=grudge.subject_node_id,
                token=token,
                strength=await token_strength(ctx, token, grudge.subject_node_id),
                obtained_epoch=ctx.epoch,
                locked=[],
            )
        )
        tally.taken += 1


async def burn_and_fade(ctx: TickContext, tally: SympathyTally) -> None:
    table = ctx.rules.sympathy
    for row in list(await ctx.session.scalars(select(SympatheticLinkRow).order_by(SympatheticLinkRow.id))):
        if held(row.holder_node_id) or held(row.target_node_id):
            continue
        burnt = (
            row.token in BURN_AND_FADE_LINK_TOKENS
            and await has_flag(ctx.session, row.target_node_id, EntityFlag.CURSED)
            and ctx.rng(seed_of("sympathy.burn", row.id, ctx.epoch)).chance(table.burn_chance)
        )
        if burnt:
            await ctx.session.execute(delete(SympatheticLinkRow).where(SympatheticLinkRow.id == row.id))
            tally.burned += 1
            continue
        if "strength" in row.locked:
            continue
        remaining = row.strength - table.decay
        if remaining <= 0:
            await ctx.session.execute(delete(SympatheticLinkRow).where(SympatheticLinkRow.id == row.id))
            tally.faded += 1
            continue
        row.strength = remaining


async def links_as_evidence(ctx: TickContext, tally: SympathyTally) -> None:
    accused = await ctx.session.scalars(
        select(AccusationRow).where(AccusationRow.outcome == AccusationOutcome.PENDING, AccusationRow.case_id.is_not(None)).order_by(AccusationRow.id)
    )
    for accusation in list(accused):
        links = list(await ctx.session.scalars(select(SympatheticLinkRow).where(SympatheticLinkRow.holder_node_id == accusation.accused_node_id)))
        if not links or accusation.case_id is None:
            continue
        laid = await ctx.session.scalar(
            select(EvidenceRow.id).where(
                EvidenceRow.case_id == accusation.case_id, EvidenceRow.kind == EvidenceKind.MAGIC, EvidenceRow.points_to_node_id == accusation.accused_node_id
            )
        )
        if laid is not None:
            continue
        ctx.session.add(
            EvidenceRow(
                case_id=accusation.case_id,
                kind=EvidenceKind.MAGIC,
                points_to_node_id=accusation.accused_node_id,
                reliability=max(link.strength for link in links),
                found_epoch=ctx.epoch,
                locked=[],
            )
        )
        tally.evidence += 1


async def keep_sympathy(ctx: TickContext, tally: SympathyTally) -> None:
    await keep_affinities(ctx, tally)
    await take_links(ctx, tally)
    await ctx.session.flush()
    await burn_and_fade(ctx, tally)
    await links_as_evidence(ctx, tally)
    await ctx.session.flush()
