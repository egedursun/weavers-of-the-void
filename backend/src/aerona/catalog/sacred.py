from collections.abc import Callable, Mapping
from dataclasses import dataclass

from aerona.core.total import partial, total
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.faith import AfterlifeState, StratumKind
from aerona.domain.enums.mind import Emotion
from aerona.domain.enums.place import PlaceKind
from aerona.domain.enums.sacred import (
    AfterlifeModel,
    BureauRank,
    DivinationKind,
    GeniusLocusKind,
    SacramentKind,
    SacramentProtection,
    SpiritOffence,
    TheodicyCause,
    VisionKind,
)
from aerona.domain.enums.society import NaturalLaw
from aerona.rules.registry import Rules

RuleRead = Callable[[Rules], int]

G = GeniusLocusKind
P = PlaceKind
E = Emotion
M = AfterlifeModel

PLACE_SPIRITS = partial(
    PlaceKind,
    {
        P.MOUNTAIN: G.MOUNTAIN,
        P.PEAK: G.MOUNTAIN,
        P.PASS: G.CROSSROADS,
        P.FOREST: G.FOREST,
        P.GROVE: G.GROVE,
        P.RIVER: G.RIVER,
        P.FORD: G.RIVER,
        P.LAKE: G.LAKE,
        P.SPRING: G.SPRING,
        P.CAVE: G.CAVE,
        P.CAVERN_SYSTEM: G.CAVE,
        P.ISLAND: G.SHORE,
        P.SWAMP: G.MARSH,
        P.WELL: G.WELL,
        P.VALLEY: G.FIELD,
        P.CLIFF: G.SHORE,
        P.VOLCANO: G.MOUNTAIN,
        P.CROSSROADS: G.CROSSROADS,
        P.REEF: G.SHORE,
        P.GLACIER: G.GLACIER,
        P.DUNES: G.DESERT,
        P.CANYON: G.WILDS,
        P.OASIS: G.SPRING,
        P.GEYSER: G.SPRING,
        P.HARBOUR_SITE: G.SHORE,
        P.WATERFALL: G.RIVER,
        P.DELTA: G.RIVER,
        P.PLATEAU: G.MOUNTAIN,
        P.SINKHOLE: G.CAVE,
        P.HOT_SPRING: G.SPRING,
        P.MESA: G.MOUNTAIN,
        P.NATURAL_ARCH: G.WILDS,
        P.TAR_PIT: G.WILDS,
        P.MEADOW: G.FIELD,
        P.ISTHMUS: G.SHORE,
        P.RUIN: G.RUIN,
        P.MEGASTRUCTURE_RUIN: G.RUIN,
        P.BATTLEFIELD: G.BATTLEFIELD,
        P.WRECK_SITE: G.SEA,
    },
    without=(
        P.CRATER,
        P.BURIAL_GROUND,
        P.LAIR,
        P.NEXUS,
        P.SHRINE_SITE,
        P.DEAD_GOD_SITE,
        P.MINE_SITE,
        P.ANOMALY,
        P.DEBRIS_FIELD,
    ),
)

SPIRIT_RANKS = total(
    GeniusLocusKind,
    {
        G.RIVER: BureauRank.PROVINCE,
        G.SPRING: BureauRank.LOCAL,
        G.LAKE: BureauRank.PROVINCE,
        G.WELL: BureauRank.LOCAL,
        G.SHORE: BureauRank.LOCAL,
        G.GROVE: BureauRank.LOCAL,
        G.FOREST: BureauRank.PROVINCE,
        G.MOUNTAIN: BureauRank.PROVINCE,
        G.CAVE: BureauRank.LOCAL,
        G.CROSSROADS: BureauRank.LOCAL,
        G.WILDS: BureauRank.LOCAL,
        G.FIELD: BureauRank.LOCAL,
        G.CITY: BureauRank.CITY,
        G.HEARTH: BureauRank.HEARTH,
        G.SEA: BureauRank.PROVINCE,
        G.RUIN: BureauRank.LOCAL,
        G.BATTLEFIELD: BureauRank.LOCAL,
        G.MARSH: BureauRank.LOCAL,
        G.DESERT: BureauRank.PROVINCE,
        G.GLACIER: BureauRank.PROVINCE,
    },
)

