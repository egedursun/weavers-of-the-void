from aerona.catalog.couplings import RESTRAINT_BLOCKS
from aerona.db.tables.couplings import CaptiveRestraintRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.couplings import RestraintKind
from aerona.domain.enums.entity import EntityFlag
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.couplings.rite_body import casters_held, components_of, owned_rites, restraints_of, seed_components
from aerona.engine.interconnect.annotations import reads
from aerona.engine.lore.rites import rite_of, schools_for
from aerona.engine.primitives.queries import has_flag
from aerona.engine.recording.record import record


async def known_rites(ctx: TickContext, entity: EntityRow) -> list[int]:
    owned = await owned_rites(ctx, entity.id)
    if not await has_flag(ctx.session, entity.id, EntityFlag.WIZARD):
        return owned
    practised = [found[0].id for school in await schools_for(ctx, entity) if (found := await rite_of(ctx, school)) is not None]
    return sorted({*owned, *practised})


@reads("table.captives", "table.entities", "table.nodes", "table.rite_profiles")
async def restrain_casters(ctx: TickContext) -> None:
    ctx.count("rite_parts_drawn", await seed_components(ctx))
    for captive, entity in await casters_held(ctx):
        if held(entity.id, captive.captor_entity_id):
            continue
        needed = set().union(*[await components_of(ctx, rite) for rite in await known_rites(ctx, entity)])
        known = await restraints_of(ctx, entity.id)
        added: list[RestraintKind] = []
        for restraint, blocks in sorted(RESTRAINT_BLOCKS.items()):
            if restraint not in known and blocks & needed:
                ctx.session.add(CaptiveRestraintRow(captive_id=captive.id, restraint=restraint))
                added.append(restraint)
        if added:
            ctx.count("casters_restrained")
            captor = await ctx.session.get(EntityRow, captive.captor_entity_id)
            await record(
                ctx,
                "rite.restrained",
                roles={IncidentRole.SUBJECT: [entity.id, captive.captor_entity_id]},
                facts={"detail": str(captor.name if captor else "Its captors"), "entity": str(entity.name)},
            )
    await ctx.session.flush()
