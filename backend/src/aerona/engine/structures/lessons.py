from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import and_, or_, select

from aerona.catalog.life.domain import STANDING_STATES
from aerona.catalog.structure_sections import LAYOUTS
from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.integrity import StructureDesignSectionRow, StructureSectionRow
from aerona.db.tables.structures import StructureDesignRow, StructureProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.integrity import Criticality, SectionState
from aerona.domain.enums.limits import PERCENT_MAX
from aerona.domain.enums.material import MaterialKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.enums.structure import ConstructionState, StructureSection
from aerona.engine.context import TickContext
from aerona.engine.economy.materials import MaterialBook, MaterialProps, workable
from aerona.engine.economy.stocks import lots_of
from aerona.engine.primitives.knowledge import known_levels
from aerona.engine.recording.record import record
from aerona.engine.recording.terms import explaining_alone, term


@dataclass(frozen=True)
class Failing:
    section: StructureSection
    failed: int
    kept: int
    material: MaterialKind | None
    hosts: tuple[int, ...]


async def failings(ctx: TickContext, design: StructureDesignRow) -> Failing | None:
    rows = await ctx.session.execute(
        select(StructureProfileRow, StructureSectionRow)
        .join(EntityRow, EntityRow.id == StructureProfileRow.structure_entity_id)
        .join(StructureSectionRow, StructureSectionRow.structure_entity_id == StructureProfileRow.structure_entity_id)
        .where(
            StructureProfileRow.design_id == design.id,
            or_(
                and_(
                    EntityRow.status == EntityStatus.CANON,
                    StructureProfileRow.construction_state.in_(list(STANDING_STATES)),
                    StructureProfileRow.unpaid_epochs == 0,
                ),
                StructureProfileRow.construction_state == ConstructionState.RUINED,
            ),
        )
        .order_by(StructureProfileRow.structure_entity_id, StructureSectionRow.section)
    )
    overrides = {
        row.section: row for row in await ctx.session.scalars(select(StructureDesignSectionRow).where(StructureDesignSectionRow.design_id == design.id))
    }
    shares = {part.section: part.share for part in LAYOUTS[design.base_kind]}

    def current_way(row: StructureSectionRow) -> bool:
        override = overrides.get(row.section)
        material = override.material if override is not None and override.material is not None else design.material
        share = override.share if override is not None else shares.get(row.section, 0)
        return (material is None or row.material is material) and row.share >= share

    kept: set[int] = set()
    failed: Counter[StructureSection] = Counter()
    materials: dict[StructureSection, MaterialKind | None] = {}
    hosts: dict[StructureSection, set[int]] = defaultdict(set)
    for profile, row in rows.all():
        kept.add(profile.structure_entity_id)
        if row.criticality is Criticality.CRITICAL and row.state is SectionState.DESTROYED and current_way(row):
            failed[row.section] += 1
            materials.setdefault(row.section, row.material)
            if profile.host_entity_id is not None:
                hosts[row.section].add(profile.host_entity_id)
    table = ctx.rules.upkeep
    if len(kept) < table.lesson_structures or not failed:
        return None
    section, count = min(failed.items(), key=lambda item: (-item[1], item[0].value))
    if count * PERCENT < table.lesson_failing_pct * len(kept):
        return None
    return Failing(section, count, len(kept), materials.get(section), tuple(sorted(hosts[section])))


async def at_hand(ctx: TickContext, hosts: tuple[int, ...]) -> set[MaterialKind]:
    found: set[MaterialKind] = set()
    for host in hosts:
        found |= {lot.material for lot in await lots_of(ctx.session, host) if lot.quantity > 0 and lot.material is not None}
    return found


async def lasting_material(ctx: TickContext, design: StructureDesignRow, failing: Failing) -> MaterialKind | None:
    book = await MaterialBook.load(ctx.session)
    current = failing.material or design.material
    now = book.props(design.world_id, current) if current is not None else None
    builders = [design.origin_node_id] if design.origin_node_id is not None else list(failing.hosts)
    known: dict[KnowledgeBranch, int] = {}
    for levels in (await known_levels(ctx.session, builders)).values():
        for branch, level in levels.items():
            known[branch] = max(known.get(branch, 0), level)

    def lasts(props: MaterialProps) -> bool:
        return now is None or props.decay < now.decay or (props.decay == now.decay and props.hardness > now.hardness)

    choices: list[tuple[int, int, str, MaterialKind]] = []
    for material in await at_hand(ctx, failing.hosts):
        props = book.props(design.world_id, material)
        if material is not current and props is not None and lasts(props) and workable(ctx.rules, props, known):
            choices.append((props.decay, -props.hardness, material.value, material))
    return min(choices)[3] if choices else None


async def section_row(ctx: TickContext, design: StructureDesignRow, section: StructureSection) -> StructureDesignSectionRow:
    row = await ctx.session.get(StructureDesignSectionRow, (design.id, section))
    if row is not None:
        return row
    part = next((part for part in LAYOUTS[design.base_kind] if part.section is section), None)
    row = StructureDesignSectionRow(
        design_id=design.id,
        section=section,
        criticality=part.criticality if part is not None else Criticality.CRITICAL,
        share=part.share if part is not None else ctx.rules.upkeep.lesson_share_step,
        material=None,
    )
    ctx.session.add(row)
    return row


async def revise(ctx: TickContext, design: StructureDesignRow, failing: Failing) -> bool:
    material = await lasting_material(ctx, design, failing)
    row = await section_row(ctx, design, failing.section)
    roles = {IncidentRole.SUBJECT: design.entity_id, IncidentRole.ACTOR: design.origin_node_id}
    place = failing.hosts[0] if failing.hosts else None
    if material is not None:
        row.material = material
        await record(
            ctx,
            "structures.design_rematerialled",
            roles=roles,
            facts={"section": failing.section, "material": material, "failed": failing.failed},
            place=place,
        )
        return True
    if row.share >= PERCENT_MAX or ctx.rules.upkeep.lesson_share_step <= 0:
        return False
    gained = min(PERCENT_MAX, row.share + ctx.rules.upkeep.lesson_share_step) - row.share
    with explaining_alone():
        term("upkeep.lesson_share_step", gained, source_node_id=design.entity_id)
        row.share += gained
    await record(ctx, "structures.design_thickened", roles=roles, facts={"section": failing.section, "share": row.share, "failed": failing.failed}, place=place)
    return True


async def builders_learn(ctx: TickContext) -> int:
    designs = await ctx.session.scalars(
        select(StructureDesignRow).where(StructureDesignRow.retired.is_(False), StructureDesignRow.entity_id.is_not(None)).order_by(StructureDesignRow.id)
    )
    revised = 0
    for design in list(designs):
        if design.entity_id is None or held(design.entity_id) or (design.origin_node_id is not None and held(design.origin_node_id)):
            continue
        failing = await failings(ctx, design)
        if failing is not None and await revise(ctx, design, failing):
            revised += 1
    await ctx.session.flush()
    return revised
