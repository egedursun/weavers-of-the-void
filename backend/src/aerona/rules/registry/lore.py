from dataclasses import dataclass

from aerona.rules.groups import RuleGroup
from aerona.rules.model import Spanned, rule, span

R = RuleGroup.RELIGION_AND_LANGUAGE
C = RuleGroup.CIVILIZATION
H = RuleGroup.HEROES_AND_MORTALS


@dataclass(frozen=True)
class InterpretersRules(Spanned):
    barrier_floor_pct: int = rule(40, 0, 100, R, "Effect left of an exchange between peoples who share no words (%)")
    interpreter_skill: int = rule(40, 0, 100, R, "Language skill of a mortal who interprets between tongues")
    misread_chance: int = rule(10, 0, 100, R, "A treaty clause is misread between strangers to each other's tongue (%)")
    army_cohesion_pct: int = rule(15, 0, 100, R, "Cohesion lost by an army of many tongues (%)")
    assimilation_pct: int = rule(50, 0, 100, R, "Assimilation left between peoples who share no words (%)")
    shared_lexicon_pct: int = rule(60, 0, 100, R, "Weight of a shared lexicon in intelligibility (%)")
    phonology_pct: int = rule(20, 0, 100, R, "Intelligibility a shared sound system adds to tongues that already share words")
    misread_breach_chance: int = rule(25, 0, 100, R, "Chance each epoch that the party wronged by a misread treaty clause counts it a breach (%)")
    fault_base_pct: int = rule(10, 0, 100, R, "Chance that an interpretation errs before the distance between its tongues is counted (%)")
    fault_per_distance_pct: int = rule(20, 0, 100, R, "Further chance of error at the greatest distance between two tongues (%)")
    slant_loyalty_threshold: int = rule(60, 0, 100, R, "Regard for one side at which an interpreter slants what is said toward it")
    fault_found_pct: int = rule(15, 0, 100, R, "Chance in an epoch that an error in an interpretation comes to light (%)")
    found_grievance: int = rule(10, 0, 100, R, "Regard the wronged side loses for the other when an error comes to light")
    remeasure_years: int = span(25, 0, 2500, R, "Years between new measures of how well two tongues understand each other (0 never)")

    @property
    def remeasure_epochs(self) -> int:
        return self.epochs(self.remeasure_years)


@dataclass(frozen=True)
class PrestigeRules:
    power_pct: int = rule(40, 0, 100, R, "Weight of the speakers' realm power in a language's prestige (%)")
    literature: int = rule(3, 0, 100, R, "Prestige each work of literature lends its language")
    sacred: int = rule(15, 0, 100, R, "Prestige of a sacred or liturgical language")
    revival: int = rule(10, 0, 100, R, "Prestige a language brought back from death holds while it lives again")
    lingua_franca: int = rule(60, 0, 100, R, "Prestige at which a language becomes the lingua franca of the trade roads")
    second_language_gain: int = rule(5, 0, 100, R, "Share of a trading people that learns the lingua franca each epoch (%)")
    conquered_pct: int = rule(50, 0, 200, R, "Weight of the conquered people's literature against the conquerors' prestige (%)")
    standardisation_gain: int = rule(4, 0, 100, R, "Standardisation a school of grammar adds each epoch")
    drift: int = rule(5, 0, 100, R, "Most prestige a language gains or loses in an epoch")
    standard_literacy_pct: int = rule(50, 0, 300, R, "Literacy growth a fully standardised tongue adds (%)")
    standard_distortion_pct: int = rule(50, 0, 100, R, "Legend distortion a fully standardised written tongue holds back (%)")


@dataclass(frozen=True)
class ScriptRules:
    alphabet_pct: int = rule(130, 0, 300, C, "Literacy growth with an alphabet (%)")
    syllabary_pct: int = rule(100, 0, 300, C, "Literacy growth with a syllabary (%)")
    logographic_pct: int = rule(60, 0, 300, C, "Literacy growth with a logographic script (%)")
    knots_pct: int = rule(40, 0, 300, C, "Literacy growth with knots or notches (%)")
    scribe_satisfaction: int = rule(8, 0, 100, C, "Satisfaction a scribe caste gains from a hard script")
    alphabet_tension: int = rule(5, 0, 100, C, "Unrest when an alphabet breaks the scribes' monopoly")
    imposition_grievance: int = rule(15, 0, 100, C, "Unrest the speakers of a tongue gain when a ruler replaces their script by law")
    imposition_identity: int = rule(10, 0, 100, C, "Salience of language identity speakers gain when their script is replaced by law")
    imposition_pct: int = rule(5, 0, 100, C, "Chance each epoch a realm with an official tongue imposes its script on a subject tongue (%)")
    revelation_pct: int = rule(10, 0, 100, C, "Chance each epoch a god's unwritten tongue is given a script through a prophet (%)")


