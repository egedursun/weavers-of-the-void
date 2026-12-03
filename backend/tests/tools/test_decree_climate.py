from aerona.db.session import Database
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.climate import ClimateOrderRow
from aerona.domain.enums.world import ClimateEra
from tests.tools.factories import seed_realm, son_toolkit
from tests.tools.test_son_tools import ok


async def test_a_son_sets_the_climate_age_of_its_world_and_the_order_names_it(database: Database) -> None:
    realm = await seed_realm(database)
    toolkit = await son_toolkit(database, realm.son_id, action_points=4)
    await ok(toolkit, "decree_climate", {"world_id": realm.cosmos.world_id, "era": "rain", "epochs": 3, "reason": "to green the dry valleys"})
    async with database.read() as session:
        order = await session.get(ClimateOrderRow, realm.cosmos.world_id)
        world = await session.get(WorldRow, realm.cosmos.world_id)
    assert order is not None and order.son_id == realm.son_id and order.era is ClimateEra.RAIN
    assert world is not None and world.climate_epochs_left == 3 and world.climate_imposed_by_son_id == realm.son_id
