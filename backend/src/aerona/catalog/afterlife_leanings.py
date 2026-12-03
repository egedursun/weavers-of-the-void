from aerona.core.total import total
from aerona.domain.enums.mind import ValueAxis as V
from aerona.domain.enums.sacred import AfterlifeModel as A

HIGH = 1
LOW = -1

AFTERLIFE_LEANINGS = total(
    A,
    {
        A.JUDGED_REALMS: ((V.LAW, HIGH), (V.HIERARCHY, HIGH), (V.TRUTH, HIGH)),
        A.COMMON_REALM: ((V.MERCY, HIGH), (V.DEATH, LOW)),
        A.REALM_BY_DEATH: ((V.MARTIAL, HIGH), (V.HONOUR, HIGH), (V.DEATH, HIGH)),
        A.REALM_OF_LINE: ((V.KINSHIP, HIGH), (V.FAMILY, HIGH)),
        A.REBIRTH: ((V.SUPERSTITION, HIGH), (V.NATURE, HIGH)),
        A.WANDERING: ((V.SUPERSTITION, HIGH), (V.LAW, LOW)),
        A.UNION: ((V.NATURE, HIGH), (V.KNOWLEDGE, HIGH)),
        A.OBLIVION: ((V.PIETY, LOW), (V.SUPERSTITION, LOW)),
        A.AMONG_LIVING: ((V.TRADITION, HIGH), (V.LOYALTY, HIGH)),
    },
)
