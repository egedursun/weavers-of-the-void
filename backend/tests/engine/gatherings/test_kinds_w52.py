from aerona.catalog.gatherings import GATHERING_COLLECTIONS
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.gatherings import GatheringRow
from aerona.domain.enums.gathering import CollectionKind, CollectionRole, GatheringKind
from aerona.engine.gatherings.hold import Holding, collection_role

RAISER = 1
RAISED = 2


def test_thirty_six_gathering_kinds_with_commemoration_and_muster() -> None:
    assert len(GatheringKind) == 38
    assert GATHERING_COLLECTIONS[GatheringKind.MUSTER] is CollectionKind.CEREMONY
    assert set(GATHERING_COLLECTIONS) == set(GatheringKind)


def test_the_raiser_of_a_muster_leads_it_and_the_raised_are_its_members() -> None:
    muster = Holding(GatheringRow(kind=GatheringKind.MUSTER, host_node_id=RAISER), EntityRow(id=RAISER), attendees=[RAISER, RAISED])
    assert (collection_role(muster, RAISER), collection_role(muster, RAISED)) == (CollectionRole.LEADER, CollectionRole.MEMBER)
