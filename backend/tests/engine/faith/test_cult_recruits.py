from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.faith.book import FaithBook
from aerona.engine.faith.recruits import recruit
from aerona.engine.mortal.acts import zeal
from aerona.rules.registry import Rules
from tests.engine.faith.factories import faithful, mortal, tick
from tests.engine.gods.factories import GodsWorld, bond, make_entity, make_son


async def members_of(session: AsyncSession, cult_id: int) -> set[int]:
    statement = select(BondRow.source_node_id).where(BondRow.target_node_id == cult_id, BondRow.kind == BondKind.MEMBER_OF, BondRow.state == BondState.ACTIVE)
    return set(await session.scalars(statement))


async def test_followers_living_at_a_cults_seat_join_it(session: AsyncSession, world: GodsWorld, rules: Rules) -> None:
    rules = replace(rules, faith=replace(rules.faith, cult_join_chance=100))
    ctx = tick(session, rules)
    faith = await faithful(session, world)
    other = await make_son(session, "Oru", world.world.id)
    devout = await mortal(session, world, faith.town, "Aven")
    await bond(session, devout.id, faith.god.id, BondKind.WORSHIPS)
    plain = await mortal(session, world, faith.town, "Sel")
    stranger = await mortal(session, world, faith.town, "Tam")
    await bond(session, stranger.id, other.id, BondKind.WORSHIPS)
    elsewhere = await make_entity(session, "Farstead", EntityType.SETTLEMENT, world_id=world.world.id, location_id=world.region.id)
    distant = await mortal(session, world, elsewhere, "Rhu")
    await bond(session, distant.id, faith.god.id, BondKind.WORSHIPS)
    book = await FaithBook.load(session)
    lines = await recruit(ctx, book.churches[faith.cult.id], book)
    assert await members_of(session, faith.cult.id) == {devout.id, plain.id}
    assert {line.key for line in lines} == {"faith.joined_cult"}
    again = await recruit(ctx, book.churches[faith.cult.id], book)
    assert again == []


async def test_a_zealot_joins_the_cult_seated_in_their_town(session: AsyncSession, world: GodsWorld, rules: Rules) -> None:
    ctx = tick(session, rules)
    faith = await faithful(session, world)
    zealot = await mortal(session, world, faith.town, "Iro")
    profile = MortalProfileRow(entity_id=zealot.id, locked=[])
    session.add(profile)
    await session.flush()
    broke = await zeal(ctx, zealot, profile, ctx.rng("zeal.test"))
    assert await members_of(session, faith.cult.id) == {zealot.id}
    assert broke.roles[IncidentRole.HOST] == faith.cult.id
