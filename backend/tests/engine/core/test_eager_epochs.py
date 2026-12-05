from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS
from aerona.db.kind_concepts.registry import CONCEPTS
from aerona.db.kind_concepts.spec import ConceptSpec
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.session import Database
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.changes import StateChangeRow, StateCheckpointRow
from aerona.db.tables.creator_bonds import CovenantRow, CreatorChosenRow
from aerona.db.tables.culture import LegendProfileRow, RumourRow, TraditionProfileRow
from aerona.db.tables.cycles import GiftRow, IndentureRow
from aerona.db.tables.divine_powers import DivinePowerRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.estates import EstateProfileRow, MovementProfileRow
from aerona.db.tables.evolution import TraitHistoryRow
from aerona.db.tables.faith import CultHoldingRow
from aerona.db.tables.finance import CreditProfileRow, EconomicIndicatorRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.kinds import KindHoldingRow
from aerona.db.tables.lore import ChronicleRow
from aerona.db.tables.mind import MemoryRow, TraitRow
from aerona.db.tables.minds import MindProfileRow
from aerona.db.tables.node import NodeBirthRow
from aerona.db.tables.ownership import SiteProfitRow
from aerona.db.tables.pantheon import PantheonStructureRow, PantheonTieRow, SyncretismRow
from aerona.db.tables.urban import ConvoyRow, FleetRow
from aerona.db.tables.works import PublicWorksRow
from aerona.domain.enums.culture import TraditionFunction
from aerona.domain.enums.entity import ENDED_STATUSES, SOCIETY_TYPES, EntityStatus
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.pipeline import simulate
from aerona.engine.recording.checkpoints import take_checkpoint
from aerona.rules.registry import Rules
from aerona.services.integrity.record_links import checkpoint_still_holds
from tests.engine.core.stirring import eager, stir
from tests.engine.integration.factories import seed_rich_cosmos

EPOCHS = 5
SLEEP_FUNCTIONS = frozenset({TraditionFunction.VIGIL, TraditionFunction.REST_CUSTOM})
LIVED_DIVINE = (DivinePowerRow, PantheonStructureRow, PantheonTieRow, SyncretismRow, CovenantRow, CreatorChosenRow)
LIVED_STEPS = ("ways_of_life", "foodways", "crafts_of_life", "traits_and_works", "culture_kinds", "society_kinds")


async def twin_derivatives(session: AsyncSession, spec: ConceptSpec) -> bool:
    query = (
        select(KindHoldingRow.holder_node_id, spec.table.derived_from_id)
        .join(spec.table, spec.table.id == KindHoldingRow.kind_id)
        .where(KindHoldingRow.concept == spec.concept, spec.table.derived_from_id.is_not(None))
        .group_by(KindHoldingRow.holder_node_id, spec.table.derived_from_id)
        .having(func.count() > 1)
    )
    return await session.scalar(select(func.count()).select_from(query.subquery())) != 0


GENERIC_FOUNDING = "faction.founded"


async def made_twice(session: AsyncSession) -> list[str]:
    rows = await session.execute(
        select(IncidentParticipantRow.node_id, func.group_concat(IncidentRow.kind))
        .join(IncidentRow, IncidentRow.id == IncidentParticipantRow.incident_id)
        .where(IncidentParticipantRow.role == IncidentRole.PRODUCT)
        .group_by(IncidentParticipantRow.node_id)
        .having(func.count(func.distinct(IncidentRow.id)) > 1, func.max(IncidentRow.kind == GENERIC_FOUNDING))
    )
    return sorted(f"{node}: {kinds}" for node, kinds in rows)


HELD_BY: tuple[tuple[Any, Any], ...] = (
    (MemoryRow.holder_node_id, MemoryRow.epoch),
    (TraitHistoryRow.holder_entity_id, TraitHistoryRow.epoch),
    (EconomicIndicatorRow.subject_node_id, EconomicIndicatorRow.epoch),
    (SiteProfitRow.owner_node_id, SiteProfitRow.epoch),
    (InjuryRow.bearer_node_id, InjuryRow.epoch),
    (CultHoldingRow.holding_entity_id, CultHoldingRow.since_epoch),
    (TraitRow.node_id, TraitRow.epoch),
    (PublicWorksRow.place_node_id, PublicWorksRow.begun_epoch),
    (GiftRow.giver_node_id, GiftRow.epoch),
    (GiftRow.receiver_node_id, GiftRow.epoch),
    (MindProfileRow.node_id, MindProfileRow.updated_epoch),
    (CreditProfileRow.subject_node_id, CreditProfileRow.epoch),
    (ConvoyRow.owner_entity_id, ConvoyRow.departed_epoch),
)


