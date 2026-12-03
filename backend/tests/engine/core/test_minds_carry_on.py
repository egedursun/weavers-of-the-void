from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.faith import CultDoctrineRow
from aerona.db.tables.minds import MindArchiveRow, MindStateRow
from aerona.db.tables.structures import StructureProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.made import MadeMindStance
from aerona.domain.enums.minds import MindOrigin, MindSeat, StateMedium
from aerona.domain.enums.structure import ConstructionState, StructureKind
from aerona.domain.models.entity_stats import CultStats, StructureStats
from aerona.engine.minds.carry_on import divide_vast, reseat_stranded, reunite_copies, revive_kept, spread_copies
from aerona.engine.minds.profiles import profile_of
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement
from tests.engine.core.test_minds_w44 import at


async def test_a_kept_mind_whose_keepers_hold_the_made_dead_worth_keeping_is_restored_from_its_archive(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Keepmoor", world, world.regions[0])
    cult = await entity(session, "The Keepers of Keepmoor", EntityType.CULT, CultStats(), world_id=world.world.id, location_id=town.id)
    session.add(CultDoctrineRow(cult_entity_id=cult.id, made_afterlife_stance=MadeMindStance.KIN, locked=[]))
    hall = await entity(session, "The Keeping Hall", EntityType.STRUCTURE, StructureStats(), world_id=world.world.id, location_id=town.id)
    session.add(MindArchiveRow(structure_entity_id=hall.id, holder_node_id=town.id, locked=[]))
    made = await mortal(session, "Echo", world, town.id)
    ctx = await at(session, 3, continuity={"revive_pct": 100})
    mind = await profile_of(session, ctx.rules, made.id, ctx.epoch)
    mind.origin = MindOrigin.MADE
    made.status, made.end_epoch = EntityStatus.DEAD, 2
    session.add(
        MindStateRow(
            mind_node_id=made.id, taken_epoch=2, fidelity_pct=90, holder_node_id=hall.id, medium_kind=StateMedium.RECORD, owner_node_id=town.id, locked=[]
        )
    )
    await session.flush()
    assert await revive_kept(ctx) == 1
    assert made.status is EntityStatus.CANON
    assert await BondRepository(session).exists_between(made.id, town.id, BondKind.RESTORED_FROM)


async def test_a_mind_that_can_be_copied_copies_itself_into_a_vacant_core_of_its_world(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Corewell", world, world.regions[0], population=5000)
    cores = []
    for name in ("First Core", "Second Core"):
        core = await entity(session, name, EntityType.STRUCTURE, StructureStats(), world_id=world.world.id, location_id=town.id)
        session.add(StructureProfileRow(structure_entity_id=core.id, kind=StructureKind.AI_CORE, construction_state=ConstructionState.COMPLETE, locked=[]))
        cores.append(core)
    ctx = await at(session, 3, continuity={"spread_pct": 100})
    mind = await profile_of(session, ctx.rules, cores[0].id, ctx.epoch)
    mind.origin, mind.seat, mind.seat_node_id = MindOrigin.MADE, MindSeat.STRUCTURE, cores[0].id
    mind.copyable = True
    await session.flush()
    assert await spread_copies(ctx) == 1
    copies = await BondRepository(session).incoming(cores[0].id, BondKind.COPY_OF)
    assert len(copies) == 1
    copy = await profile_of(session, ctx.rules, copies[0].source_node_id, ctx.epoch)
    assert copy.seat_node_id == cores[1].id


async def cores_in(session: AsyncSession, world: CoreWorld, names: tuple[str, ...]) -> list[EntityRow]:
    town = await settlement(session, f"{names[0]} Town", world, world.regions[0], population=5000)
    found = []
    for name in names:
        core = await entity(session, name, EntityType.STRUCTURE, StructureStats(), world_id=world.world.id, location_id=town.id)
        session.add(StructureProfileRow(structure_entity_id=core.id, kind=StructureKind.AI_CORE, construction_state=ConstructionState.COMPLETE, locked=[]))
        found.append(core)
    await session.flush()
    return found


async def test_a_vast_mind_divides_into_a_vacant_core(session: AsyncSession, world: CoreWorld) -> None:
    whole, _spare = await cores_in(session, world, ("Vast Core", "Spare Core"))
    ctx = await at(session, 3, continuity={"divide_pct": 100})
    mind = await profile_of(session, ctx.rules, whole.id, ctx.epoch)
    mind.origin, mind.seat, mind.seat_node_id, mind.copyable, mind.capacity = MindOrigin.MADE, MindSeat.STRUCTURE, whole.id, True, 95
    await session.flush()
    assert await divide_vast(ctx) == 1
    assert len(await BondRepository(session).incoming(whole.id, BondKind.DIVIDED_FROM)) == 1


async def test_a_copy_and_its_source_both_able_to_merge_join_back_into_one(session: AsyncSession, world: CoreWorld) -> None:
    source_core, copy_core = await cores_in(session, world, ("Source Core", "Copy Core"))
    ctx = await at(session, 3, continuity={"reunite_pct": 100})
    for core in (source_core, copy_core):
        mind = await profile_of(session, ctx.rules, core.id, ctx.epoch)
        mind.origin, mind.seat, mind.seat_node_id, mind.mergeable = MindOrigin.MADE, MindSeat.STRUCTURE, core.id, True
    await BondRepository(session).connect(BondDraft(copy_core.id, source_core.id, BondKind.COPY_OF, 2, "copied"))
    await session.flush()
    assert await reunite_copies(ctx) == 1
    assert await BondRepository(session).exists_between(copy_core.id, source_core.id, BondKind.MERGED_INTO)


async def test_a_mind_whose_seat_fell_moves_into_a_vacant_core(session: AsyncSession, world: CoreWorld) -> None:
    home, fallen, spare = await cores_in(session, world, ("Home Core", "Fallen Core", "Haven Core"))
    ctx = await at(session, 3)
    mind = await profile_of(session, ctx.rules, home.id, ctx.epoch)
    mind.origin, mind.seat, mind.seat_node_id, mind.transferable = MindOrigin.MADE, MindSeat.STRUCTURE, fallen.id, True
    fallen.status, fallen.end_epoch = EntityStatus.DESTROYED, 2
    await session.flush()
    assert await reseat_stranded(ctx) == 1
    assert mind.seat_node_id == spare.id
    assert await BondRepository(session).exists_between(home.id, fallen.id, BondKind.TRANSFERRED_FROM)