@dataclass(frozen=True)
class BeliefRules:
    distortion_rate: int = rule(3, 0, 100, R, "Distortion a legend gains each telling in an unlettered people")
    credence_per_teller: int = rule(2, 0, 100, R, "Credence each telling people adds to a legend")
    credence_decay: int = rule(2, 0, 100, R, "Credence a legend loses each epoch")
    memory_distortion_pct: int = rule(50, 0, 200, R, "How far a distorted legend swells the memories its tellers hold (%)")
    false_memory_credence: int = rule(60, 0, 100, R, "Credence at which a legend plants memories of what never happened")
    false_memory_distortion: int = rule(40, 0, 100, R, "Distortion at which a legend plants memories of what never happened")
    false_memory_chance: int = rule(25, 0, 100, R, "Chance each epoch a believed, distorted legend plants a false memory in a telling people (%)")
    false_memory_magnitude: int = rule(30, 0, 100, R, "Strength of a memory a legend plants")
    confirmation: int = rule(15, 0, 100, R, "Credence a confirming event adds")
    moral_pressure_pct: int = rule(5, 0, 100, R, "Value pressure of a fully believed legend on its tellers (%)")
    return_ruler_claim: int = rule(15, 0, 100, R, "Claim strength a legend of a returning ruler lends the claimant who fits it")
    cursed_line_prestige: int = rule(10, 0, 100, R, "Prestige a cursed-line legend costs a house")
    haunted_avoidance: int = rule(30, 0, 100, R, "Credence at which settlers shun a haunted land")
    manifestation_credence: int = rule(70, 0, 100, R, "Credence a legend needs to take shape in the world")
    resonance_certainty: int = rule(10, 0, 100, R, "Certainty a prophecy gains from a legend of its kind")
    credence_base: int = rule(30, 0, 100, R, "Credence a legend starts with before its spread is counted")
    spread_credence_pct: int = rule(50, 0, 200, R, "Credence a legend draws from how widely it has spread (%)")
    category_credence: int = rule(10, 0, 100, R, "Credence a legend of a known kind (creature, spirit, treasure, relic) gains")
    bard_skill: int = rule(40, 0, 100, R, "Oratory or lore at which a mortal tells legends as a bard")
    bards_per_legend: int = rule(3, 0, 50, R, "Most bards counted among a legend's tellers")
    credence_per_bard: int = rule(1, 0, 100, R, "Credence each bard who tells a legend adds")
    return_ruler_usurper: int = rule(8, 0, 100, R, "Legitimacy a usurper of the foretold line draws from a believed tale of a returning ruler")


