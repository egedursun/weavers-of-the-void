from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.primitives.records import retire_in
from aerona.engine.primitives.standing import still_standing
from aerona.engine.recording.record import record


async def dissolve_with_realm(ctx: TickContext, faction_id: int, realm_id: int | None) -> bool:
    if realm_id is None or held(faction_id) or await still_standing(ctx.session, realm_id):
        return False
    faction = await ctx.session.get(EntityRow, faction_id)
    if faction is None or faction.status is not EntityStatus.CANON:
        return False
    await retire_in(ctx, faction, "the realm it stood in had ended, and it dissolved", close_bonds=True)
    with closing_the_ended():
        await record(ctx, "faction.ended_with_realm", roles={IncidentRole.SUBJECT: faction.id, IncidentRole.AUTHORITY: realm_id})
    return True
