from dataclasses import dataclass

from aerona.rules.groups import RuleGroup
from aerona.rules.model import Spanned, rule, span

R = RuleGroup.RELIGION_AND_LANGUAGE
D = RuleGroup.DEATH_AND_RESURRECTION


@dataclass(frozen=True)
class DoctrineRules:
    tenets_min: int = rule(3, 1, 10, R, "Fewest tenets a cult holds")
    tenets_max: int = rule(6, 1, 12, R, "Most tenets a cult holds")
    value_tenet: int = rule(35, 0, 100, R, "Doctrine value at which a tenet follows from it")
    afterlife_shift_pct: int = rule(
        10, 0, 100, R, "Chance each epoch a faith comes to teach of the dead what its people's values now lean toward, if that differs from what it teaches"
    )
    afterlife_leaning: int = rule(
        20, 0, 100, R, "Mean lean of a people's values toward one belief about the dead at which a faith with no tenet on the dead teaches it"
    )
    reveal_fit: int = rule(40, 0, 100, R, "Fit with the doctrine at which a revealed tenet is accepted")
    holy_war_morale: int = rule(10, 0, 100, R, "Morale an army of the holy war gains against unbelievers")
    holy_peace_zeal: int = rule(8, 0, 100, R, "Zeal lost when a holy war cult makes peace with unbelievers")
    pacifist_warrior_pct: int = rule(50, 0, 100, R, "Share of the warrior class a pacifist faith keeps (%)")
    pacifist_drift_pct: int = rule(10, 0, 100, R, "Share of a pacifist people's surplus warriors who take up farming each epoch (%)")
    pacifist_legitimacy: int = rule(6, 0, 100, R, "Legitimacy a devout pacifist ruler loses for each war they wage")
    sacrifice_essence: int = rule(2, 0, 100, R, "Essence a death or blood god gains for each sacrificing cult in an epoch")
    sacrifice_infamy: int = rule(5, 0, 100, R, "Ill will other cultures hold for the sacrifice of people")
    animal_sacrifice_livestock: int = rule(
        3, 0, 100000, R, "Livestock an animal-sacrificing cult offers in an epoch for every thousand people of each of its communities (at least one head)"
    )
    monastic_protection_pct: int = rule(50, 0, 100, R, "Share of knowledge loss in dark ages that monasteries prevent (%)")
    dietary_demand_pct: int = rule(0, 0, 100, R, "Demand left for a commodity forbidden by dietary law (%)")
    sacred_species_grievance: int = rule(20, 0, 100, R, "Grievance a faith holds against those who hunt its sacred species")
    proselytism_pct: int = rule(150, 100, 500, R, "Conversion strength of a proselytising cult (%)")
    exclusive_syncretism_pct: int = rule(0, 0, 100, R, "Syncretic conversions left for an exclusive faith (%)")
    open_syncretism_pct: int = rule(200, 100, 500, R, "Syncretic conversions of an open faith (%)")
    passion_tenet: int = rule(60, 0, 100, R, "Passion of the god at which a tenet follows from it")
    reveal_cost: int = rule(10, 0, 1000, R, "Essence a god spends to reveal a tenet to its faithful")
    liturgy_preaching_pct: int = rule(50, 0, 100, R, "Preaching zeal kept when the liturgy is in a tongue the faithful do not speak (%)")
    saint_threshold: int = rule(60, 0, 100, R, "Piety or charisma at which a dead cleric is named a saint")
    clergy_per_office: int = rule(3, 1, 20, R, "Best clergy whose learning sets the clergy's quality")
    duty_xp: int = rule(4, 0, 500, R, "Learning a holder of an office of a faith gains each epoch in the skill its duty calls for")
    devotion_per_1000: int = rule(5, 0, 1000, R, "Devotion a thousand followers bring each epoch at full zeal")
    devotion_tribute_pct: int = rule(20, 0, 100, R, "Share of a cult's devotion its living god draws into faith each epoch (%)")
    fanaticism_devotion: int = rule(20, 0, 1000, R, "Devotion a fanatic cult spends on an inquisition, iconoclasm or crusade")
    sacrifice_cohort: int = rule(
        2, 0, 1000, R, "People each human-sacrificing community gives to the god in an epoch for every thousand of its people (at least one)"
    )