@dataclass(frozen=True)
class TraditionsRules:
    festival_cost: int = rule(2, 0, 500, C, "Food or goods a festival spends each time it is kept, for every thousand people who keep it")
    fast_cost: int = rule(0, 0, 500, C, "Food or goods a fast spends each time it is kept, for every thousand people who keep it")
    rite_of_passage_cost: int = rule(1, 0, 500, C, "Food or goods a rite of passage spends each time it is kept, for every thousand people who keep it")
    taboo_cost: int = rule(0, 0, 500, C, "Food or goods a taboo spends each time it is kept, for every thousand people who keep it")
    pilgrimage_cost: int = rule(1, 0, 500, C, "Food or goods a pilgrimage spends each time it is kept, for every thousand people who keep it")
    hospitality_cost: int = rule(0, 0, 500, C, "Food or goods a hospitality spends each time it is kept, for every thousand people who keep it")
    duel_custom_cost: int = rule(0, 0, 500, C, "Food or goods a duel custom spends each time it is kept, for every thousand people who keep it")
    mourning_cost: int = rule(0, 0, 500, C, "Food or goods a mourning spends each time it is kept, for every thousand people who keep it")
    seasonal_rite_cost: int = rule(1, 0, 500, C, "Food or goods a seasonal rite spends each time it is kept, for every thousand people who keep it")
    martial_display_cost: int = rule(0, 0, 500, C, "Food or goods a martial display spends each time it is kept, for every thousand people who keep it")
    body_marking_cost: int = rule(0, 0, 500, C, "Food or goods a body marking spends each time it is kept, for every thousand people who keep it")
    ancestral_rite_cost: int = rule(2, 0, 500, C, "Food or goods a ancestral rite spends each time it is kept, for every thousand people who keep it")
    rest_custom_cost: int = rule(0, 0, 500, C, "Food or goods a rest custom spends each time it is kept, for every thousand people who keep it")
    vigil_cost: int = rule(0, 0, 500, C, "Food or goods a vigil spends each time it is kept, for every thousand people who keep it")
    gift_custom_cost: int = rule(1, 0, 500, C, "Food or goods a gift custom spends each time it is kept, for every thousand people who keep it")
    purification_cost: int = rule(0, 0, 500, C, "Food or goods a purification spends each time it is kept, for every thousand people who keep it")
    commemoration_cost: int = rule(1, 0, 500, C, "Food or goods a commemoration spends each time it is kept, for every thousand people who keep it")
    competition_cost: int = rule(1, 0, 500, C, "Food or goods a competition spends each time it is kept, for every thousand people who keep it")
    fair_cost: int = rule(1, 0, 500, C, "Food or goods a fair spends each time it is kept, for every thousand people who keep it")
    festival_cohesion: int = rule(4, 0, 100, C, "Cohesion a festival brings")
    festival_satisfaction: int = rule(3, 0, 100, C, "Satisfaction a festival brings")
    skipped_cohesion: int = rule(4, 0, 100, C, "Cohesion lost when a festival is skipped in hunger")
    fast_food: int = rule(1, 0, 100, C, "Food a fast saves")
    taboo_infamy: int = rule(15, 0, 100, C, "Ill will toward a breaker of a taboo")
    body_marking_chance: int = rule(20, 0, 100, C, "Chance a youth takes the mark of the rite on the body (%)")
    hospitality_danger: int = rule(10, 0, 100, C, "Danger a hospitality law takes from the roads")
    commemoration_chance: int = rule(25, 0, 100, C, "A great year or deed founds a commemoration (%)")
    conflict_unrest: int = rule(5, 0, 100, C, "Unrest a rigid tradition stirs against a law that defies it")
    participation_gain: int = rule(5, 0, 100, C, "Participation a tradition gains each epoch with fit")
    participation_decay: int = rule(5, 0, 100, C, "Participation a tradition loses each epoch without fit")
    martial_display_martial: int = rule(2, 0, 100, C, "Martial value a martial display pushes")
    marriage_fertility_pct: int = rule(5, 0, 100, C, "Births a marriage rite adds (%)")
    ancestral_rite_placation: int = rule(10, 0, 100, C, "Unrest an ancestral rite takes from the spirits")
    offering_cost: int = rule(1, 0, 500, C, "Goods an offering burns each time it is kept, for every thousand people who keep it")
    piety: int = rule(2, 0, 100, C, "Piety a holy rite pushes")
    cap: int = rule(40, 0, 1000, C, "Most traditions one community celebrates in full in an epoch")
    harvest_blessing: int = rule(2, 0, 100, C, "Harvest a harvest rite blesses the land with (%)")
    value_push: int = rule(1, 0, 100, C, "Values a tradition of a new kind pushes each epoch")
    rest_pct: int = rule(100, 0, 300, C, "Strength of a midday rest kept as a tradition (%)")
    vigil_pct: int = rule(100, 0, 300, C, "Strength of a night vigil kept as a tradition (%)")
    scar_harm: int = rule(4, 0, 100, C, "Harm a ritual scar deals the youth who takes it")
    season_growth: int = rule(60, 0, 100, C, "Growth of a season in which sowing and harvest feasts fall")
    dead_growth: int = rule(20, 0, 100, C, "Growth at or below which a season is the dead of winter")
    midwinter_cold: int = rule(1, 0, 100, C, "Cold below the year's mean the coldest season needs for a midwinter rite or feast to fall in it")
    midsummer_warm: int = rule(5, 0, 50, C, "Warmth above the year's mean the warmest season needs for a midsummer feast to fall in it")
    market_travel: int = rule(50, 0, 100, C, "Ease of travel a season needs for markets, fairs and pilgrimages to be held in it")
    wild_stock_min: int = rule(20, 0, 100, C, "Abundance of the wild game, fish or plants of a land from which a wild harvest feast falls there")
    fair_trade_pct: int = rule(10, 0, 100, C, "Prosperity and treasury a fair adds to the settlement that holds it (%)")
    forage_food_pct: int = rule(10, 0, 100, C, "Food a wild harvest feast gathers per hundred people at full abundance (%)")
    forage_pressure: int = rule(3, 0, 50, C, "Hunting pressure a wild harvest feast puts on each wild species of its land")
    season_campaign: int = rule(60, 0, 100, C, "Campaign suitability of the season in which war feasts fall")
    calendar_slot_pct: int = rule(30, 0, 300, C, "Strength an effect gains when its feast falls in its season (%)")
    calendar_misfit_pct: int = rule(50, 0, 100, C, "Strength left to a feast whose season never comes (%)")
    sync_cohesion: int = rule(1, 0, 100, C, "Cohesion each other keeper of the same calendar feast adds")
    sync_max: int = rule(5, 0, 100, C, "Most fellow keepers counted for a synchronised feast")
    commemoration_keepers: int = rule(50, 0, 100, C, "Share of the communities of a land that keep the memory of a notable year (%)")
    taboo_importance: int = rule(5, 0, 100, C, "Renown a mortal loses for breaking a taboo")
    guest_killing_infamy: int = rule(40, 0, 100, C, "Ill will the keepers of hospitality hold for a guest-killer")
    ritual_presence_pct: int = rule(5, 0, 100, C, "Presence each ritual scar lends among those who keep the rite (%)")
    ritual_presence_cap: int = rule(15, 0, 100, C, "Most presence ritual scars can lend (%)")
    adoption_fit: int = rule(70, 0, 100, C, "Value distance above which a people refuses a tradition offered by contact")
    syncretism_rigidity: int = rule(40, 0, 100, C, "Rigidity at which a feast survives conversion and is absorbed by the new faith")
    rigid_threshold: int = rule(20, 0, 100, C, "Rigidity below which a tradition bends to laws and creeds without unrest")
    rigidity_pct: int = rule(100, 0, 300, C, "Weight of rigidity in the unrest a tradition stirs against what defies it (%)")
    creed_resistance: int = rule(3, 0, 100, C, "Adherence a creed loses where a rigid tradition it defies is kept")
    welcome_cost: int = rule(1, 0, 500, C, "Food or goods a welcome of newcomers spends each time it is kept, for every thousand people who keep it")
    reconciliation_cost: int = rule(1, 0, 500, C, "Food or goods a rite of reconciliation spends each time it is kept, for every thousand people who keep it")
    thanksgiving_cost: int = rule(2, 0, 500, C, "Food or goods a thanksgiving spends each time it is kept, for every thousand people who keep it")
    healing_effect: int = rule(3, 0, 50, C, "Health a tradition that heals gives those who keep it")
    bonding_effect: int = rule(5, 0, 50, C, "Opinion a tradition that binds gives those who keep it of one another")


