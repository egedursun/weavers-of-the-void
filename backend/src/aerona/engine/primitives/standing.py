from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.entity import ENDED_STATUSES, MortalRole
from aerona.rules.registry import Rules


async def still_standing(session: AsyncSession, node_id: int | None) -> bool:
    if node_id is None:
        return False
    entity = await session.get(EntityRow, node_id)
    return entity is None or entity.status not in ENDED_STATUSES


def alive_in_year(year: int) -> ColumnElement[bool]:
    died_later = and_(EntityRow.status.in_(sorted(ENDED_STATUSES)), func.json_extract(EntityRow.stats, "$.death_year") >= year)
    return or_(EntityRow.status.not_in(sorted(ENDED_STATUSES)), died_later)


def ended_ids() -> Select[int]:
    return select(EntityRow.id).where(EntityRow.status.in_(sorted(ENDED_STATUSES)))


def role_status(rules: Rules, role: MortalRole) -> int:
    table = rules.needs
    statuses = {
        MortalRole.RULER: table.status_ruler,
        MortalRole.HERO: table.status_hero,
        MortalRole.CHOSEN: table.status_chosen,
        MortalRole.SAINT: table.status_saint,
        MortalRole.SWORN_WARRIOR: table.status_sworn_warrior,
        MortalRole.PRIEST: table.status_priest,
        MortalRole.SEER: table.status_seer,
        MortalRole.CAPTAIN: table.status_captain,
        MortalRole.SAGE: table.status_sage,
        MortalRole.MERCHANT: table.status_merchant,
        MortalRole.HEALER: table.status_healer,
        MortalRole.SCRIBE: table.status_scribe,
        MortalRole.ARTISAN: table.status_artisan,
        MortalRole.WARRIOR: table.status_warrior,
        MortalRole.EXPLORER: table.status_explorer,
        MortalRole.HUNTER: table.status_hunter,
        MortalRole.APPRENTICE: table.status_apprentice,
        MortalRole.FARMER: table.status_farmer,
        MortalRole.COMMONER: table.status_commoner,
        MortalRole.BANDIT: table.status_bandit,
        MortalRole.OFFICER: table.status_officer,
        MortalRole.SPY: table.status_spy,
        MortalRole.SCIENTIST: table.status_scientist,
        MortalRole.ENGINEER: table.status_engineer,
        MortalRole.PILOT: table.status_pilot,
        MortalRole.PHYSICIAN: table.status_physician,
        MortalRole.JOURNALIST: table.status_journalist,
        MortalRole.EXECUTIVE: table.status_executive,
    }
    return statuses.get(role, table.unknown_pressure)
