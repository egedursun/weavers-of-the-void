from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.military import SpyNetworkRow
from aerona.db.tables.polity import OfficeRow, PolityMemberRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.polity import OfficeKind
from aerona.domain.models.entity_stats import PolityStats
from aerona.engine.phases.espionage import found_networks, recruits_wanted, watched
from aerona.rules.registry import Rules
from tests.engine.warfare.factories import make, make_ctx
from tests.tools.factories import make_entity


async def realm_of(session: AsyncSession, name: str, world_id: int, population: int) -> tuple[int, int]:
    realm = await make_entity(session, name, EntityType.POLITY, world_id=world_id, stats=PolityStats())
    folk = await make(session, f"{name} folk", EntityType.PEOPLE, world_id, population=population)
    session.add(PolityMemberRow(polity_entity_id=realm.id, member_entity_id=folk.id, locked=[]))
    await session.flush()
    return realm.id, folk.id


async def test_a_realm_at_peace_with_a_spymaster_sets_spies_on_its_neighbour_but_not_on_itself(session: AsyncSession, world_id: int) -> None:
    rules = Rules()
    rules = replace(rules, espionage=replace(rules.espionage, polity_spy_chance=100, watch_chance_pct=100))
    ctx = make_ctx(session, rules)
    watcher, own = await realm_of(session, "Ashmere", world_id, 8000)
    _, foreign = await realm_of(session, "Tolvane", world_id, 6000)
    master = await make(session, "Isse", EntityType.MORTAL, world_id)
    session.add(OfficeRow(polity_entity_id=watcher, kind=OfficeKind.SPYMASTER, holder_entity_id=master.id, locked=[]))
    await session.flush()
    realm = await session.get_one(type(master), watcher)
    seen = [target.id for _, _, target in await watched(ctx, realm)]
    assert seen == [foreign] and own not in seen
    assert await found_networks(ctx) >= 1
    network = await session.scalar(select(SpyNetworkRow).where(SpyNetworkRow.owner_entity_id == watcher))
    assert network is not None and network.target_entity_id == foreign


async def test_a_deep_network_recruits_enough_agents_to_replace_the_retired_and_more(session: AsyncSession, world_id: int) -> None:
    ctx = make_ctx(session)
    _, home = await realm_of(session, "Varnhold", world_id, 9000)
    _, target = await realm_of(session, "Quellmere", world_id, 7000)
    network = SpyNetworkRow(owner_entity_id=home, target_entity_id=target, depth=50, since_epoch=1, locked=[])
    session.add(network)
    await session.flush()
    assert recruits_wanted(ctx, network) == 3 + 2
