from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.polity import OfficeKind
from aerona.engine.context import TickContext
from aerona.engine.phases.births import crown
from aerona.engine.polity.book import Realm, RealmBook
from aerona.engine.polity.laws import LawBook
from aerona.engine.polity.offices import install_ruler, seat_ruler


async def crown_from_the_core(ctx: TickContext, realm: Realm, laws: LawBook) -> EntityRow | None:
    seat = realm.office(OfficeKind.RULER)
    core_id = realm.profile.core_entity_id
    if seat is None or seat.holder_entity_id is not None or core_id is None or held(realm.entity.id, core_id):
        return None
    core = await ctx.session.get(EntityRow, core_id)
    if core is None or core.status is not EntityStatus.CANON:
        return None
    crowned = await crown(ctx, core)
    return await seat_ruler(ctx, realm, laws) or await install_ruler(ctx, realm, seat, crowned, ended=None, basis="the choice of the court")


async def fill_empty_thrones(ctx: TickContext) -> int:
    book = await RealmBook.load(ctx.session)
    laws = await LawBook.load(ctx.session)
    seated = 0
    for realm in list(book.realms.values()):
        if realm.entity.status is not EntityStatus.CANON or held(realm.entity.id):
            continue
        if await seat_ruler(ctx, realm, laws) is None:
            await crown_from_the_core(ctx, realm, laws)
        throne = realm.office(OfficeKind.RULER)
        seated += int(throne is not None and throne.holder_entity_id is not None)
    return seated
