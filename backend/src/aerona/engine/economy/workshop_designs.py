from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass

from sqlalchemy import select, update

from aerona.catalog.production import WORKSHOP_CRAFTS
from aerona.constants.units import PERCENT
from aerona.core.errors import NotFoundError, ValidationFailedError
from aerona.core.grammar import spoken
from aerona.db.tables.economy import WorkshopDesignRow, WorkshopRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mind import SkillRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.economy import WorkshopKind
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.numbers import round_half_up
from aerona.engine.primitives.standing import alive_in_year
from aerona.engine.primitives.stats import stat
from aerona.engine.recording.moments import epoch_span
from aerona.engine.recording.record import record
from aerona.engine.recording.scope import phase_moment

DESIGN_SKILLS = WORKSHOP_CRAFTS
DESIGN_FIELDS = ("output_pct", "capacity_pct", "store_pct", "quality_bonus")
SCALE_MAX = 500


def capacity_scale(design: WorkshopDesignRow | None) -> float:
    return design.capacity_pct / PERCENT if design is not None else 1.0


def output_scale(design: WorkshopDesignRow | None) -> float:
    return design.output_pct / PERCENT if design is not None else 1.0


def quality_bonus(design: WorkshopDesignRow | None) -> int:
    return design.quality_bonus if design is not None else 0


def workshop_store_units(workshop: WorkshopRow | None, design: WorkshopDesignRow | None, per_level: int) -> int:
    if workshop is None:
        return 0
    return round_half_up(workshop.level * per_level * (design.store_pct / PERCENT if design is not None else 1.0))


@dataclass(frozen=True)
class NewDesign:
    world_id: int
    base_kind: WorkshopKind
    name: str
    values: Mapping[str, int]
    description: str | None = None


def checked(values: Mapping[str, int]) -> dict[str, int]:
    unknown = set(values) - set(DESIGN_FIELDS)
    if unknown:
        raise ValidationFailedError(f"Unknown workshop fields: {', '.join(sorted(unknown))}.")
    found: dict[str, int] = {}
    for key, value in values.items():
        high = PERCENT if key == "quality_bonus" else SCALE_MAX
        if not 0 <= value <= high:
            raise ValidationFailedError(f"{key.replace('_', ' ').capitalize()} runs from 0 to {high}.")
        found[key] = value
    return found


async def create_design(ctx: TickContext, design: NewDesign) -> WorkshopDesignRow:
    if not design.name.strip():
        raise ValidationFailedError("A workshop design needs a name.")
    values = {"output_pct": PERCENT, "capacity_pct": PERCENT, "store_pct": PERCENT, "quality_bonus": 0} | checked(design.values)
    row = WorkshopDesignRow(
        world_id=design.world_id,
        base_kind=design.base_kind,
        name=design.name.strip(),
        description=(design.description or "").strip() or None,
        created_epoch=ctx.epoch,
        **values,
    )
    ctx.session.add(row)
    await ctx.session.flush()
    return row


async def design_row(ctx: TickContext, design_id: int) -> WorkshopDesignRow:
    row = await ctx.session.get(WorkshopDesignRow, design_id)
    if row is None:
        raise NotFoundError("No such workshop design.")
    return row


async def edit_design(
    ctx: TickContext, design_id: int, values: Mapping[str, int], *, name: str | None, description: str | None, hold: bool | None
) -> WorkshopDesignRow:
    row = await design_row(ctx, design_id)
    for key, value in checked(values).items():
        setattr(row, key, value)
    if name is not None:
        if not name.strip():
            raise ValidationFailedError("A workshop design needs a name.")
        row.name = name.strip()
    if description is not None:
        row.description = description.strip() or None
    if hold is not None:
        row.held = hold
    await ctx.session.flush()
    return row


async def delete_design(ctx: TickContext, design_id: int) -> str:
    row = await design_row(ctx, design_id)
    name = row.name
    await ctx.session.execute(update(WorkshopRow).where(WorkshopRow.design_id == row.id).values(design_id=None))
    await ctx.session.delete(row)
    await ctx.session.flush()
    return name


async def assign_design(ctx: TickContext, workshop: WorkshopRow, design_id: int) -> None:
    if design_id <= 0:
        workshop.design_id = None
        return
    row = await design_row(ctx, design_id)
    if row.base_kind is not workshop.kind:
        raise ValidationFailedError("A design is built on the workshop kind it was drawn for.")
    workshop.design_id = row.id


async def devise_designs(ctx: TickContext) -> int:
    table = ctx.rules.refining
    drawn = 0
    for workshop in list(await ctx.session.scalars(select(WorkshopRow).where(WorkshopRow.design_id.is_(None)).order_by(WorkshopRow.id))):
        skill = DESIGN_SKILLS.get(workshop.kind)
        community = await ctx.session.get(EntityRow, workshop.community_entity_id)
        if (
            skill is None
            or workshop.held
            or community is None
            or community.world_id is None
            or community.status is not EntityStatus.CANON
            or held(community.id)
        ):
            continue
        here = await present_among(ctx.session, [community.id])
        lived_here = alive_in_year(phase_moment(ctx.environment).year)
        master = await ctx.session.scalar(
            select(EntityRow)
            .join(SkillRow, SkillRow.holder_node_id == EntityRow.id)
            .where(here, lived_here, SkillRow.skill == skill, SkillRow.level >= table.design_skill)
            .order_by(EntityRow.status, SkillRow.level.desc(), EntityRow.id)
            .limit(1)
        )
        if master is None or held(master.id):
            continue
        rng = ctx.rng(f"workshop.design.{workshop.id}.{ctx.epoch}")
        start, years = epoch_span(ctx, whole=True)
        died = stat(master, "death_year") if master.status is not EntityStatus.CANON else None
        lived = years if died is None else max(0, min(years, died - start))
        if not lived or not rng.chance(table.design_pct * lived / years):
            continue
        row = WorkshopDesignRow(
            world_id=community.world_id,
            base_kind=workshop.kind,
            name=f"the {spoken(workshop.kind)} of {master.name}",
            description=None,
            created_epoch=ctx.epoch,
            output_pct=PERCENT + table.design_gain,
            capacity_pct=PERCENT,
            store_pct=PERCENT,
            quality_bonus=table.design_quality,
        )
        ctx.session.add(row)
        await ctx.session.flush()
        workshop.design_id = row.id
        drawn += 1
        with closing_the_ended() if master.status is not EntityStatus.CANON else nullcontext():
            await record(ctx, "workshop.designed", roles={IncidentRole.MAKER: master.id, IncidentRole.PLACE: community.id}, facts={"workshop": workshop.kind})
    return drawn