@dataclass(frozen=True)
class ResearchRules:
    need_pct: int = rule(100, 0, 500, C, "Weight of need (war, disease, famine) in research (%)")
    institution_pct: int = rule(50, 0, 500, C, "Weight of each school, academy or library in research (%)")
    literacy_pct: int = rule(100, 0, 500, C, "Weight of literacy in research (%)")
    contact_pct: int = rule(50, 0, 500, C, "Weight of contact with a more learned people in research (%)")
    scholar_pct: int = rule(50, 0, 500, C, "Weight of the community's best scholar, by skill and ability to study, in research (%)")
    master_scholarship: int = rule(50, 0, 100, C, "Ability to study below which a master no longer counts as one")
    master_skill: int = rule(50, 0, 100, C, "Skill in its craft at which a mortal is a master and keeps a branch of knowledge alive")
    practitioners_per_level: int = rule(20, 0, 100000, C, "Practitioners each level of a knowledge needs among a thousand people")
    loss_chance: int = rule(30, 0, 100, C, "A level is lost when its practitioners die and no books or masters remain (%)")
    devise_epochs: int = rule(3, 1, 50, C, "Epochs a community holds a technique before it may work out a way of its own")
    devise_margin: int = rule(2, 0, 10, C, "Levels above a technique's own a community's branch must stand before it may work out a way of its own")
    devise_chance: int = rule(10, 0, 100, C, "Chance each epoch a community works out its own way of the technique it has long held and stands deepest in (%)")
    book_diffusion_pct: int = rule(50, 0, 300, C, "Weight of books in carrying knowledge without a teacher (%)")
    teacher_pct: int = rule(100, 0, 300, C, "Weight of a teacher bond in passing knowledge (%)")
    book_progress: int = rule(10, 0, 100, C, "Progress toward the next level a faithful book gives its readers each epoch")
    write_down_pct: int = rule(
        30, 0, 100, C, "Chance each epoch that a town that knows writing sets down in a book what it knows and no book of its own holds (%)"
    )
    progress_pct: int = rule(200, 0, 500, C, "Weight of research pressure in the progress toward a deeper level (%)")
    enlightenment_relief_pct: int = rule(10, 0, 100, C, "Share of the world's mean spread of learning that eases the doom each epoch (%)")
    enlightenment_cap: int = rule(5, 0, 100, C, "Most doom the spread of learning can ease in an epoch")


@dataclass(frozen=True)
class TechGraphRules:
    adopt_chance: int = rule(100, 0, 100, C, "Progress toward a technique whose gate it meets a holder makes in an epoch at the base pace (%)")
    secret_pct: int = rule(30, 0, 100, C, "Techniques a guild or cult keeps secret (%)")
    steal_chance: int = rule(20, 0, 100, C, "Spies steal a secret technique (%)")
    cap: int = rule(40, 0, 1000, C, "Most techniques one holder adopts in an epoch")
    patent_block_pct: int = rule(2, 0, 100, C, "Chance per epoch of patent term that a protected technique does not pass to a neighbour (%)")


