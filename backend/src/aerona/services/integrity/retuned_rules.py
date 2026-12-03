from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from aerona.db.repositories.cosmos import CosmosRepository

RETUNED: Mapping[tuple[str, str], tuple[float, float]] = {
    ("punitive_remaking", "cruel_mercy"): (-10.0, 30.0),
    ("magical_orders", "violation_pct"): (10.0, 40.0),
    ("powers", "gestalt_members"): (5.0, 3.0),
    ("movements", "enact_at"): (50.0, 40.0),
    ("world_cycles", "ice_freeze"): (4.0, 1.0),
    ("world_cycles", "ice_melt"): (4.0, 1.0),
    ("mobility", "manumission_chance"): (10.0, 50.0),
    ("mobility", "manumission_pct"): (10.0, 20.0),
    ("mass_weapons", "readiness_step"): (20.0, 100.0),
    ("concealment", "accident_breach"): (2.0, 40.0),
    ("space_weather", "flare_base_pct"): (5.0, 15.0),
    ("terraforming", "polity_chance"): (5.0, 25.0),
    ("terraforming", "polity_tier"): (1.0, 0.0),
    ("cosmic_horror", "horror_event_divisor"): (250.0, 100.0),
    ("outer_beings", "bargain_pct"): (40.0, 10.0),
    ("outer_bargains", "tempt_pct"): (10.0, 40.0),
    ("nomadism", "confederation_min"): (3.0, 2.0),
    ("putting_out", "found_chance"): (10.0, 50.0),
    ("putting_out", "chain_chance"): (30.0, 60.0),
    ("communication", "censor_wish_at"): (-30.0, -5.0),
    ("enactment", "progress_pct"): (60.0, 20.0),
    ("fugitives", "runaway_flee_pct"): (3.0, 30.0),
    ("fugitives", "deserter_flee_pct"): (5.0, 30.0),
    ("fugitives", "heretic_flee_pct"): (5.0, 30.0),
    ("fugitives", "escaped_captive_flee_pct"): (10.0, 35.0),
    ("fugitives", "debtor_flee_pct"): (5.0, 25.0),
    ("competition", "cartel_form_chance_pct"): (10.0, 50.0),
    ("competition", "price_war_chance_pct"): (5.0, 40.0),
    ("demography", "endemic_baseline"): (45.0, 30.0),
    ("culture_drift", "seed_jitter"): (6.0, 30.0),
    ("districts", "spymaster_tier"): (3.0, 2.0),
    ("espionage", "polity_spy_chance"): (15.0, 60.0),
    ("occupation", "measure_chance_pct"): (30.0, 100.0),
    ("rites", "invention_chance"): (15.0, 60.0),
    ("star_life", "cult_chance"): (2.0, 10.0),
    ("transform", "star_god_epochs"): (10.0, 4.0),
    ("interworld", "campaign_chance_pct"): (10.0, 50.0),
    ("pantheon_life", "merge_pct"): (10.0, 40.0),
    ("foreign_gods", "avatar_pct"): (10.0, 40.0),
    ("foreign_gods", "creature_pct"): (10.0, 40.0),
    ("beyond", "fate_expedition_chance"): (8.0, 50.0),
    ("transform", "local_god_epochs"): (6.0, 3.0),
    ("crime", "punishment_chance"): (20.0, 100.0),
    ("economic_orders", "demand_chance_pct"): (10.0, 60.0),
    ("mole_hunts", "hunt_pct"): (15.0, 90.0),
    ("tech_graph", "adopt_chance"): (30.0, 100.0),
    ("research_depth", "unfocused_pct"): (25.0, 50.0),
    ("knowledge", "deepen_fields"): (3.0, 6.0),
    ("research_depth", "origin_trade"): (2.0, 1.0),
    ("mass_weapons", "seek_chance_pct"): (5.0, 25.0),
    ("securities", "exchange_chance_pct"): (10.0, 35.0),
    ("art_movements", "found_artists"): (3.0, 2.0),
    ("art_movements", "found_chance"): (10.0, 50.0),
    ("sympathy", "take_chance"): (10.0, 50.0),
    ("powered_society", "law_adopt_chance"): (10.0, 60.0),
    ("powers", "use_chance"): (30.0, 80.0),
    ("totems", "chance"): (5.0, 40.0),
    ("constructs", "make_chance"): (5.0, 40.0),
    ("constructs", "will_chance"): (10.0, 40.0),
    ("company_power", "influence_per_holding"): (3.0, 15.0),
    ("art_movements", "maker_work_pct"): (25.0, 80.0),
    ("world_engine", "sorcerer_act_chance"): (30.0, 90.0),
    ("apocalypse", "restless_cap"): (6.0, 5.0),
    ("survey", "colony_level"): (3.0, 4.0),
    ("survey", "conquest_level"): (4.0, 5.0),
    ("events", "plague_peak_death_pct"): (25.0, 15.0),
    ("logistics", "forage_scar"): (6.0, 25.0),
    ("siege", "flood_field_harm"): (15.0, 40.0),
    ("aging", "hazard_base_pct"): (25.0, 12.0),
    ("gifts", "occasion_value"): (10.0, 40.0),
    ("reciprocity", "courtesy_value"): (10.0, 40.0),
    ("powers", "emerge_chance"): (8.0, 40.0),
    ("powers", "settle_chance"): (20.0, 50.0),
    ("needs", "belonging_base"): (30.0, 40.0),
    ("needs", "purpose_base"): (25.0, 40.0),
    ("needs_depth", "family_base"): (20.0, 40.0),
    ("needs_depth", "friends_base"): (20.0, 40.0),
    ("needs_depth", "romance_alone"): (30.0, 40.0),
    ("needs_depth", "learning_base"): (20.0, 40.0),
    ("needs_depth", "creating_base"): (15.0, 40.0),
    ("needs_depth", "beauty_base"): (20.0, 40.0),
    ("needs_depth", "adventure_base"): (20.0, 40.0),
    ("needs_wider", "stimulation_base"): (30.0, 40.0),
    ("purity", "culture_from"): (30.0, 15.0),
    ("beasts", "promotion_chance"): (5.0, 20.0),
    ("cure_research", "per_scholar"): (3.0, 20.0),
    ("cure_research", "specimen"): (4.0, 20.0),
    ("heroquests", "chance_pct"): (3.0, 25.0),
    ("flora", "gather_pct"): (25.0, 50.0),
    ("flora", "cultivate_pct"): (10.0, 40.0),
    ("epidemiology", "common_host_pct"): (30.0, 70.0),
    ("research", "progress_pct"): (100.0, 200.0),
    ("discovery", "great_threshold"): (60.0, 25.0),
    ("campaigns", "mobilization"): (1.0, 0.0),
    ("refining", "design_pct"): (10.0, 30.0),
    ("refining", "design_skill"): (50.0, 40.0),
    ("skills", "work_xp"): (30.0, 45.0),
    ("skills", "speak_xp"): (6.0, 40.0),
    ("life_classes", "air_pct"): (40.0, 30.0),
    ("kinship", "community_marriage_chance"): (1.0, 8.0),
    ("kinship", "folk_spouse_pct"): (50.0, 80.0),
    ("flora", "spread_pct"): (10.0, 60.0),
    ("world_engine", "birth_chance"): (30.0, 80.0),
    ("theories", "anomaly_pct"): (20.0, 60.0),
    ("theories", "anomaly_window_years"): (50.0, 150.0),
    ("war_aims", "aims_per_side"): (2.0, 3.0),
    ("war_aims", "battle_score"): (10.0, 25.0),
    ("deep_world", "native_species_chance"): (25.0, 50.0),
    ("rites", "spellcraft_xp"): (600.0, 1000.0),
    ("symbionts", "partner_chance"): (10.0, 50.0),
}

EARLIER: Mapping[tuple[str, str], tuple[float, ...]] = {
    ("punitive_remaking", "cruel_mercy"): (-20.0,),
    ("terraforming", "polity_tier"): (4.0,),
    ("outer_beings", "bargain_pct"): (5.0,),
    ("rites", "invention_chance"): (5.0,),
    ("putting_out", "chain_chance"): (5.0,),
    ("rites", "spellcraft_xp"): (4.0,),
}


async def move_retuned_rules(session: AsyncSession) -> int:
    cosmos = await CosmosRepository(session).get()
    if cosmos is None or not cosmos.rules_snapshot:
        return 0
    moved = 0
    for (namespace, name), (before, after) in RETUNED.items():
        values = cosmos.rules_snapshot.get(namespace)
        if values is not None and name in values and float(values[name]) in (before, *EARLIER.get((namespace, name), ())):
            values[name] = after
            moved += 1
    if moved:
        flag_modified(cosmos, "rules_snapshot")
        await session.flush()
    return moved