async def taken_after_their_end(session: AsyncSession) -> list[str]:
    found = []
    for holder, epoch in HELD_BY:
        late = await session.scalar(
            select(func.count())
            .select_from(holder.class_)
            .join(EntityRow, EntityRow.id == holder)
            .where(EntityRow.end_epoch.is_not(None), EntityRow.status.in_(sorted(ENDED_STATUSES)), epoch > EntityRow.end_epoch)
        )
        if late:
            found.append(f"{holder.class_.__tablename__}: {late}")
    return found


ENDS_WITH: tuple[Any, ...] = (IndentureRow.community_entity_id, FleetRow.owner_entity_id)


async def kept_after_their_end(session: AsyncSession, before: int) -> list[str]:
    found = []
    for holder in ENDS_WITH:
        kept = await session.scalar(
            select(func.count())
            .select_from(holder.class_)
            .join(EntityRow, EntityRow.id == holder)
            .where(EntityRow.status.in_(sorted(ENDED_STATUSES)), EntityRow.end_epoch < before)
        )
        if kept:
            found.append(f"{holder.class_.__tablename__}: {kept}")
    return found


async def twin_happenings(session: AsyncSession) -> list[str]:
    told = aliased(IncidentRow)
    rows = await session.execute(
        select(IncidentRow.kind, func.count())
        .join(told, (told.cause_incident_id == IncidentRow.id) & (told.kind == IncidentRow.kind))
        .where(IncidentRow.chronicle_id.is_(None), told.chronicle_id.is_not(None))
        .group_by(IncidentRow.kind)
        .order_by(IncidentRow.kind)
    )
    return [f"{kind}: {count}" for kind, count in rows]


async def tales_told_twice(session: AsyncSession, since: int) -> list[str]:
    rows = await session.execute(
        select(LegendProfileRow.subject_node_id, func.count())
        .join(EntityRow, EntityRow.id == LegendProfileRow.legend_entity_id)
        .join(RumourRow, RumourRow.legend_entity_id == LegendProfileRow.legend_entity_id)
        .where(EntityRow.status == EntityStatus.CANON, EntityRow.birth_epoch > since, LegendProfileRow.subject_node_id.is_not(None))
        .group_by(LegendProfileRow.subject_node_id)
        .having(func.count(func.distinct(LegendProfileRow.legend_entity_id)) > 1)
    )
    return [f"{subject}: {count}" for subject, count in rows]


async def sleep_customs_of_groups(session: AsyncSession, since: int) -> int:
    custom = aliased(EntityRow)
    return int(
        await session.scalar(
            select(func.count())
            .select_from(TraditionProfileRow)
            .join(custom, custom.id == TraditionProfileRow.tradition_entity_id)
            .join(EntityRow, EntityRow.id == custom.location_id)
            .where(
                TraditionProfileRow.kind.in_(sorted(SLEEP_FUNCTIONS)),
                custom.birth_epoch > since,
                EntityRow.entity_type.not_in(sorted(SOCIETY_TYPES)),
            )
        )
        or 0
    )


async def groups_of_ended_realms(session: AsyncSession, before: int) -> list[str]:
    found = []
    realm = aliased(EntityRow)
    for profile in (EstateProfileRow, MovementProfileRow):
        rows = await session.execute(
            select(EntityRow.id, EntityRow.birth_epoch, realm.id, realm.status, realm.end_epoch)
            .select_from(profile)
            .join(EntityRow, EntityRow.id == profile.faction_entity_id)
            .join(realm, realm.id == profile.polity_entity_id)
            .where(EntityRow.status == EntityStatus.CANON, realm.status.in_(sorted(ENDED_STATUSES)), realm.end_epoch < before)
            .order_by(EntityRow.id)
        )
        for faction, born, owner, status, ended in rows:
            found.append(f"{profile.__tablename__} {faction} born {born} of realm {owner} {status} in {ended}")
    return found


