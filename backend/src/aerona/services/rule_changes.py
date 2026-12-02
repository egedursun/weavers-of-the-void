from collections.abc import Callable, Sequence

from aerona.db.repositories.cosmos import CosmosRepository, rules_from_snapshot
from aerona.db.session import Database
from aerona.events.bus import EventBus
from aerona.events.kinds import EventKind
from aerona.rules.model import RuleDescriptor
from aerona.rules.snapshot import with_value
from aerona.services.container import Services
from aerona.services.rules import RulesService


class RuleDesk:
    def __init__(self, rules: RulesService, database: Database, bus: EventBus, discovering: Callable[[], bool]) -> None:
        self.rules = rules
        self.database = database
        self.bus = bus
        self.discovering = discovering

    def find(self, namespace: str, key: str) -> RuleDescriptor | None:
        return next((item for item in self.rules.catalog() if item.namespace == namespace and item.key == key), None)

    async def change(self, namespace: str, key: str, value: float | None) -> RuleDescriptor:
        descriptor = await (self.rules.reset_value(namespace, key) if value is None else self.rules.set_value(namespace, key, value))
        await self.settle({"namespace": namespace, "key": key}, [(namespace, key)])
        return descriptor

    async def settle(self, payload: dict[str, str], changed: Sequence[tuple[str, str]] = (), *, reset_all: bool = False) -> None:
        if not self.discovering():
            async with self.database.write() as session:
                repository = CosmosRepository(session)
                cosmos = await repository.get()
                if cosmos is not None:
                    kept = self.rules.current if reset_all else rules_from_snapshot(cosmos.rules_snapshot)
                    for namespace, key in changed:
                        kept = with_value(kept, namespace, key, getattr(getattr(self.rules.current, namespace), key))
                    await repository.store_rules(kept)
        self.bus.publish(EventKind.RULES_CHANGED, payload)


def rule_desk(services: Services) -> RuleDesk:
    return RuleDesk(services.rules, services.database, services.bus, lambda: services.application.discovery.active)