@dataclass(frozen=True)
class IdeologiesRules:
    emergence_chance: int = rule(5, 0, 100, C, "A learned mortal founds a creed in an epoch (%)")
    founding_tenets: int = rule(3, 1, 13, C, "Most tenets a creed founded from a mortal's convictions carries")
    school_pct: int = rule(50, 0, 300, C, "Weight a school, academy or library lends a creed spreading into its town (%)")
    text_chance: int = rule(10, 0, 100, C, "A learned founder sets down the teachings of their creed in a book in an epoch (%)")
    texts_max: int = rule(12, 0, 1000, C, "Most books of teachings a creed is written into")
    persecuting_mercy: int = rule(40, 0, 100, C, "Mercy below which a god answers a godless creed by striking its followers")
    persecution_blow: int = rule(15, 0, 100, C, "Adherence a god's persecution strikes from a godless creed's followers")
    miracle_essence: int = rule(5, 0, 1000, C, "Essence a god spends on a sign to win back the godless")
    miracle_faith: int = rule(5, 0, 1000, C, "Faith a god's sign wins back from the godless")
    miracle_doubt: int = rule(8, 0, 100, C, "Adherence a god's sign takes from a godless creed")
    suppression_blow: int = rule(25, 0, 100, C, "Adherence a suppression strikes from every follower of a creed")
    spread_chance: int = rule(10, 0, 100, C, "A creed spreads along a road or through a school (%)")
    discontent_pct: int = rule(100, 0, 500, C, "Weight of an unhappy class in a creed's appeal (%)")
    adoption_strength: int = rule(60, 0, 100, C, "Adherence at which a realm takes a creed as its own")
    rooting_pct: int = rule(
        25, 0, 100, C, "Share of the way from its adherence toward the share of a community its creed appeals to that the adherence moves in an epoch (%)"
    )
    ruler_embrace_pct: int = rule(
        40, 0, 300, C, "Weight of the adherence among a realm's communities in the chance its ruler takes up the creed in an epoch (%)"
    )
    decision_pct: int = rule(30, 0, 300, C, "Weight a state creed lends its favoured decisions (%)")
    revolution_satisfaction: int = rule(30, 0, 100, C, "Class satisfaction below which an egalitarian creed calls revolution")
    revolution_stability: int = rule(40, 0, 100, C, "Realm stability below which a revolution breaks out")
    revolution_chance: int = rule(10, 0, 100, C, "A revolution breaks out when the creed, the class and the realm are ripe (%)")
    anti_god_faith_pct: int = rule(10, 0, 100, C, "Faith a godless creed draws away from the gods (%)")
    persecution_chance: int = rule(15, 0, 100, C, "A faith persecutes the creed that defies its tenets (%)")
    value_pressure: int = rule(2, 0, 100, C, "Values a creed pushes on its adherents each epoch")
    cap: int = rule(4, 0, 10000, C, "Base of the most creed events in an epoch, grown by the number of living creeds")
    cap_creed_divisor: int = rule(1, 0, 1000, C, "Living creeds per extra creed event in an epoch (0: the cap stays at its base)")
    media_pct: int = rule(15, 0, 300, C, "Chance a learned mortal founds a creed gains for each level of the communication their people commands (%)")
    split_distance: int = rule(60, 0, 400, C, "How far two followers of a creed must stand apart on the values its tenets touch before it may split")
    reshape_distance: int = rule(
        30, 0, 400, C, "How far the followers of a creed stand on average from what one of its tenets asks before they come to hold it in their own way"
    )
    reshape_chance: int = rule(
        20, 0, 100, C, "Chance each epoch a creed whose followers stand far from one of its tenets comes to hold it in their own way (%)"
    )
    split_chance: int = rule(10, 0, 100, C, "A creed whose followers stand that far apart splits in an epoch (%)")
    merge_shared: int = rule(2, 1, 13, C, "Tenets two creeds must share, and a follower in common, before they may merge")
    merge_chance: int = rule(10, 0, 100, C, "Two creeds that close merge into one in an epoch (%)")
    constitution_rights: int = rule(50, 0, 100, C, "Breadth of rights a constitution written by a creed starts from, before its tenets")
    rights_per_tenet: int = rule(15, 0, 100, C, "Rights each tenet that widens or narrows them adds to or takes from a constitution")
    constitution_drift: int = rule(10, 0, 100, C, "Share of the gap to its constitution's rights that a realm's public share closes each epoch (%)")


