from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.commerce import SupplyTierRow
from aerona.db.tables.competition import CartelRow, MarketStructureRow, PriceWarRow
from aerona.db.tables.economy import ProductionRunRow, WorkshopRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.governance import InsolvencyCaseRow, OrgMergerRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.orders import EconomicOrderRow
from aerona.db.tables.polity import PolityMemberRow
from aerona.domain.enums.commerce import SupplyTier
from aerona.domain.enums.competition import EntryBarrier, MarketForm, PriceWarOutcome
from aerona.domain.enums.economy import CommodityKind, WorkshopKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.governance import MergerKind, MergerStage
from aerona.domain.enums.orders import AllocationMode
from aerona.domain.enums.polity import LawKind
from aerona.domain.models.entity_stats import FactionStats, PolityStats
from aerona.engine.competition.cartels import tend_cartel, tend_cartels
from aerona.engine.competition.law import break_monopoly, merger_barred
from aerona.engine.competition.pricing import market_factors
from aerona.engine.competition.structure import survey_market, survey_markets
from aerona.engine.competition.wars import maybe_start, start_war, tend_war
from aerona.engine.context import TickContext
from aerona.engine.governance.insolvency import InsolvencyTally
from aerona.engine.governance.mergers import open_bid
from aerona.engine.polity.laws import enact
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.stats import set_stats
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules

GRAIN = CommodityKind.GRAIN


async def seller(
    session: AsyncSession, world: CoreWorld, name: str, home: EntityRow, *, wealth: int = 60, kind: FactionKind = FactionKind.MERCHANT_GUILD
) -> EntityRow:
    org = await entity(session, name, EntityType.FACTION, FactionStats(strength=30, wealth=wealth, sway=20), world_id=world.world.id, location_id=home.id)
    session.add(FactionProfileRow(faction_entity_id=org.id, kind=kind, home_entity_id=home.id, treasury=0, influence_over={}, cohort_share={}, locked=[]))
    await session.flush()
    return org


async def tier(session: AsyncSession, market: EntityRow, holder: EntityRow, share: int) -> None:
    session.add(SupplyTierRow(market_entity_id=market.id, commodity=GRAIN, tier=SupplyTier.WHOLESALE, holder_node_id=holder.id, share=share, locked=[]))
    await session.flush()


async def market_with_sellers(session: AsyncSession, world: CoreWorld, *shares: int) -> tuple[EntityRow, list[EntityRow]]:
    market = await settlement(session, "Graincross", world, world.regions[0], population=4000)
    sellers = [await seller(session, world, f"House {index}", market) for index, _share in enumerate(shares)]
    for org, share in zip(sellers, shares, strict=True):
        await tier(session, market, org, share)
    return market, sellers


