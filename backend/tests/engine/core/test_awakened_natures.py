from sqlalchemy.ext.asyncio import AsyncSession

from aerona.agents.awakening import awaken_one
from aerona.domain.enums.demography import NaturalTrait
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.economy import CommodityKind
from aerona.domain.enums.society import CreatureTrait, KnowledgeBranch
from aerona.engine.demography.peoples import kin_of
from aerona.prompts.schemas.genesis import (
    AwakenedKnowledge,
    AwakenedLanguage,
    AwakenedPeople,
    AwakenedPeopleRecord,
    AwakenedRecord,
    AwakenedResource,
    AwakenedSettlement,
)
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld


def record(name: str) -> dict[str, str]:
    return {"name": name, "subtype": "first", "description": "One. Two. Three.", "image_prompt": "plain"}


async def test_a_people_awakened_with_a_nature_bears_it_into_its_biology(session: AsyncSession, world: CoreWorld) -> None:
    item = AwakenedPeople(
        region_id=world.regions[0].id,
        people=AwakenedPeopleRecord(**record("Onemind"), population=500, martiality=30, craft=30, magic=30, natures=[CreatureTrait.HIVE_MIND]),
        language=AwakenedLanguage(**record("Onemind Speech"), words=[]),
        settlement=AwakenedSettlement(**record("Onemind Hold"), population=300),
        resource=AwakenedResource(**record("Onemind Field"), domain=next(iter(Domain)), commodity=next(iter(CommodityKind))),
        knowledge=AwakenedKnowledge(**record("Onemind Lore"), branch=KnowledgeBranch.AGRICULTURE),
        tradition=AwakenedRecord(**record("Onemind Rite")),
        worshipped_son_id=0,
    )
    made = await awaken_one(session, Rules(), item, {world.regions[0].id: world.regions[0]}, first=world.regions[0], epoch=1)
    people = made[0]
    assert NaturalTrait.HIVE_MINDED in (await kin_of(session, people)).traits