@dataclass(frozen=True)
class RitesRules:
    fire_wet_pct: int = rule(70, 0, 100, H, "Strength a fire rite loses under fully wet weather (%)")
    enchant_chance: int = rule(10, 0, 100, H, "A wizard binds a rite into an item they made (%)")
    cult_chance: int = rule(10, 0, 100, H, "A cult performs a collective rite in an epoch (%)")
    invention_chance: int = rule(60, 0, 100, H, "A wizard devises a new rite (%)")
    essence_per_power: int = rule(2, 0, 100, H, "Essence a divine rite costs per power")
    hp_per_power: int = rule(4, 0, 1000, H, "Harm a blood rite costs its caster per power")
    reagents_per_power: int = rule(1, 0, 100, H, "Reagents a rite burns per power")
    sanity_per_power: int = rule(3, 0, 100, H, "Sanity a void rite costs per power")
    magic_price_pct: int = rule(150, 100, 500, H, "Cost of rites under the price of magic (%)")
    damage_per_power: int = rule(8, 0, 1000, H, "Harm a rite of destruction deals per power")
    heal_per_power: int = rule(10, 0, 100, H, "Function a healing rite restores per power")
    ward_pct: int = rule(5, 0, 100, H, "Siege defence a ward lends per power (%)")
    scry_intel: int = rule(10, 0, 100, H, "Intelligence a scrying rite yields per power")
    weather_power: int = rule(4, 1, 10, H, "Power a weather rite needs")
    desperate_mercy: int = rule(-20, -100, 100, H, "Mercy below which a desperate caster turns to blood and void")
    wizard_skill: int = rule(30, 0, 100, H, "Spellcraft a mortal needs before the world counts them a wizard")
    spellcraft_xp: int = rule(1000, 0, 2000, H, "Spellcraft a learned mortal who knows magic, or lives where it is taught, gains from study each epoch")
    hp_per_captive: int = rule(8, 1, 1000, H, "Harm a blood rite would cost that one captive's blood pays instead")
    regrow_power: int = rule(7, 1, 10, H, "Power at which a healing rite makes lost limbs whole")
    raise_dead_pct: int = rule(50, 0, 100, H, "Share of a battle's dead, not already raised on the field, that a rite of raising can call back (%)")
    undead_per_power: int = rule(40, 0, 10000, H, "Most risen dead a raising rite yields per point of its strength")
    army_chance: int = rule(30, 0, 100, H, "War mages work a battle rite against their army's target in an epoch (%)")
    dark_infamy: int = rule(10, 0, 100, H, "Standing a caster loses for working blood or void magic")
    magic_strength_pct: int = rule(
        50, 0, 300, H, "How much the magic density of a region above or below the middle strengthens or weakens rites worked there (%)"
    )
    cap: int = rule(12, 0, 100000, H, "Base of the most castings of each kind (cult, war mage, sorcerer) in an epoch, grown by the number of communities")
    cap_community_divisor: int = rule(2, 0, 10000, H, "Communities per extra casting of each kind in an epoch (0: the cap stays at its base)")


@dataclass(frozen=True)
class BacklashRules:
    per_power_pct: int = rule(3, 0, 100, H, "Backlash chance each power adds (%)")
    phenomenon_power: int = rule(7, 1, 10, H, "Power at which a failed rite tears the world")
    injury_hp: int = rule(15, 0, 1000, H, "Harm a backlash deals its caster")
    leak_gain: int = rule(2, 0, 100, H, "Leak a void backlash adds to the world")
    phenomenon_epochs: int = rule(5, 1, 100, H, "Epochs an eternal storm torn by a failed rite lasts")
    phenomenon_danger: int = rule(15, 0, 100, H, "Danger an eternal storm adds to its region")


@dataclass(frozen=True)
class ProphecyRules:
    pressure_gain: int = rule(5, 0, 100, R, "Self-fulfilling pressure a believed prophecy gains each epoch")
    claim_strength: int = rule(15, 0, 100, R, "Claim strength a prophecy lends the one it names")
    paranoia_chance: int = rule(10, 0, 100, R, "A ruler threatened by a prophecy moves against its child (%)")
    failure_rationalism: int = rule(3, 0, 100, R, "Superstition a failed prophecy costs its audience")
    failure_importance: int = rule(5, 0, 100, R, "Standing a seer loses, and ill will its hearers bear, when the prophecy fails")
    failure_zeal: int = rule(5, 0, 100, R, "Zeal the seer's cult loses when the prophecy fails")
    omen_superstition: int = rule(3, 0, 100, R, "Superstition a fulfilled omen adds to those who heard it")
    consequence_claim: int = rule(15, 0, 100, R, "Claim strength or standing the one foretold to rule or be born gains when it comes true")
    consequence_unrest: int = rule(10, 0, 100, R, "Defence lost by a city foretold to fall, and ill will toward a foretold enemy, when it comes true")
    consequence_harm: int = rule(30, 0, 1000, R, "Harm doom deals the one foretold to die when the sign is met")
    infanticide_grudge: int = rule(30, 0, 100, R, "Grief a house holds for the ruler who moved against its foretold child")
    retell_chance: int = rule(10, 0, 100, R, "A believed prophecy is retold and changed in the telling in an epoch (%)")
    retell_epochs: int = rule(2, 0, 50, R, "Epochs a retelling may move a prophecy's deadline, earlier or later")
    rival_pressure: int = rule(10, 0, 100, R, "Pressure two rival prophecies take from each other each epoch")
    tradition_gain: int = rule(5, 0, 100, R, "Zeal a seer's cult gains when its prophecy comes true over a rival")
    forge_legitimacy: int = rule(30, 0, 100, R, "Legitimacy below which a ruler may forge a prophecy that names it")
    forge_chance: int = rule(5, 0, 100, R, "A ruler that weak forges a prophecy in an epoch (%)")
    forge_gain: int = rule(8, 0, 100, R, "Legitimacy a forged prophecy lends its ruler while it is believed")
    exposure_chance: int = rule(10, 0, 100, R, "A forged prophecy is exposed in an epoch (%)")
    exposure_loss: int = rule(15, 0, 100, R, "Legitimacy a ruler loses when its forged prophecy is exposed")