async def test_a_guild_monopoly_is_a_single_seller_behind_its_guild_right_and_raises_prices(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market = await settlement(session, "Guildhold", world, world.regions[0], population=4000)
    guild = await seller(session, world, "The Grain Guild", market)
    profile = await session.get(FactionProfileRow, guild.id)
    assert profile is not None
    profile.monopoly = GRAIN.value
    row = await survey_market(ctx, market, GRAIN)
    assert row.form is MarketForm.ONE_SELLER and row.concentration == 100 and row.sellers == {str(guild.id): 100}
    assert row.barriers.get(EntryBarrier.GUILD_RIGHT.value) == ctx.rules.competition.guild_right_barrier
    assert (await market_factors(ctx, market.id))[GRAIN] > 1


async def test_few_sellers_form_a_compact_that_raises_prices_decays_and_is_exposed_under_a_ban(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "cartel", tuned_rules(competition={"cartel_form_chance_pct": 100, "cartel_discipline_decay": 10}))
    market, sellers = await market_with_sellers(session, world, 60, 40)
    row = await survey_market(ctx, market, GRAIN)
    assert row.form is MarketForm.FEW_SELLERS
    before = (await market_factors(ctx, market.id))[GRAIN]
    counts = await tend_cartels(ctx, [row])
    cartel = await session.scalar(select(CartelRow))
    assert counts["formed"] == 1 and cartel is not None and set(cartel.members) == {org.id for org in sellers}
    assert (await market_factors(ctx, market.id))[GRAIN] > before
    await enact(ctx, market, LawKind.COMPETITION_LAW, {"cartel_ban": 100})
    cartel.secrecy = 0
    assert await tend_cartel(ctx, cartel) == "exposed"
    assert cartel.exposed and cartel.broken_epoch == ctx.epoch


async def test_no_compact_is_formed_with_a_seller_that_has_ended(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "ended_cartel", tuned_rules(competition={"cartel_form_chance_pct": 100}))
    market, sellers = await market_with_sellers(session, world, 60, 40)
    row = await survey_market(ctx, market, GRAIN)
    sellers[0].status, sellers[0].end_epoch = EntityStatus.DEAD, ctx.epoch
    await tend_cartels(ctx, [row])
    assert await session.scalar(select(CartelRow)) is None


async def test_a_compact_breaks_when_its_discipline_falls_under_the_gain_of_cheating(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "cheat", tuned_rules(competition={"cartel_form_chance_pct": 100, "cheat_gain_threshold": 65}))
    market, _sellers = await market_with_sellers(session, world, 55, 45)
    row = await survey_market(ctx, market, GRAIN)
    await tend_cartels(ctx, [row])
    cartel = await session.scalar(select(CartelRow))
    assert cartel is not None
    assert await tend_cartel(ctx, cartel) == "broken"


async def test_a_compact_a_god_left_with_no_members_breaks_without_stopping_the_epoch(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "empty_compact")
    cartel = CartelRow(name="Empty compact", members=[], markets=[], commodity=GRAIN, locked=[])
    session.add(cartel)
    await session.flush()
    assert await tend_cartel(ctx, cartel) == "broken"
    assert cartel.broken_epoch == ctx.epoch


async def test_a_price_war_is_won_by_the_deeper_purse_and_the_beaten_go_before_the_court(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market, (strong, weak) = await market_with_sellers(session, world, 60, 40)
    set_stats(strong, wealth=100)
    set_stats(weak, wealth=0)
    await survey_market(ctx, market, GRAIN)
    war = await start_war(ctx, strong.id, market.id, GRAIN, cut=30, targets=[weak.id])
    tally = InsolvencyTally()
    assert await tend_war(ctx, war, tally) == "won"
    assert war.outcome is PriceWarOutcome.WON and tally.filed == 1
    assert await session.scalar(select(InsolvencyCaseRow.id).where(InsolvencyCaseRow.debtor_node_id == weak.id)) is not None
    holders = set(await session.scalars(select(SupplyTierRow.holder_node_id).where(SupplyTierRow.market_entity_id == market.id)))
    assert holders == {strong.id}
    assert (await session.scalar(select(PriceWarRow))) is war


async def test_the_law_reviews_a_merger_of_two_sellers_of_one_market_and_bars_it(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market, (first, second) = await market_with_sellers(session, world, 55, 45)
    await survey_market(ctx, market, GRAIN)
    merger = await open_bid(ctx, first.id, second, MergerKind.MERGER, 10)
    assert await merger_barred(ctx, merger) is None
    await enact(ctx, market, LawKind.COMPETITION_LAW, {"merger_review": 60})
    assert await merger_barred(ctx, merger) is not None
    assert merger.stage is MergerStage.BID and await session.get(OrgMergerRow, merger.id) is merger


async def test_the_law_breaks_a_single_seller_in_two(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "break", tuned_rules())
    market = await settlement(session, "Onehold", world, world.regions[0], population=4000)
    guild = await seller(session, world, "The Only House", market)
    profile = await session.get(FactionProfileRow, guild.id)
    assert profile is not None
    profile.monopoly, profile.treasury = GRAIN.value, 1000
    row = await survey_market(ctx, market, GRAIN)
    await enact(ctx, market, LawKind.COMPETITION_LAW, {"monopoly_break": 100})
    child = await break_monopoly(ctx, row)
    assert child is not None and profile.monopoly is None
    offshoot = await session.get(FactionProfileRow, child.id)
    assert offshoot is not None and offshoot.treasury == 500


async def test_a_state_that_commands_its_grain_is_the_one_buyer_and_lowers_its_price(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market, _sellers = await market_with_sellers(session, world, 10, 10)
    realm = await entity(session, "The Grain Realm", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(PolityMemberRow(polity_entity_id=realm.id, member_entity_id=market.id))
    session.add(EconomicOrderRow(polity_entity_id=realm.id, sector=GRAIN, allocation=AllocationMode.COMMAND, locked=[]))
    await session.flush()
    row = await survey_market(ctx, market, GRAIN)
    assert row.form is MarketForm.ONE_BUYER


async def test_a_barrier_fades_once_what_raised_it_is_gone_and_its_fall_is_told(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "fall", tuned_rules(competition={"barrier_decay_per_epoch": 100}))
    market = await settlement(session, "Fallhold", world, world.regions[0], population=4000)
    guild = await seller(session, world, "The Fading Guild", market)
    profile = await session.get(FactionProfileRow, guild.id)
    assert profile is not None
    profile.monopoly = GRAIN.value
    row = await survey_market(ctx, market, GRAIN)
    assert EntryBarrier.GUILD_RIGHT.value in row.barriers
    profile.monopoly = None
    await tier(session, market, guild, 50)
    await survey_market(ctx, market, GRAIN)
    assert EntryBarrier.GUILD_RIGHT.value not in row.barriers
    assert await session.scalar(select(IncidentRow.id).where(IncidentRow.kind == "market.barrier_fell")) is not None
    assert await session.scalar(select(MarketStructureRow.id)) == row.id


async def test_the_owners_of_a_towns_workshops_are_the_sellers_of_what_they_make(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market = await settlement(session, "Forgeholm", world, world.regions[0], population=4000)
    first = await seller(session, world, "The Anvil House", market)
    second = await seller(session, world, "The Hammer House", market)
    for owner, kind, level in ((first, WorkshopKind.TANNERY, 3), (second, WorkshopKind.WEAVERY, 2), (market, WorkshopKind.FORGE, 1)):
        session.add(WorkshopRow(community_entity_id=market.id, kind=kind, level=level, built_epoch=0, owner_node_id=owner.id))
    await session.flush()
    assert await survey_markets(ctx) == 1
    row = await session.scalar(select(MarketStructureRow).where(MarketStructureRow.market_entity_id == market.id))
    assert row is not None and row.commodity is CommodityKind.CLOTH
    assert set(row.sellers) == {str(first.id), str(second.id)} and row.sellers[str(first.id)] > row.sellers[str(second.id)]


async def test_a_town_that_makes_the_good_itself_keeps_a_share_beside_its_one_named_seller(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market, (house,) = await market_with_sellers(session, world, 100)
    alone = await survey_market(ctx, market, GRAIN)
    assert alone.form is MarketForm.ONE_SELLER
    session.add(ProductionRunRow(epoch=ctx.epoch, community_entity_id=market.id, step="farm", output=GRAIN, quantity=40, quality=50))
    await session.flush()
    shared = await survey_market(ctx, market, GRAIN)
    assert shared.small_sellers_pct == ctx.rules.competition.small_sellers_pct
    assert shared.sellers == {str(house.id): 100 - ctx.rules.competition.small_sellers_pct}
    assert shared.form is not MarketForm.ONE_SELLER


async def test_the_leading_sellers_of_one_good_in_two_markets_form_a_compact_across_them(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "cartel_across", tuned_rules(competition={"cartel_form_chance_pct": 100}))
    rows = []
    for name in ("Northcross", "Southcross"):
        market = await settlement(session, name, world, world.regions[0], population=4000)
        await tier(session, market, await seller(session, world, f"House of {name}", market), 100)
        rows.append(await survey_market(ctx, market, GRAIN))
    assert all(row.form is MarketForm.ONE_SELLER for row in rows)
    counts = await tend_cartels(ctx, rows)
    cartel = await session.scalar(select(CartelRow))
    assert counts["formed"] == 1 and cartel is not None and sorted(cartel.markets) == sorted(row.market_entity_id for row in rows)


async def test_a_leading_seller_without_a_named_rival_wages_a_price_war_on_the_small_sellers(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "war_on_small", tuned_rules(competition={"price_war_chance_pct": 100}))
    market = await settlement(session, "Smallcross", world, world.regions[0], population=4000)
    leader = await seller(session, world, "House Lead", market, wealth=100)
    await tier(session, market, leader, 60)
    await tier(session, market, market, 40)
    row = await survey_market(ctx, market, GRAIN)
    assert row.form is MarketForm.FEW_SELLERS and row.small_sellers_pct > 0
    war = await maybe_start(ctx, row)
    assert war is not None and war.aggressor_node_id == leader.id and war.targets == []
    before = row.small_sellers_pct
    await tend_war(ctx, war, InsolvencyTally())
    assert row.small_sellers_pct < before


async def test_a_seller_that_has_ended_wages_no_price_war(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "war_of_the_gone", tuned_rules(competition={"price_war_chance_pct": 100}))
    market = await settlement(session, "Emptycross", world, world.regions[0], population=4000)
    leader = await seller(session, world, "House Gone", market, wealth=100)
    await tier(session, market, leader, 60)
    await tier(session, market, market, 40)
    row = await survey_market(ctx, market, GRAIN)
    row.sellers = {str(leader.id): 60}
    leader.status, leader.end_epoch = EntityStatus.DESTROYED, ctx.epoch
    await session.flush()
    assert await maybe_start(ctx, row) is None


async def test_an_ended_seller_no_longer_holds_a_share_of_its_market(ctx: TickContext, session: AsyncSession, world: CoreWorld) -> None:
    market, sellers = await market_with_sellers(session, world, 50, 50)
    sellers[1].status, sellers[1].end_epoch = EntityStatus.DESTROYED, ctx.epoch
    await session.flush()
    row = await survey_market(ctx, market, GRAIN)
    assert str(sellers[1].id) not in (row.sellers or {}) and str(sellers[0].id) in (row.sellers or {})