SPIRIT_MOODS: Mapping[GeniusLocusKind, RuleRead] = total(
    GeniusLocusKind,
    {
        G.RIVER: lambda rules: rules.genius_loci.river_mood_rate,
        G.SPRING: lambda rules: rules.genius_loci.spring_mood_rate,
        G.LAKE: lambda rules: rules.genius_loci.lake_mood_rate,
        G.WELL: lambda rules: rules.genius_loci.well_mood_rate,
        G.SHORE: lambda rules: rules.genius_loci.shore_mood_rate,
        G.GROVE: lambda rules: rules.genius_loci.grove_mood_rate,
        G.FOREST: lambda rules: rules.genius_loci.forest_mood_rate,
        G.MOUNTAIN: lambda rules: rules.genius_loci.mountain_mood_rate,
        G.CAVE: lambda rules: rules.genius_loci.cave_mood_rate,
        G.CROSSROADS: lambda rules: rules.genius_loci.crossroads_mood_rate,
        G.WILDS: lambda rules: rules.genius_loci.wilds_mood_rate,
        G.FIELD: lambda rules: rules.genius_loci.field_mood_rate,
        G.CITY: lambda rules: rules.genius_loci.city_mood_rate,
        G.HEARTH: lambda rules: rules.genius_loci.hearth_mood_rate,
        G.SEA: lambda rules: rules.genius_loci.sea_mood_rate,
        G.RUIN: lambda rules: rules.genius_loci.ruin_mood_rate,
        G.BATTLEFIELD: lambda rules: rules.genius_loci.battlefield_mood_rate,
        G.MARSH: lambda rules: rules.genius_loci.marsh_mood_rate,
        G.DESERT: lambda rules: rules.genius_loci.desert_mood_rate,
        G.GLACIER: lambda rules: rules.genius_loci.glacier_mood_rate,
    },
)

OFFENCE_WEIGHTS: Mapping[SpiritOffence, RuleRead] = total(
    SpiritOffence,
    {
        SpiritOffence.POLLUTION: lambda rules: rules.genius_loci.pollution_weight,
        SpiritOffence.CLEARING: lambda rules: rules.genius_loci.clearing_weight,
        SpiritOffence.UNPAID: lambda rules: rules.genius_loci.unpaid_weight,
        SpiritOffence.TABOO: lambda rules: rules.genius_loci.taboo_weight,
        SpiritOffence.BLOODSHED: lambda rules: rules.genius_loci.bloodshed_weight,
        SpiritOffence.OVERHARVEST: lambda rules: rules.genius_loci.overharvest_weight,
        SpiritOffence.TRESPASS: lambda rules: rules.genius_loci.trespass_weight,
        SpiritOffence.NOISE: lambda rules: rules.genius_loci.noise_weight,
    },
)

WOODLAND_SPIRITS = frozenset({G.GROVE, G.FOREST})
GREAT_PLACES = frozenset({G.BATTLEFIELD, G.RUIN})