@dataclass(frozen=True)
class ZealRules(Spanned):
    decay: int = rule(3, 0, 100, R, "Zeal lost each epoch with nothing to stir it")
    persecution: int = rule(10, 0, 100, R, "Zeal persecution stirs")
    martyrdom: int = rule(8, 0, 100, R, "Zeal each martyr stirs, more where martyrdom is glory")
    miracle: int = rule(6, 0, 100, R, "Zeal a miracle of the god stirs")
    holy_victory: int = rule(5, 0, 100, R, "Zeal a holy war victory stirs")
    preaching_pct: int = rule(10, 0, 100, R, "Zeal the clergy's quality stirs at full quality (%)")
    crisis: int = rule(6, 0, 100, R, "Zeal plague, famine or doom omens stir")
    prosperity_pct: int = rule(10, 0, 100, R, "Zeal comfort erodes at full prosperity (%)")
    scandal: int = rule(10, 0, 100, R, "Zeal a clergy scandal costs")
    doom_omen: int = rule(6, 0, 100, R, "Zeal each doom omen in the sky stirs")
    persecution_memory_years: int = span(30, 0, 1250, R, "Years a persecution or desecration stays fresh in a people's memory")
    persecution_grievance: int = rule(10, 0, 100, R, "Grievance a persecuted people holds against the realm persecuting it")
    scandal_chance: int = rule(4, 0, 100, R, "A vicious cleric's vice comes to light in an epoch (%)")
    failed_prophecy: int = rule(10, 0, 100, R, "Zeal a mocked prophecy costs")
    pilgrimage_per_1000: int = rule(1, 0, 100, R, "Zeal each thousand pilgrims bring home")
    fanaticism: int = rule(80, 0, 100, R, "Zeal above which a cult turns fanatic")
    fanaticism_chance: int = rule(25, 0, 100, R, "A fanatic cult turns to one of its fanaticisms in an epoch (%)")
    fanatic_reach: int = rule(
        25,
        1,
        100,
        R,
        "Share of the people in its path one outbreak of fanaticism reaches, at least one: heretics purged, unbelievers converted or harried, followers who fast or flee (%)",
    )
    martyr_devotion: int = rule(20, 0, 1000, R, "Devotion a church gains from each of its martyrs")
    mortification_hp: int = rule(5, 0, 1000, R, "Harm a follower deals to their own body in mortification")
    mortification_devotion: int = rule(3, 0, 1000, R, "Devotion a church gains from each follower who mortifies the body")
    book_burning_literacy: int = rule(5, 0, 100, R, "Literacy a town loses when fanatics burn its written works")
    persecution_hp: int = rule(10, 0, 1000, R, "Harm a persecuted unbeliever suffers")
    persecution_prosperity: int = rule(5, 0, 100, R, "Prosperity a town loses while fanatics persecute its unbelievers")
    persecution_unrest: int = rule(10, 0, 100, R, "Unrest a town gains while fanatics persecute its unbelievers")
    flight_prosperity: int = rule(8, 0, 100, R, "Prosperity a town loses when its followers leave their work to await the end")

    @property
    def persecution_memory_epochs(self) -> int:
        return self.epochs(self.persecution_memory_years)

    charity_share_pct: int = rule(30, 0, 100, R, "Share of their wealth the zealous give away to those in need in an epoch of charity zeal (%)")
    charity_food: int = rule(3, 0, 100, R, "Food each town of the givers gains in an epoch of charity zeal (supply index)")
    pilgrim_prosperity: int = rule(6, 0, 100, R, "Prosperity a town loses when its zealous leave everything for a holy journey")
    pilgrim_piety: int = rule(3, 0, 100, R, "Piety a holy place gains when zealous pilgrims fill it")