async def moments_told_twice(session: AsyncSession, since: int) -> list[str]:
    rows = await session.execute(
        select(ChronicleRow.template_key, ChronicleRow.year, ChronicleRow.text)
        .where(ChronicleRow.epoch > since, ChronicleRow.template_key.is_not(None))
        .group_by(ChronicleRow.epoch, ChronicleRow.year, ChronicleRow.text, ChronicleRow.template_key)
        .having(func.count() > 1)
        .order_by(ChronicleRow.template_key, ChronicleRow.year)
    )
    return [f"{key} {year}: {text}" for key, year, text in rows if key is not None and not repeatable(key)]


def repeatable(key: str) -> bool:
    spec = INCIDENT_KINDS.get(key)
    return spec is not None and spec.repeatable


async def changed_before_birth(session: AsyncSession, since: int) -> list[str]:
    rows = await session.execute(
        select(StateChangeRow.table_name, StateChangeRow.phase, func.count())
        .join(NodeBirthRow, NodeBirthRow.node_id == StateChangeRow.node_id)
        .where(StateChangeRow.epoch > since, StateChangeRow.year.is_not(None), StateChangeRow.year < NodeBirthRow.year)
        .group_by(StateChangeRow.table_name, StateChangeRow.phase)
        .order_by(StateChangeRow.table_name, StateChangeRow.phase)
    )
    return [f"{table} in {phase}: {count}" for table, phase, count in rows]


async def test_a_stirred_cosmos_lives_five_epochs_with_every_chance_certain(database: Database) -> None:
    async with database.write() as session:
        await stir(session, await seed_rich_cosmos(session))
    async with database.write() as session:
        holdings_before = await session.scalar(select(func.count()).select_from(KindHoldingRow))
        cosmos = await CosmosRepository(session).get()
        assert cosmos is not None
        start = cosmos.epoch
        await take_checkpoint(session, start)
    runs = await simulate(database, EPOCHS, rules=eager(Rules()))
    assert [run.epoch for run in runs] == sorted(run.epoch for run in runs) and len(runs) == EPOCHS
    async with database.read() as session:
        empty = [table.__tablename__ for table in LIVED_DIVINE if not await session.scalar(select(func.count()).select_from(table))]
        unmade = [spec.table.__tablename__ for spec in CONCEPTS.values() if not await session.scalar(select(func.count()).select_from(spec.table))]
        holdings_after = await session.scalar(select(func.count()).select_from(KindHoldingRow))
        derived_twins = [spec.table.__tablename__ for spec in CONCEPTS.values() if await twin_derivatives(session, spec)]
        taken = await session.scalars(select(StateCheckpointRow).where(StateCheckpointRow.epoch == start).order_by(StateCheckpointRow.table_name))
        unrebuilt = [checkpoint.table_name for checkpoint in taken if not await checkpoint_still_holds(session, checkpoint)]
        twice_made = await made_twice(session)
        ended_taking = await taken_after_their_end(session)
        unborn = await changed_before_birth(session, start)
        lingering = await kept_after_their_end(session, start + EPOCHS)
        twins = await twin_happenings(session)
        retold = await tales_told_twice(session, start)
        group_sleep = await sleep_customs_of_groups(session, start)
        orphaned_groups = await groups_of_ended_realms(session, max(run.epoch for run in runs))
        retold_moments = await moments_told_twice(session, start)
    work = {step: sum(value for run in runs for key, value in run.tick.stats.counters.items() if key.startswith(f"{step}.")) for step in LIVED_STEPS}
    idle = [step for step, done in work.items() if done <= 0]
    grown = (holdings_after or 0) > (holdings_before or 0)
    found = {
        "empty": empty,
        "unmade": unmade,
        "idle": idle,
        "holdings grew": grown,
        "twin derivatives": derived_twins,
        "past not rebuilt": unrebuilt,
        "made twice": twice_made,
        "taken after their end": ended_taking,
        "changed before birth": unborn,
        "kept after their end": lingering,
        "twin happenings": twins,
        "tales told twice": retold,
        "sleep customs of groups": group_sleep,
        "groups of ended realms": orphaned_groups,
        "moments told twice": retold_moments,
    }
    assert found == {
        "empty": [],
        "unmade": [],
        "idle": [],
        "holdings grew": True,
        "twin derivatives": [],
        "past not rebuilt": [],
        "made twice": [],
        "taken after their end": [],
        "changed before birth": [],
        "kept after their end": [],
        "twin happenings": [],
        "tales told twice": [],
        "sleep customs of groups": 0,
        "groups of ended realms": [],
        "moments told twice": [],
    }
