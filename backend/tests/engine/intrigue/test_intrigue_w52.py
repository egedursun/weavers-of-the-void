from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.belonging import FugitiveRow
from aerona.db.tables.intrigue import BeliefRow, IdentityRow, SecretRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.domain.enums.belonging import FugitiveKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.intrigue import FavourOrigin, HookDemand, HookSource, HookStrength, IdentityReason, IntrigueSecret
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.enums.society import SocialClass
from aerona.domain.models.entity_stats import FactionStats, PolityStats
from aerona.engine.belonging.fugitives_w52 import take_flight
from aerona.engine.intrigue.favours import owe, use_hook
from aerona.engine.intrigue.identities import assume
from aerona.engine.intrigue.secrets import expose, grant_hook
from aerona.engine.intrigue.sources import SourceTally, backfill_power_secrets, hidden_lives, neighbours_seen
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement, tuned_rules

BOUND_MANY = 12


async def test_a_silence_demand_wears_a_strong_hook_and_a_favour_for_shelter_is_weighed(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "intrigue", rules=tuned_rules(hooks={"silence_cost": 100}, favours={"hospitality_weight": 50}))
    town = await settlement(session, "Courthold", world, world.regions[0])
    holder = await mortal(session, "Merchant", world, town.id)
    witness = await mortal(session, "Witness", world, town.id)
    hook = await grant_hook(ctx, holder.id, witness.id, HookSource.SECRET, strong=True)
    assert hook is not None
    await use_hook(ctx, hook, HookDemand.SILENCE)
    assert hook.strength is HookStrength.WEAK and hook.last_demand is HookDemand.SILENCE
    favour = await owe(ctx, witness.id, town.id, FavourOrigin.HOSPITALITY, 40)
    assert favour is not None and favour.magnitude == 20


async def test_a_revealed_hidden_power_unmasks_its_holder(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "intrigue")
    town = await settlement(session, "Maskhold", world, world.regions[0])
    gifted = await mortal(session, "Gifted", world, town.id)
    mask = await assume(ctx, gifted, IdentityReason.HIDDEN_POWER, "Nobody", community_id=town.id)
    assert mask is not None
    secret = await session.scalar(select(SecretRow).where(SecretRow.holder_node_id == gifted.id, SecretRow.kind == IntrigueSecret.HIDDEN_POWER))
    assert secret is not None
    assert await expose(ctx, secret)
    assert mask.exposed_epoch == ctx.epoch


async def test_the_fixup_gives_every_hidden_power_its_secret_once(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "intrigue")
    gifted = await mortal(session, "Gifted", world, world.regions[0].id)
    session.add(IdentityRow(mortal_node_id=gifted.id, false_name="Nobody", reason=IdentityReason.HIDDEN_POWER, exposure=0, since_epoch=1, locked=[]))
    await session.flush()
    assert await backfill_power_secrets(ctx) == 1
    assert await backfill_power_secrets(ctx) == 0


async def test_a_fugitive_at_large_may_live_under_a_false_name_and_a_caught_one_does_not(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "intrigue", rules=tuned_rules(intrigue={"exile_mask_pct": 100}))
    runner = await mortal(session, "Runner", world, world.regions[0].id)
    taken = await mortal(session, "Taken", world, world.regions[0].id)
    session.add(FugitiveRow(mortal_entity_id=runner.id, kind=FugitiveKind.RUNAWAY, fled_epoch=1, locked=[]))
    session.add(FugitiveRow(mortal_entity_id=taken.id, kind=FugitiveKind.DESERTER, fled_epoch=1, caught_epoch=2, locked=[]))
    await session.flush()
    hiding = {mortal_id for mortal_id, reason, _cover, _home in await hidden_lives(ctx) if reason is IdentityReason.FUGITIVE}
    assert runner.id in hiding and taken.id not in hiding


async def test_towns_watch_their_neighbours_and_no_faction_watches_or_is_watched(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "watch")
    here = await settlement(session, "Watchford", world, world.regions[0], population=900, prosperity=40)
    there = await settlement(session, "Seenford", world, world.regions[0], population=700, prosperity=60)
    band = await entity(session, "Quiet Band", EntityType.FACTION, FactionStats(wealth=70), world_id=world.world.id, location_id=here.id)
    await neighbours_seen(ctx, await RegionAtlas.load(session), SourceTally())
    rows = list(await session.scalars(select(BeliefRow)))
    assert any(row.holder_node_id == here.id and row.subject_node_id == there.id for row in rows)
    assert not any(band.id in (row.holder_node_id, row.subject_node_id) for row in rows)


async def test_many_of_those_bound_in_a_realm_run_away_within_an_epoch_of_fifty_years(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "flight")
    town = await settlement(session, "Boundford", world, world.regions[0])
    crown = await entity(session, "Crown of Boundford", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(PolityMemberRow(polity_entity_id=crown.id, member_entity_id=town.id))
    rule_of = next(iter(DecisionRule))
    session.add(PolityProfileRow(polity_entity_id=crown.id, government=next(iter(GovernmentKind)), decision_rule=rule_of, capital_entity_id=town.id))
    for index in range(BOUND_MANY):
        bound = await mortal(session, f"Bound {index}", world, town.id)
        bound.social_class = SocialClass.SERF_OR_SLAVE
    await session.flush()
    assert await take_flight(ctx) * 5 >= BOUND_MANY