@dataclass(frozen=True)
class TithesRules:
    rate: int = rule(10, 0, 100, R, "Share of followers' output a cult tithes (%)")
    output_per_100: int = rule(2, 0, 1000, R, "Output of a hundred followers in an epoch")
    temple_cost: int = rule(60, 0, 100000, R, "Treasury a new temple costs")
    shares_at: int = rule(200, 0, 1000000, R, "Treasury at which a cult buys shares in the companies of its towns")
    network_income: int = rule(3, 0, 1000, R, "Treasury a cult's network brings it each epoch")
    share_income: int = rule(4, 0, 1000, R, "Treasury a cult's shares in a company bring it each epoch")
    line_income: int = rule(2, 0, 1000, R, "Treasury a holy line in a cult's keeping brings it each epoch")
    alms_cost: int = rule(20, 0, 100000, R, "Treasury alms cost in an epoch for every thousand people of the faith's communities")
    alms_poverty: int = rule(10, 0, 100, R, "Poverty pressure alms relieve")
    monastery_cost: int = rule(80, 0, 100000, R, "Treasury a monastery costs")
    war_chest_pct: int = rule(25, 0, 100, R, "Share of the treasury a zealous cult gives to a holy war (%)")
    units_per_treasury: int = rule(200, 1, 100000, R, "Units of tithed goods that make one unit of treasury")
    voluntary_pct: int = rule(60, 0, 100, R, "Share of the tithe the faithful pay where no law enforces it (%)")
    alms_goodwill: int = rule(5, 0, 100, R, "Goodwill a people fed by alms holds towards the faith")
    alms_satisfaction: int = rule(3, 0, 100, R, "Contentment of the poor that alms raise")
    pilgrims_per_follower_pct: int = rule(1, 0, 100, R, "Followers who go on pilgrimage to a relic of full sanctity (%)")
    pilgrimage_duty_pct: int = rule(200, 100, 500, R, "Pilgrims a pilgrimage duty sends (%)")
    pilgrims_per_income: int = rule(100, 1, 10000, R, "Pilgrims for each unit of treasury their offerings bring")
    school_literacy: int = rule(1, 0, 20, R, "Literacy a people gains each epoch from each school its church holds among them")
    hospital_cures: int = rule(3, 0, 50, R, "Sick a house of healing its church holds tends back to health each epoch")


@dataclass(frozen=True)
class MissionsRules(Spanned):
    base_pct: int = rule(3, 0, 100, R, "Conversion a mission along a trade route brings (%)")
    skill_pct: int = rule(100, 0, 300, R, "Weight of the missionary's skill (%)")
    miracle_pct: int = rule(50, 0, 300, R, "Weight of the god's recent miracles (%)")
    rival_clergy_pct: int = rule(50, 0, 300, R, "Weight of the rival clergy's quality against a mission (%)")
    cap: int = rule(5, 0, 1000, R, "Most missions that work on one community in an epoch")
    journey_pct: int = rule(2, 0, 100, R, "Conversion a missionary arriving on a journey brings (%)")
    journey_years: int = span(3, 0, 1250, R, "Years a journey's preachers keep preaching where they arrived")

    @property
    def journey_epochs(self) -> int:
        return self.epochs(self.journey_years)