DOMAIN_FEEDINGS = total(
    Domain,
    {
        Domain.SEA: (E.AWE, E.FEAR),
        Domain.FIRE: (E.RAGE, E.AWE),
        Domain.EARTH: (E.CONTENTMENT, E.GRATITUDE),
        Domain.SKY: (E.AWE, E.HOPE),
        Domain.STORM: (E.FEAR, E.AWE),
        Domain.DEATH: (E.GRIEF, E.FEAR),
        Domain.LIFE: (E.JOY, E.LOVE),
        Domain.DREAM: (E.LONGING, E.AWE),
        Domain.TIME: (E.ANXIETY, E.LONGING),
        Domain.LIGHT: (E.HOPE, E.JOY),
        Domain.SHADOW: (E.FEAR, E.ANXIETY),
        Domain.WAR: (E.RAGE, E.PRIDE),
        Domain.CRAFT: (E.PRIDE, E.CONTENTMENT),
        Domain.KNOWLEDGE: (E.AWE, E.PRIDE),
        Domain.LOVE: (E.LOVE, E.LONGING),
        Domain.TRICKERY: (E.AMUSEMENT, E.ENVY),
        Domain.HUNT: (E.FEAR, E.PRIDE),
        Domain.PLANTS: (E.CONTENTMENT, E.HOPE),
        Domain.BONE: (E.GRIEF, E.FEAR),
        Domain.BLOOD: (E.RAGE, E.FEAR),
        Domain.SOUND: (E.JOY, E.AWE),
        Domain.STONE: (E.CONTENTMENT, E.PRIDE),
        Domain.ICE: (E.FEAR, E.LONELINESS),
        Domain.MADNESS: (E.DESPAIR, E.FEAR),
        Domain.TRADE: (E.ENVY, E.CONTENTMENT),
        Domain.ROAD: (E.LONGING, E.HOPE),
        Domain.PLAGUE: (E.FEAR, E.DESPAIR),
        Domain.HARVEST: (E.GRATITUDE, E.RELIEF),
        Domain.MOON: (E.LONGING, E.LONELINESS),
        Domain.SUN: (E.JOY, E.HOPE),
        Domain.STAR: (E.AWE, E.LONGING),
        Domain.LIES: (E.SHAME, E.ENVY),
        Domain.OATH: (E.GUILT, E.PRIDE),
        Domain.MEMORY: (E.GRIEF, E.LONGING),
        Domain.HUNGER: (E.DESPAIR, E.ENVY),
        Domain.GLASS: (E.AWE, E.ANXIETY),
        Domain.SALT: (E.GRIEF, E.SADNESS),
        Domain.ASH: (E.GRIEF, E.DESPAIR),
        Domain.BORDER: (E.FEAR, E.PRIDE),
        Domain.SLEEP: (E.RELIEF, E.CONTENTMENT),
        Domain.TECHNOLOGY: (E.PRIDE, E.AWE),
        Domain.MACHINES: (E.AWE, E.ANXIETY),
        Domain.CITIES: (E.PRIDE, E.LONELINESS),
        Domain.INDUSTRY: (E.PRIDE, E.BOREDOM),
        Domain.INFORMATION: (E.ANXIETY, E.AMUSEMENT),
        Domain.SPACE: (E.AWE, E.LONELINESS),
        Domain.SCIENCE: (E.AWE, E.PRIDE),
    },
)

SACRAMENT_GUARDS = total(
    SacramentKind,
    {
        SacramentKind.BIRTH_BLESSING: SacramentProtection.POSSESSION,
        SacramentKind.INITIATION: SacramentProtection.ROUTING,
        SacramentKind.MARRIAGE: SacramentProtection.UNREST,
        SacramentKind.LAST_RITES: SacramentProtection.ROUTING,
        SacramentKind.PURIFICATION: SacramentProtection.CURSE,
        SacramentKind.ORDINATION: SacramentProtection.POSSESSION,
        SacramentKind.PENANCE: SacramentProtection.FORTUNE,
        SacramentKind.COMMUNION: SacramentProtection.UNREST,
    },
)

SACRAMENT_COSTS: Mapping[SacramentKind, RuleRead] = total(
    SacramentKind,
    {
        SacramentKind.BIRTH_BLESSING: lambda rules: rules.sacraments.birth_blessing_cost,
        SacramentKind.INITIATION: lambda rules: rules.sacraments.initiation_cost,
        SacramentKind.MARRIAGE: lambda rules: rules.sacraments.marriage_cost,
        SacramentKind.LAST_RITES: lambda rules: rules.sacraments.last_rites_cost,
        SacramentKind.PURIFICATION: lambda rules: rules.sacraments.purification_cost,
        SacramentKind.ORDINATION: lambda rules: rules.sacraments.ordination_cost,
        SacramentKind.PENANCE: lambda rules: rules.sacraments.penance_cost,
        SacramentKind.COMMUNION: lambda rules: rules.sacraments.communion_cost,
    },
)


@dataclass(frozen=True)
class VisionSpec:
    weight: RuleRead
    asleep: bool = False
    public: bool = False


VISIONS: Mapping[VisionKind, VisionSpec] = total(
    VisionKind,
    {
        VisionKind.VISION: VisionSpec(lambda rules: rules.mystics.vision_weight),
        VisionKind.UNION: VisionSpec(lambda rules: rules.mystics.union_weight),
        VisionKind.VOICE: VisionSpec(lambda rules: rules.mystics.voice_weight),
        VisionKind.TRANCE: VisionSpec(lambda rules: rules.mystics.trance_weight),
        VisionKind.DREAM: VisionSpec(lambda rules: rules.mystics.dream_weight, asleep=True),
        VisionKind.ORACLE_SPEECH: VisionSpec(lambda rules: rules.mystics.oracle_speech_weight, public=True),
        VisionKind.SIGN: VisionSpec(lambda rules: rules.mystics.sign_weight, public=True),
    },
)

