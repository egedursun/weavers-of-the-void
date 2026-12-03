from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.culture import HolderTechniqueRow
from aerona.db.tables.estates import GuildSecretRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.domain.enums.culture import Technique
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.factions.guilds import GuildTally, keep_secrets
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


async def test_a_guild_that_moved_keeps_one_secret_of_a_craft_its_new_town_also_knows(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Forgemoor", world, world.regions[0])
    guild = await entity(session, "The Forge Guild", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.id)
    profile = FactionProfileRow(faction_entity_id=guild.id, kind=FactionKind.CRAFT_GUILD, home_entity_id=town.id, influence_over={}, locked=[])
    session.add(profile)
    session.add(HolderTechniqueRow(holder_entity_id=town.id, technique=Technique.FORTIFICATION, since_epoch=0))
    session.add(GuildSecretRow(guild_entity_id=guild.id, technique=Technique.FORTIFICATION, since_epoch=0))
    await session.flush()
    ctx = await manual_context(session, "guilds", rules=tuned_rules(guild_ranks={"secret_pct": 100}))
    await keep_secrets(ctx, guild, profile, GuildTally())
    await session.flush()
    kept = await session.scalar(select(func.count()).select_from(GuildSecretRow).where(GuildSecretRow.guild_entity_id == guild.id))
    assert kept == 1