@dataclass(frozen=True)
class InquisitionRules:
    orthodoxy_suppress: int = rule(60, 0, 100, R, "Orthodoxy at which a cult suppresses its heresies")
    drift_heresy: int = rule(30, 0, 100, R, "Doctrinal distance at which a drifting sect becomes a heresy")
    drift_rate: int = rule(4, 0, 100, R, "Doctrine drift each epoch under a creative theologian")
    punish_hp: int = rule(20, 0, 1000, R, "Harm an inquisition deals")
    execution_chance: int = rule(15, 0, 100, R, "A heretic caught by the inquisition is executed (%)")
    iconoclasm_prosperity: int = rule(5, 0, 100, R, "Prosperity iconoclasts destroy")
    investiture_chance: int = rule(10, 0, 100, R, "A strong clergy and a ruler quarrel over appointments (%)")
    creative_theology: int = rule(60, 0, 100, R, "Theology of a high priest whose creativity speeds doctrinal drift")
    strong_clergy: int = rule(50, 0, 100, R, "Clergy quality at which the church quarrels with the ruler")
    heresy_influence: int = rule(5, 0, 100, R, "Influence a suppressed heresy loses each epoch")
    sway_quality_pct: int = rule(50, 0, 100, R, "Weight of the clergy's quality in its sway over the realm (%)")
    sway_zeal_pct: int = rule(30, 0, 100, R, "Weight of the faith's zeal in the clergy's sway over the realm (%)")
    sway_per_100_clergy: int = rule(2, 0, 100, R, "Sway each hundred clergy add")
    sway_numbers_cap: int = rule(20, 0, 100, R, "Most sway the clergy's numbers alone can add")
    sway_investiture_pct: int = rule(100, 0, 300, R, "Weight of the clergy's sway on the chance of an investiture quarrel (%)")


@dataclass(frozen=True)
class AfterlifeRules:
    paradise_score: int = rule(60, 0, 100, D, "Judgement score that opens a realm of reward")
    torment_score: int = rule(25, 0, 100, D, "Judgement score below which a soul goes to a realm of punishment")
    warrior_violence: int = rule(40, 0, 100, D, "Violence in the ledger that opens a realm that takes those who die in battle")
    stratum_fade: int = rule(10, 0, 100, D, "Memory a soul loses each epoch in a realm where souls fade, until it is gone")
    rebirth_wait: int = rule(4, 1, 100, D, "Epochs a soul stays in a realm that holds it until rebirth before it is born again")
    rejudge_wait: int = rule(6, 1, 100, D, "Epochs a soul stays in a realm that holds it until judgement before it is judged again")
    no_rite_chance: int = rule(15, 0, 100, D, "A mortal dies without the rites (%)")
    battle_no_rite_chance: int = rule(50, 0, 100, D, "A mortal fallen in war lies unburied (%)")
    restless_unrest: int = rule(60, 0, 100, D, "Unrest of a soul denied its rites")
    reincarnation_min_score: int = rule(75, 0, 100, D, "Ledger score a soul needs to be reborn")
    reincarnation_chance_pct: int = rule(10, 0, 100, D, "A qualifying soul is reborn (%)")
    reincarnation_memory_pct: int = rule(15, 0, 100, D, "Memories a reborn soul carries over (%)")
    reincarnation_traits_pct: int = rule(30, 0, 100, D, "Traits a reborn soul carries over (%)")
    torment_honour: int = rule(3, 0, 100, D, "Honour and tradition a culture gains each epoch from fearing torment")
    favour_relation: int = rule(30, 0, 100, D, "Relation to the god at which a soul is favoured")
    favoured_score: int = rule(70, 0, 100, D, "Judgement score of a soul its god favours")
    forsaken_score: int = rule(20, 0, 100, D, "Judgement score of a soul its god does not favour")
    rite_score: int = rule(75, 0, 100, D, "Judgement score of a soul given its rites where the rite is all")
    no_rite_score: int = rule(10, 0, 100, D, "Judgement score of a soul denied its rites where the rite is all")
    neutral_score: int = rule(50, 0, 100, D, "Judgement score where the god does not judge")
    violence_per_kill: int = rule(10, 0, 100, D, "Violence each killing writes into the deeds ledger")
    grudge_divisor: int = rule(10, 1, 100, D, "Grudges held against a mortal per point of infamy")
    torment_value_target: int = rule(30, -100, 100, D, "Honour and tradition a culture that fears torment settles at")
    realm_essence_per_100: int = rule(1, 0, 100, D, "Essence a death god draws each epoch from each hundred souls in its realm")
    nameless_execution_pct: int = rule(50, 0, 100, D, "An executed mortal is given a nameless burial (%)")
    nameless_seal: int = rule(60, 0, 100, D, "Seal a nameless burial lays on a soul")
    custom_value: int = rule(35, 0, 100, D, "Purity or nature value at which a people burns or exposes its dead")


