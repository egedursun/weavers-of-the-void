from collections.abc import Mapping
from types import MappingProxyType

from aerona.core.total import total
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.powers import GiftedStance, PowerOrigin, PowerState, RestrictionKind, SourceLawLevel, SourceLocus, SourceRenewal, TideCycle

R = RestrictionKind
N = SourceRenewal
L = SourceLocus

RENEWAL_BOUNDS: Mapping[SourceRenewal, RestrictionKind | None] = total(
    SourceRenewal,
    {
        N.REST: None,
        N.TIME: None,
        N.SEASON: R.ONLY_AT_TIME,
        N.SKY_CYCLE: R.ONLY_AT_TIME,
        N.WORSHIP: R.FORBIDDEN_ACT,
        N.FEEDING: R.PRICE_EACH_USE,
        N.TAKING: R.MUST_TOUCH,
        N.VOWS_KEPT: R.SPOKEN_VOW,
        N.RETURN_TO_PLACE: R.ONLY_IN_PLACE,
        N.OFFERING: R.PRICE_EACH_USE,
        N.NONE: None,
    },
)

LOCUS_BOUNDS: Mapping[SourceLocus, RestrictionKind | None] = total(
    SourceLocus,
    {
        L.SELF: None,
        L.OTHERS: R.MUST_TOUCH,
        L.PLACE: None,
        L.SKY: None,
        L.SURROUNDINGS: None,
        L.MADE_THINGS: R.ONLY_WITH_TOKEN,
        L.PATRON: None,
        L.BOND: R.ONLY_IN_COMPANY,
        L.STORY: R.MUST_BE_SEEN,
        L.VOID: None,
        L.SUBSTANCE: R.ONLY_WITH_TOKEN,
        L.LIFE: None,
        L.DEATH: None,
        L.DREAM: None,
        L.EMOTION: None,
        L.MEMORY: None,
        L.NAME: R.ONLY_BY_NAME,
    },
)

PLACED_BOUNDS = frozenset({R.ONLY_IN_PLACE})

RENEWAL_TIDES: Mapping[SourceRenewal, TideCycle | None] = total(
    SourceRenewal,
    {
        N.REST: None,
        N.TIME: None,
        N.SEASON: TideCycle.SEASON,
        N.SKY_CYCLE: TideCycle.SKY,
        N.WORSHIP: None,
        N.FEEDING: None,
        N.TAKING: None,
        N.VOWS_KEPT: None,
        N.RETURN_TO_PLACE: None,
        N.OFFERING: None,
        N.NONE: None,
    },
)

SKY_TIDE = TideCycle.SKY

TENET_STANCES: Mapping[TenetKind, GiftedStance] = MappingProxyType(
    {TenetKind.ANTI_MAGIC: GiftedStance.FORBIDDEN, TenetKind.SANCTIFIED_MAGIC: GiftedStance.SACRED}
)

STANCE_LAWS: Mapping[GiftedStance, SourceLawLevel | None] = total(
    GiftedStance,
    {
        GiftedStance.SACRED: SourceLawLevel.FREE,
        GiftedStance.TOOL: SourceLawLevel.TAXED,
        GiftedStance.FORBIDDEN: SourceLawLevel.BANNED,
        GiftedStance.SUSPECT: SourceLawLevel.LICENSED,
        GiftedStance.SILENT: None,
        GiftedStance.PITIED: None,
    },
)

WIELDING = frozenset({PowerState.ACTIVE, PowerState.STRAINED})

ORIGIN_LOCI: Mapping[PowerOrigin, SourceLocus | None] = total(
    PowerOrigin,
    {
        PowerOrigin.BORN: L.SELF,
        PowerOrigin.AWAKENED: L.SELF,
        PowerOrigin.BLOODLINE: L.SELF,
        PowerOrigin.EXPOSURE: L.PLACE,
        PowerOrigin.GRANTED: L.PATRON,
        PowerOrigin.BARGAIN: L.PATRON,
        PowerOrigin.BONDED: L.BOND,
        PowerOrigin.MADE: L.MADE_THINGS,
        PowerOrigin.HELD: L.MADE_THINGS,
        PowerOrigin.GROWN: L.LIFE,
        PowerOrigin.DISCIPLINE: None,
        PowerOrigin.TRANSFER: None,
    },
)
