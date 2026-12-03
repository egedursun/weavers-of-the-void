from aerona.core.total import total
from aerona.domain.enums.intimacy import NormStance as S

STANCE_LIFT = total(
    S,
    {
        S.FORBIDDEN: -3,
        S.DISCOURAGED: -1,
        S.TOLERATED: 0,
        S.ACCEPTED: 1,
        S.HONOURED: 2,
        S.EXPECTED: 3,
    },
)
