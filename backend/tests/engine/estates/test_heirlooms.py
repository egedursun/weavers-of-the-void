from sqlalchemy import select

from aerona.db.tables.culture import ItemProfileRow
from aerona.db.tables.polity import HeirloomRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.culture import ItemClass
from aerona.domain.enums.entity import EntityType
from aerona.domain.models.entity_stats import HouseStats, ItemStats
from aerona.engine.polity.houses import keep_heirlooms
from tests.engine.society.factories import Realm, context, link, make, mortal, settlement


async def test_a_fine_work_a_member_owns_becomes_an_heirloom_though_it_holds_little_power(realm: Realm) -> None:
    town = await settlement(realm, "Keepsake")
    keeper = await mortal(realm, "Lune", location_id=town.id, age=40)
    fine = await make(realm.session, "Carved Bowl", EntityType.ITEM, ItemStats(might=10), world_id=realm.world.id, birth_epoch=1)
    plain = await make(realm.session, "Plain Cup", EntityType.ITEM, ItemStats(might=5), world_id=realm.world.id, birth_epoch=1)
    house = await make(realm.session, "House of Lune", EntityType.HOUSE, HouseStats(), world_id=realm.world.id)
    for item, quality in ((fine, 90), (plain, 40)):
        item.power_level = 1
        realm.session.add(ItemProfileRow(item_entity_id=item.id, item_class=next(iter(ItemClass)), quality=quality, locked=[]))
        await link(realm.session, keeper.id, item.id, BondKind.OWNS)
    await realm.session.flush()
    await keep_heirlooms(context(realm.session), house.id, [keeper])
    kept = set(await realm.session.scalars(select(HeirloomRow.item_entity_id)))
    assert kept == {fine.id}
