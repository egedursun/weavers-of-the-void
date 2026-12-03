from dataclasses import dataclass

from aerona.rules.groups import RuleGroup
from aerona.rules.model import Spanned, rule, span

G = RuleGroup.SETTLEMENTS


@dataclass(frozen=True)
class ConstructionRules(Spanned):
    active_per_site: int = rule(2, 1, 50, G, "Most works a settlement keeps under construction at once")
    pressing_weight: int = rule(
        6, 1, 100, G, "Times more likely a settlement begins a work that answers a pressing trouble (crime, war, sickness, homelessness)"
    )
    frontier_weight: int = rule(3, 1, 100, G, "Times more likely a settlement begins a work its newest techniques have just made possible")
    plan_floor_pct: int = rule(
        50, 0, 1000, G, "Weight even a settlement's last want keeps against its first when it chooses what to build, as a share of the wants it has (%)"
    )
    dismantle_yield_pct: int = rule(40, 0, 100, G, "Share of a work's cost its stone and timber give to new building when it is taken apart (%)")
    abandoned_legend_pct: int = rule(10, 0, 100, G, "Chance in an epoch that an unfinished work left standing gathers a legend and its treasure-seekers (%)")
    salvage_pct: int = rule(10, 0, 100, G, "Chance in an epoch that a living town takes apart an unfinished work in it for its stone (%)")
    slots_base: int = rule(6, 0, 1000, G, "Structure slots of a hamlet")
    slots_per_tier: int = rule(6, 0, 1000, G, "Structure slots gained per size tier above hamlet")
    people_per_slot: int = rule(250, 1, 10000000, G, "People per extra structure slot a settlement gains")
    people_per_active_work: int = rule(2000, 1, 10000000, G, "People per extra work a settlement can keep under construction at once")
    cost_minor: int = rule(300, 1, 10000000, G, "Work a minor structure needs per level")
    cost_major: int = rule(900, 1, 10000000, G, "Work a major structure needs per level")
    cost_grand: int = rule(2400, 1, 10000000, G, "Work a grand structure needs per level")
    cost_wonder: int = rule(9000, 1, 100000000, G, "Work a wonder needs")
    level_cost_pct: int = rule(60, 0, 1000, G, "Extra work each level above the first adds (%)")
    worker_output: int = rule(30, 0, 100000, G, "Work one builder adds in an epoch")
    worker_share_pct: int = rule(60, 0, 100, G, "Share of a community's builders who work on structures (%)")
    builder_floor: int = rule(10, 0, 100000, G, "Builders a community can always spare for a work, enough for a hamlet to finish a minor work in an epoch")
    engineering_pct_per_level: int = rule(12, 0, 500, G, "Progress gained per level of architecture (%)")
    architect_pct_per_level: int = rule(8, 0, 500, G, "Progress gained per level of the architect's engineering (%)")
    materials_per_100_work: int = rule(15, 0, 10000, G, "Building materials one hundred work consumes")
    funds_per_100_work: int = rule(8, 0, 10000, G, "Treasury one hundred work consumes")
    funds_buy_materials: int = rule(2, 0, 1000, G, "Treasury that buys one missing unit of building material")
    unpaid_work_pct: int = rule(
        40,
        0,
        100,
        G,
        "Share of the work a community's own people still give to a work it cannot pay wages or buy materials for, hauling what the land gives as unpaid communal labour (%)",
    )
    stall_years: int = span(10, 1, 25000, G, "Years without progress before a work is abandoned")
    wonder_stall_years: int = span(50, 1, 25000, G, "Years without progress before a wonder is abandoned")
    generation_years: int = span(25, 1, 25000, G, "Years that make a generation of builders")
    legend_scale: int = rule(1, 0, 3, G, "Smallest scale whose abandoned shell leaves a legend (0 minor, 1 major, 2 grand, 3 wonder)")
    commission_essence: int = rule(15, 0, 100000, G, "Essence a son spends to set mortals building a work in their name")
    finish_cost: int = rule(30, 0, 100000, G, "Essence the Creator spends to finish a work at once")
    splendor_value_pct: int = rule(20, 0, 500, G, "Splendour from the worth of its material (%)")
    splendor_architect_per_level: int = rule(3, 0, 50, G, "Splendour per level of the architect's engineering")
    aesthetic_fit: int = rule(10, 0, 100, G, "Splendour when the style suits the people who look at it")
    aesthetic_clash: int = rule(6, 0, 100, G, "Splendour lost when the style is foreign to the people who look at it")
    style_match_gap: int = rule(15, 0, 100, G, "Average gap across the style axes within which a work's style suits the people who look at it")
    durability_hardness_pct: int = rule(35, 0, 500, G, "Durability from its material's hardness (%)")
    durability_toughness_pct: int = rule(30, 0, 500, G, "Durability from its material's toughness (%)")
    durability_decay_pct: int = rule(25, 0, 500, G, "Durability lost to its material's decay (%)")
    fire_organic: int = rule(15, 0, 100, G, "Fire resistance of wood, bone and other organic material")
    fire_stone: int = rule(85, 0, 100, G, "Fire resistance of stone")
    fire_metal: int = rule(70, 0, 100, G, "Fire resistance of metal")
    fire_precious: int = rule(45, 0, 100, G, "Fire resistance of precious material")
    fire_exotic: int = rule(65, 0, 100, G, "Fire resistance of exotic material")
    stone_architecture: int = rule(1, 0, 20, G, "Architecture level at which a community builds in stone")
    need_crime: int = rule(30, 0, 100, G, "Crime that calls for a court")
    need_prison_crime: int = rule(45, 0, 100, G, "Crime that calls for a prison")
    need_unrest: int = rule(35, 0, 100, G, "Unrest that calls for an arena or theatre")
    need_prosperity_monument: int = rule(55, 0, 100, G, "Prosperity at which a community raises a monument")
    need_terraform_harvest: int = rule(60, 0, 200, G, "Harvest of its land below which a settlement that can terraform wants a terraformer (%)")
    need_prosperity_wonder: int = rule(80, 0, 100, G, "Prosperity at which a great city begins a wonder")
    need_literacy: int = rule(40, 0, 100, G, "Literacy below which a town wants a school")
    press_literacy: int = rule(25, 0, 100, G, "Literacy at which a town that writes wants a printing house")
    need_wealth_bank: int = rule(60, 0, 100, G, "Wealth at which a town opens a bank")
    need_class_people: int = rule(40, 0, 10000000, G, "People of a class in a community that call for the works it staffs")
    need_sanitation: int = rule(35, 0, 100, G, "Sanitation below which a town digs aqueducts and sewers")

    @property
    def generation_epochs(self) -> int:
        return self.epochs(self.generation_years)

    @property
    def stall_epochs(self) -> int:
        return self.epochs(self.stall_years)

    @property
    def wonder_stall_epochs(self) -> int:
        return self.epochs(self.wonder_stall_years)