@dataclass(frozen=True)
class CraftingRules:
    skill_pct: int = rule(60, 0, 200, H, "Weight of the crafter's skill in quality (%)")
    material_pct: int = rule(20, 0, 200, H, "Weight of the material in quality (%)")
    masterwork: int = rule(85, 0, 100, H, "Quality of a masterwork")
    masterwork_renown: int = rule(10, 0, 100, H, "Renown a masterwork brings its maker")


@dataclass(frozen=True)
class ItemWearRules:
    battle_wear: int = rule(4, 0, 100, H, "Condition a weapon or armour loses in a battle")
    decay_wet: int = rule(2, 0, 100, H, "Condition iron loses each epoch in a wet land")
    repair_gain: int = rule(20, 0, 100, H, "Condition a smith restores")
    broken: int = rule(10, 0, 100, H, "Condition below which an item is broken")


@dataclass(frozen=True)
class TechniqueEffectsRules:
    logistics_regions: int = rule(1, 0, 10, C, "Regions more an army marches in a season with logistics")
    inoculation_pct: int = rule(40, 0, 100, C, "Spread of sickness cut among an inoculated people (%)")
    irrigation_pct: int = rule(30, 0, 200, C, "Harvest a dry land gains from irrigation (%)")
    crop_rotation_pct: int = rule(15, 0, 200, C, "Harvest gained from rotating fields (%)")
    terracing_pct: int = rule(20, 0, 200, C, "Harvest a hill land gains from terraces (%)")
    plough_pct: int = rule(20, 0, 200, C, "Harvest gained from the plough (%)")
    breeding_pct: int = rule(20, 0, 200, C, "Yield herds and crops gain from selective breeding (%)")
    paper_pct: int = rule(50, 0, 200, C, "Weight books gain in carrying knowledge once paper is known (%)")
    printing_copies: int = rule(3, 0, 10000, C, "Copies a loved verbal work gains every ten years once printing is known")
    calendar_pct: int = rule(20, 0, 200, C, "Strength festivals gain when the calendar counts them (%)")
    navigation_pct: int = rule(25, 0, 200, C, "Sea route capacity gained by steering by the stars (%)")
    instruments_pct: int = rule(10, 0, 200, C, "Sea route capacity gained by astrolabes (%)")
    eclipse_calm_pct: int = rule(50, 0, 100, C, "Dread of an eclipse spared a people who foretold it (%)")
    oral_law_evidence: int = rule(10, 0, 100, C, "Evidence an investigation gains where elders recite and judge by oral law")
    corruption_cut_pct: int = rule(30, 0, 100, C, "Corruption a realm with a bureaucracy is spared (%)")
    postal_hops: int = rule(2, 0, 1000, C, "Regions more a letter crosses in a season along a postal service")
    joint_stock_pct: int = rule(15, 0, 200, C, "Trade route capacity gained when its merchants pool their ventures (%)")
    insurance_pct: int = rule(40, 0, 100, C, "Goods lost on a dangerous road that insurance makes good (%)")
    hospitals_pct: int = rule(20, 0, 100, C, "Deaths from sickness spared a people with hospitals (%)")
    monastic_pct: int = rule(40, 0, 200, C, "Weight books gain in carrying knowledge where monks copy and keep them (%)")
    theology_pct: int = rule(30, 0, 200, C, "Zeal preaching gains where schools of theology teach the doctrine (%)")
    philosophy_pct: int = rule(15, 0, 200, C, "Research in the natural branches gained from natural philosophy (%)")
    empiricism_pct: int = rule(15, 0, 200, C, "Research in every branch gained from empiricism (%)")
    press_literacy_pct: int = rule(30, 0, 200, C, "Literacy a school can raise gained where printing houses turn out books (%)")