@dataclass(frozen=True)
class SpiritsRules:
    memory_decay: int = rule(5, 0, 100, D, "Memory a spirit loses each epoch unremembered")
    wide_bind_power: int = rule(40, 0, 100, D, "Power a rite needs to bind a spirit to a realm, a network or a line rather than a building")
    bound_step: int = rule(1, 0, 20, D, "Legitimacy or prestige a spirit bound to a realm or a line gives or takes each epoch")
    haunt_severity: int = rule(30, 0, 100, D, "Severity of the outage a vengeful spirit bound to a network causes")
    remembrance: int = rule(10, 0, 100, D, "Memory and veneration offerings restore")
    offering_chance: int = rule(40, 0, 100, D, "A venerating people makes offerings to its ancestors (%)")
    neglect_unrest: int = rule(10, 0, 100, D, "Unrest a neglected guardian spirit gains")
    guardian_veneration: int = rule(30, 0, 100, D, "Veneration at which an ancestor guards its people")
    guardian_morale: int = rule(5, 0, 100, D, "Morale ancestors lend an army fighting at home")
    vengeful_unrest: int = rule(60, 0, 100, D, "Unrest at which a spirit turns vengeful")
    ancestor_death_value: int = rule(30, -100, 100, D, "Death value of a people that keeps its ancestors")
    house_luck: int = rule(2, 0, 100, D, "Wealth a house gains each epoch from each guardian ancestor")
    haunt_legend_credence: int = rule(60, 0, 100, D, "Credence of a ghost legend born of a haunting")
    haunt_legend_gain: int = rule(5, 0, 100, D, "Credence each further haunting adds to its ghost legend")


@dataclass(frozen=True)
class NecromancyRules:
    possession_chance: int = rule(5, 0, 100, D, "A vengeful or restless spirit possesses a living mortal (%)")
    possession_stress: int = rule(10, 0, 100, D, "Stress a possession lays on its host each epoch")
    exorcism_chance: int = rule(30, 0, 100, D, "Priests work an exorcism rite over a possessed host in an epoch (%)")
    consumption_essence: int = rule(1, 0, 100, D, "Essence a death god gains for each soul eaten")
    soul_eater_chance: int = rule(10, 0, 100, D, "A soul-eater devours a wandering soul (%)")
    possession_sanity_pct: int = rule(10, 0, 100, D, "Share of a possession's stress the host loses in sanity each epoch (%)")
    seal_per_power: int = rule(10, 0, 100, D, "Seal each point of a rite's power lays on a soul or breaks")
    exorcism_per_power: int = rule(10, 0, 100, D, "Chance each point of an exorcism rite's power gives to drive the spirit out (%)")
    exorcism_piety_pct: int = rule(50, 0, 300, D, "Extra exorcism chance from the host's people's piety (%)")
    outer_seal_chance: int = rule(20, 0, 100, D, "An outer being gnaws a soul it does not devour and seals it (%)")
    outer_seal: int = rule(80, 0, 100, D, "Seal an outer being's gnawing lays on a soul")
    consumption_loss: int = rule(1, 0, 100, D, "Essence a god loses for each soul of its own that is eaten")
    rebirth_gate_cost: int = rule(20, 0, 1000, D, "Essence a god spends to open the gate of rebirth for a soul")