@dataclass(frozen=True)
class UpkeepRules(Spanned):
    coin_minor: int = rule(3, 0, 100000, G, "Treasury a minor structure costs per level each epoch")
    coin_major: int = rule(8, 0, 100000, G, "Treasury a major structure costs per level each epoch")
    coin_grand: int = rule(20, 0, 100000, G, "Treasury a grand structure costs per level each epoch")
    coin_wonder: int = rule(50, 0, 100000, G, "Treasury a wonder costs each epoch")
    goods_minor: int = rule(2, 0, 100000, G, "Upkeep goods a minor structure takes per level each epoch")
    goods_major: int = rule(4, 0, 100000, G, "Upkeep goods a major structure takes per level each epoch")
    goods_grand: int = rule(8, 0, 100000, G, "Upkeep goods a grand structure takes per level each epoch")
    goods_wonder: int = rule(20, 0, 100000, G, "Upkeep goods a wonder takes each epoch")
    unpaid_condition_loss: int = rule(8, 0, 100, G, "Condition a structure loses in an epoch its upkeep goes unpaid")
    repair_step: int = rule(5, 0, 100, G, "Condition a paid-for structure regains each epoch, up to its durability")
    patch_repair_step: int = rule(
        2,
        0,
        100,
        G,
        "Condition a structure regains each epoch when its host keeps it with local labour and materials because its upkeep coin or goods are lacking",
    )
    patch_hands_per_good: int = rule(
        10, 0, 100000, G, "People of its host a structure needs per unit of its upkeep goods to be kept by local labour when coin or goods are lacking"
    )
    lesson_failing_pct: int = rule(
        50,
        0,
        100,
        G,
        "Share of the structures of a design, kept or fallen to ruin, whose same critical section has collapsed before its builders revise that section (%)",
    )
    lesson_structures: int = rule(
        2, 1, 100000, G, "Structures of a design, kept or fallen to ruin, its builders must have seen before they judge a section by its failures"
    )
    lesson_share_step: int = rule(5, 0, 100, G, "Share a revised section gains of its structure when no lasting material is at hand to build it in")
    wear_decay_pct: int = rule(50, 0, 500, G, "Share of its material's decay lost as condition each epoch (%)")
    damaged_below: int = rule(50, 0, 100, G, "Condition below which a structure counts as damaged")
    ruin_neglect_years: int = span(30, 1, 25000, G, "Unpaid years after which an ownerless structure falls to ruin")
    staff_few: int = rule(4, 0, 100000, G, "Staff a lightly manned structure needs per level")
    staff_some: int = rule(15, 0, 100000, G, "Staff a manned structure needs per level")
    staff_many: int = rule(45, 0, 100000, G, "Staff a heavily manned structure needs per level")
    staff_share_pct: int = rule(50, 0, 100, G, "Share of a class's adults that can be drawn into structures (%)")
    quake_toughness_pct: int = rule(60, 0, 100, G, "Earthquake harm a fully tough material turns aside (%)")
    fire_damage: int = rule(35, 0, 100, G, "Condition a great fire takes from a structure with no fire resistance")

    @property
    def ruin_neglect_epochs(self) -> int:
        return self.epochs(self.ruin_neglect_years)


