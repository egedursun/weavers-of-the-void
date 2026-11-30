from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import COMMUNITY_TYPES, EntityStatus
from aerona.domain.enums.polity import OfficeKind
from aerona.engine.context import TickContext
from aerona.engine.phases.births import crown
from aerona.engine.polity.book import Realm, RealmBook
from aerona.engine.polity.laws import LawBook
from aerona.engine.polity.offices import install_ruler, seat_ruler


async def standing_core(ctx: TickContext, realm: Realm) -> EntityRow | None:
    core = await ctx.session.get(EntityRow, realm.profile.core_entity_id) if realm.profile.core_entity_id is not None else None
    if core is not None and core.status is EntityStatus.CANON:
        return core
    if "core_entity_id" in realm.profile.locked:
        return None
    capital = await ctx.session.get(EntityRow, realm.profile.capital_entity_id) if realm.profile.capital_entity_id is not None else None
    standing = [capital] if capital is not None and capital.status is EntityStatus.CANON else []
    for member_id in sorted(realm.members):
        member = await ctx.session.get(EntityRow, member_id)
        if member is not None and member.status is EntityStatus.CANON and member.entity_type in COMMUNITY_TYPES:
            standing.append(member)
    if not standing:
        return None
    realm.profile.core_entity_id = standing[0].id
    return standing[0]


async def crown_from_the_core(ctx: TickContext, realm: Realm, laws: LawBook) -> EntityRow | None:
    seat = realm.office(OfficeKind.RULER)
    if seat is None or seat.holder_entity_id is not None or held(realm.entity.id):
        return None
    core = await standing_core(ctx, realm)
    if core is None or held(core.id):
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