THEODICY_SUFFERING: Mapping[TheodicyCause, RuleRead] = total(
    TheodicyCause,
    {
        TheodicyCause.PLAGUE: lambda rules: rules.theodicy.plague_suffering,
        TheodicyCause.FAMINE: lambda rules: rules.theodicy.famine_suffering,
        TheodicyCause.DEFEAT: lambda rules: rules.theodicy.defeat_suffering,
        TheodicyCause.DISASTER: lambda rules: rules.theodicy.disaster_suffering,
        TheodicyCause.PERSECUTION: lambda rules: rules.theodicy.persecution_suffering,
        TheodicyCause.LONG_SEASON: lambda rules: rules.theodicy.long_season_suffering,
        TheodicyCause.LEADER_LOST: lambda rules: rules.theodicy.leader_lost_suffering,
        TheodicyCause.SCHISM: lambda rules: rules.theodicy.schism_suffering,
    },
)

STRATUM_MODELS = total(
    StratumKind,
    {
        StratumKind.REWARD: M.JUDGED_REALMS,
        StratumKind.PUNISHMENT: M.JUDGED_REALMS,
        StratumKind.COMMON: M.COMMON_REALM,
        StratumKind.DISSOLUTION: M.OBLIVION,
        StratumKind.BY_MANNER_OF_DEATH: M.REALM_BY_DEATH,
        StratumKind.BY_LINE: M.REALM_OF_LINE,
    },
)

STATE_MODELS = partial(
    AfterlifeState,
    {
        AfterlifeState.WANDERING: M.WANDERING,
        AfterlifeState.REBORN: M.REBIRTH,
        AfterlifeState.CONSUMED: M.OBLIVION,
        AfterlifeState.RELEASED: M.UNION,
    },
    without=(AfterlifeState.JUDGED, AfterlifeState.IN_REALM),
)

MODEL_STRATA = partial(
    AfterlifeModel,
    {
        M.JUDGED_REALMS: StratumKind.REWARD,
        M.COMMON_REALM: StratumKind.COMMON,
        M.REALM_BY_DEATH: StratumKind.BY_MANNER_OF_DEATH,
        M.REALM_OF_LINE: StratumKind.BY_LINE,
        M.OBLIVION: StratumKind.DISSOLUTION,
    },
    without=(M.REBIRTH, M.WANDERING, M.UNION, M.AMONG_LIVING),
)
REALM_MODELS = frozenset(model for model, kind in MODEL_STRATA.items() if kind is not StratumKind.DISSOLUTION)

DIVINATION_LAWS = partial(
    DivinationKind,
    {
        DivinationKind.DREAM_READING: NaturalLaw.DREAMS_ARE_REAL,
        DivinationKind.ORACLE: NaturalLaw.THE_DEAD_SPEAK,
        DivinationKind.HARUSPICY: NaturalLaw.THE_DEAD_SPEAK,
        DivinationKind.SPIRIT_CONSULTATION: NaturalLaw.THE_DEAD_SPEAK,
        DivinationKind.SCRYING: NaturalLaw.DREAMS_ARE_REAL,
    },
    without=(
        DivinationKind.AUGURY,
        DivinationKind.ASTROLOGY,
        DivinationKind.LOTS,
        DivinationKind.EARTH_SIGNS,
        DivinationKind.NUMEROLOGY,
        DivinationKind.BODY_READING,
    ),
)

DIVINATION_ACCURACY: Mapping[DivinationKind, RuleRead] = total(
    DivinationKind,
    {
        DivinationKind.AUGURY: lambda rules: rules.divination.augury_accuracy,
        DivinationKind.HARUSPICY: lambda rules: rules.divination.haruspicy_accuracy,
        DivinationKind.ASTROLOGY: lambda rules: rules.divination.astrology_accuracy,
        DivinationKind.ORACLE: lambda rules: rules.divination.oracle_accuracy,
        DivinationKind.LOTS: lambda rules: rules.divination.lots_accuracy,
        DivinationKind.DREAM_READING: lambda rules: rules.divination.dream_reading_accuracy,
        DivinationKind.SCRYING: lambda rules: rules.divination.scrying_accuracy,
        DivinationKind.SPIRIT_CONSULTATION: lambda rules: rules.divination.spirit_consultation_accuracy,
        DivinationKind.EARTH_SIGNS: lambda rules: rules.divination.earth_signs_accuracy,
        DivinationKind.NUMEROLOGY: lambda rules: rules.divination.numerology_accuracy,
        DivinationKind.BODY_READING: lambda rules: rules.divination.body_reading_accuracy,
    },
)