@dataclass(frozen=True)
class StructureFunctionsRules:
    condition_threshold: int = rule(40, 0, 100, G, "Condition below which a structure works only at its condition")
    ley_bonus_pct: int = rule(20, 0, 500, G, "Function an attuned structure gains on a ley line (%)")
    tons_per_level: int = rule(2000, 0, 100000000, G, "Tons a granary or water work holds per level")
    volumes_per_level: int = rule(400, 0, 100000000, G, "Volumes a library holds per level")
    garrison_per_level: int = rule(100, 0, 100000000, G, "Soldiers a defence holds per level")
    beds_per_level: int = rule(40, 0, 100000000, G, "Beds a hospital holds per level")
    berths_per_level: int = rule(200, 0, 100000000, G, "Ships a harbour or shipyard berths per level")
    seats_per_level: int = rule(600, 0, 100000000, G, "Seats an arena, theatre, court or palace holds per level")
    cells_per_level: int = rule(30, 0, 100000000, G, "Cells a prison holds per level")
    worshippers_per_level: int = rule(500, 0, 100000000, G, "Worshippers a temple holds per level")
    pupils_per_level: int = rule(80, 0, 100000000, G, "Pupils a school holds per level")
    stalls_per_level: int = rule(40, 0, 100000000, G, "Stalls a market or bank holds per level")
    hands_per_level: int = rule(40, 0, 100000000, G, "Hands a workplace holds per level")
    loads_per_level: int = rule(1000, 0, 100000000, G, "Loads a warehouse, road or canal carries per level")
    travellers_per_level: int = rule(150, 0, 100000000, G, "Travellers a caravanserai or gate shelters per level")
    temple_piety_pct: int = rule(60, 0, 100, G, "Piety a working temple holds its people at (% of its effect)")
    shrine_piety_pct: int = rule(35, 0, 100, G, "Piety a working shrine holds its people at (% of its effect)")
    monastery_piety_pct: int = rule(45, 0, 100, G, "Piety a working monastery holds its people at (% of its effect)")
    wonder_piety_pct: int = rule(40, 0, 100, G, "Piety a working wonder holds its people at (% of its effect)")
    dedicated_faith: int = rule(2, 0, 100, G, "Piety a working structure adds to its dedicated god's worshippers each epoch")
    anchor_existence: int = rule(3, 0, 100, G, "Existence an anchoring structure gives its god each epoch")
    library_deepen_pct: int = rule(35, 0, 100, G, "Chance a working library deepens a known record in an epoch (% of its effect)")
    monastery_deepen_pct: int = rule(20, 0, 100, G, "Chance a working monastery deepens a known record (% of its effect)")
    academy_deepen_pct: int = rule(55, 0, 100, G, "Chance a working academy deepens a known record (% of its effect)")
    observatory_deepen_pct: int = rule(35, 0, 100, G, "Chance a working observatory deepens astronomy (% of its effect)")
    archive_deepen_pct: int = rule(45, 0, 100, G, "Chance a working cosmic archive deepens a known record (% of its effect)")
    school_literacy_pct: int = rule(55, 0, 100, G, "Literacy a working school lifts its people to (% of its effect)")
    school_literacy_step: int = rule(20, 0, 100, G, "Most literacy a school adds in an epoch")
    school_xp: int = rule(2, 0, 100, G, "Skill practice a school gives each resident scholar in an epoch")
    observatory_eclipse_calm_pct: int = rule(50, 0, 100, G, "Eclipse dread a working observatory takes away (%)")
    observatory_omen_certainty: int = rule(10, 0, 100, G, "Certainty an observatory adds to the prophecies its world reads in the sky")
    hospital_infection_cut_pct: int = rule(40, 0, 100, G, "Wound infection a working hospital prevents (%)")
    hospital_death_cut_pct: int = rule(30, 0, 100, G, "Death from festering wounds a working hospital prevents (%)")
    hospital_healer_xp: int = rule(3, 0, 100, G, "Healing practice a healer gains in a working hospital each epoch")
    wall_defense_per_level: int = rule(10, 0, 100, G, "Defense a working wall gives per level")
    fort_defense: int = rule(12, 0, 100, G, "Defense a working fort gives")
    citadel_defense: int = rule(15, 0, 100, G, "Defense a working citadel gives")
    garrison_militia_pct: int = rule(50, 0, 100, G, "Share of a fort's or citadel's garrison that stands as militia (%)")
    citadel_order: int = rule(8, 0, 100, G, "Order a working citadel keeps")
    watchtower_crime_cut: int = rule(5, 0, 100, G, "Crime a working watchtower prevents")
    palace_legitimacy: int = rule(8, 0, 100, G, "Legitimacy a working palace lends its realm")
    palace_splendor_divisor: int = rule(20, 1, 1000, G, "Splendour per extra point of a palace's legitimacy")
    court_order: int = rule(6, 0, 100, G, "Order a working court keeps")
    court_crime_cut: int = rule(6, 0, 100, G, "Crime a working court prevents")
    prison_order: int = rule(4, 0, 100, G, "Order a working prison keeps")
    prison_crime_cut: int = rule(8, 0, 100, G, "Crime a full working prison prevents")
    prison_cells_per_1000: int = rule(5, 1, 10000, G, "Cells per thousand people that make a prison full")
    market_prosperity_pct: int = rule(50, 0, 100, G, "Prosperity a working market holds its town at (% of its effect)")
    bank_investment: int = rule(20, 0, 100000, G, "Investment a working bank adds per level each epoch")
    caravanserai_capacity: int = rule(150, 0, 100000, G, "Route capacity a working caravanserai adds per level as a waystation")
    mill_output_pct: int = rule(50, 0, 500, G, "Grain refining gained in a working mill (%)")
    forge_output_pct: int = rule(30, 0, 500, G, "Smithing gained in a working forge (%)")
    tannery_output_pct: int = rule(30, 0, 500, G, "Tanning gained in a working tannery (%)")
    mine_output_pct: int = rule(40, 0, 500, G, "Ore gained from a working mine (%)")
    quarry_output_pct: int = rule(40, 0, 500, G, "Stone gained from a working quarry (%)")
    shipyard_output_pct: int = rule(40, 0, 500, G, "Shipbuilding gained in a working shipyard (%)")
    workshop_output_pct: int = rule(20, 0, 500, G, "Craft gained in a working workshop (%)")
    alchemist_output_pct: int = rule(40, 0, 500, G, "Alchemy gained in a working laboratory (%)")
    workshop_wealth_pct: int = rule(40, 0, 100, G, "Wealth a working workshop holds its town at (% of its effect)")
    aqueduct_sanitation: int = rule(15, 0, 100, G, "Sanitation a working aqueduct adds")
    sewer_sanitation: int = rule(15, 0, 100, G, "Sanitation working sewers add")
    road_level_pct: int = rule(100, 0, 500, G, "Road level a working road gives per level (%)")
    dam_flood_cut_pct: int = rule(50, 0, 100, G, "Flood harm a working dam prevents in its land (%)")
    monument_prestige: int = rule(4, 0, 100, G, "Prestige a working monument adds")
    tomb_prestige: int = rule(2, 0, 100, G, "Prestige a working tomb adds")
    theatre_prestige: int = rule(4, 0, 100, G, "Prestige a working theatre adds")
    wonder_prestige: int = rule(20, 0, 100, G, "Prestige a working wonder adds")
    arena_unrest_cut: int = rule(6, 0, 100, G, "Unrest a working arena calms")
    theatre_unrest_cut: int = rule(4, 0, 100, G, "Unrest a working theatre calms")
    arena_duel_chance: int = rule(25, 0, 100, G, "Chance a working arena stages a duel in an epoch (% of its effect)")
    arena_duel_renown: int = rule(5, 0, 1000, G, "Renown a duel's victor gains")
    arena_duel_hp: int = rule(8, 0, 1000, G, "Wounds a duel's loser takes")
    tomb_rite_pct: int = rule(30, 0, 100, G, "Unburied dead a working tomb prevents (%)")
    necropolis_rite_pct: int = rule(50, 0, 100, G, "Unburied dead a working necropolis prevents (%)")
    temple_rite_pct: int = rule(20, 0, 100, G, "Unburied dead a working temple prevents (%)")
    gate_open_pct: int = rule(50, 0, 100, G, "Effect at which a cosmic gate opens ancient gates without blood")
    granary_siege_days: int = rule(30, 0, 10000, G, "Siege days a working granary stores per level")
    archive_preserve_pct: int = rule(50, 0, 100, G, "Effect at which a knowledge house shields its people from a dark age")
    town_hall_order: int = rule(4, 0, 100, G, "Order a working town hall keeps")
    tavern_unrest_cut: int = rule(2, 0, 100, G, "Unrest a working tavern calms")
    orphanage_unrest_cut: int = rule(2, 0, 100, G, "Unrest a working orphanage calms")
    plaza_unrest_cut: int = rule(1, 0, 100, G, "Unrest a working plaza calms")
    training_unrest_cut: int = rule(1, 0, 100, G, "Unrest a working training ground calms")
    training_militia: int = rule(20, 0, 100000, G, "Militia a working training ground drills per level each epoch")
    museum_prestige: int = rule(5, 0, 100, G, "Prestige a working museum adds")
    guildhall_investment: int = rule(10, 0, 100000, G, "Investment a working guildhall adds per level each epoch")
    mint_investment: int = rule(15, 0, 100000, G, "Investment a working mint adds per level each epoch")


@dataclass(frozen=True)
class StructureEffectRules(Spanned):
    step_pct: int = rule(100, 0, 1000, G, "How strongly each level of a building moves what its own effects touch each epoch (%)")
    cap: int = rule(50, 0, 100, G, "Most a town's buildings together move any one thing they touch in an epoch")
    boom_pct: int = rule(55, 0, 100, G, "Chance an epoch of speculation in a town's exchanges and banks ends in gain rather than loss (%)")
    quarantine_memory_years: int = span(50, 1, 5000, G, "Years a land remembers its last epidemic and keeps its quarantine houses tended")
    quarantine_decay: int = rule(10, 0, 100, G, "Condition a quarantine house loses each epoch once its land has forgotten epidemics")

    @property
    def quarantine_memory(self) -> int:
        return self.epochs(self.quarantine_memory_years)
