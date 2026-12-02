import pytest

from aerona.domain.enums.domain import Domain
from aerona.engine.context import TickContext
from aerona.engine.lore import rites
from tests.engine.core.factories import CoreWorld, mortal


async def test_a_wizard_whose_god_gives_only_a_hostile_school_still_has_a_gentle_one_to_work(
    ctx: TickContext, world: CoreWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    caster = await mortal(ctx.session, "Hedra", world, world.regions[0].id)

    async def fiery(_ctx: TickContext, _caster: object) -> list[Domain]:
        return [Domain.FIRE]

    monkeypatch.setattr(rites, "patron_domains", fiery)
    schools = await rites.schools_for(ctx, caster)
    assert rites.DOMAIN_SCHOOLS[Domain.FIRE][0] == schools[0]
    assert any(rites.fits(school, hostile=False, protective=False) for school in schools)