@dataclass(frozen=True)
class MapsRules:
    march_regions: int = rule(1, 0, 10, H, "Regions more an army marches in a season when its lord holds a map")


@dataclass(frozen=True)
class ItemCursesRules:
    threshold: int = rule(25, 0, 100, H, "Curse at which a thing carries a typed curse")
    wasting_pct: int = rule(10, 0, 100, H, "Harm a wasting curse deals its bearer each epoch (% of the curse)")
    madness_pct: int = rule(10, 0, 100, H, "Sanity a maddening curse takes from its bearer each epoch (% of the curse)")
    bloodthirst_pct: int = rule(5, 0, 100, H, "Martial lust a bloodthirsty curse stirs in its bearer each epoch (% of the curse)")
    misfortune_pct: int = rule(5, 0, 100, H, "Prosperity a curse of misfortune takes from its bearer's home each epoch (% of the curse)")
    betrayal_pct: int = rule(10, 0, 100, H, "A betraying curse slips from its bearer's hand each epoch (% of the curse)")
    wider_pct: int = rule(
        8, 0, 100, H, "What a curse of barrenness, sleep, silence, forgetting, restlessness, a line, a place or compulsion takes each epoch (% of the curse)"
    )
    aging_years: int = rule(2, 0, 100, H, "Years an aging curse adds to its bearer each epoch")


@dataclass(frozen=True)
class ItemRenownRules:
    kill: int = rule(5, 0, 100, H, "Renown a weapon gains for each famous kill")
    battle: int = rule(3, 0, 100, H, "Renown an item gains from a battle won")
    coronation: int = rule(10, 0, 100, H, "Renown a crown gains from a coronation")
    symbol: int = rule(60, 0, 100, H, "Renown at which an item becomes a symbol")
    standard_morale: int = rule(5, 0, 100, H, "Morale a famous standard lends its army")
    decay: int = rule(1, 0, 100, H, "Renown an idle item loses each epoch")


@dataclass(frozen=True)
class RegaliaRules:
    legitimacy: int = rule(8, 0, 100, H, "Legitimacy a ruler draws from holding the realm's regalia")
    lost_legitimacy: int = rule(10, 0, 100, H, "Legitimacy a realm loses while its regalia are in other hands")
    humiliation: int = rule(15, 0, 100, H, "Ill will a realm holds for the captor of its symbols")


@dataclass(frozen=True)
class RelicsRules:
    healing_chance: int = rule(10, 0, 100, H, "A pilgrim is healed at a relic (%)")
    theft_chance: int = rule(3, 0, 100, H, "A rival faith steals a relic (%)")
    zeal: int = rule(3, 0, 100, H, "Zeal a famous relic stirs")
    pilgrims_per_cure: int = rule(100, 1, 100000, H, "Pilgrims at a relic for each sick pilgrim it can heal in an epoch")


@dataclass(frozen=True)
class ArtRules(Spanned):
    pressure_pct: int = rule(5, 0, 100, C, "Value pressure of an influential artwork on those who hold it (%)")
    commemoration_memory: int = rule(10, 0, 100, C, "Memory a portrayed mortal's spirit keeps each epoch")
    god_fame: int = rule(2, 0, 100, C, "Fame a portrayed god gains each epoch")
    translation_chance: int = rule(10, 0, 100, C, "A scribe of both tongues translates a work (%)")
    copies_gain: int = rule(1, 0, 10000, C, "Copies a verbal work gains every ten years where it is loved")
    humiliation: int = rule(5, 0, 100, C, "Ill will a conquered people hold for a statue of their conqueror")
    iconoclasm_chance: int = rule(20, 0, 100, C, "An iconoclast faith smashes an image in its lands (%)")
    sack_chance: int = rule(30, 0, 100, C, "A sacking army breaks an image of the vanquished (%)")
    canon_pct: int = rule(50, 0, 300, C, "Weight a classic gains in pressing its message and being copied (%)")
    translated_pct: int = rule(50, 0, 100, C, "Share of a work's pressure felt by the speakers of a tongue it was translated into (%)")
    bilingual_share: int = rule(20, 0, 100, C, "Share of a people speaking a second tongue before its scribes can translate into it")
    performer_skill: int = rule(30, 0, 100, C, "Oratory or lore a mortal needs to keep a performed work alive")


@dataclass(frozen=True)
class PropagandaRules:
    commission_chance: int = rule(10, 0, 100, C, "A realm with a weak claim commissions a work to praise its ruler (%)")
    cost: int = rule(20, 0, 100000, C, "Treasury a commissioned work costs")
    legitimacy: int = rule(4, 0, 100, C, "Legitimacy a work praising the ruler lends")
