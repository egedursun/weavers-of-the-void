import importlib
import re
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend" / "src"))

REGISTRY = "backend/src/aerona/rules/registry"
CLASS = re.compile(r"^class (\w+)\b")
FIELD = re.compile(r"^\s+(\w+): [\w\[\], |]+ = (?:rule|span)\(\s*(-?[0-9][0-9_]*(?:\.[0-9_]+)?)\s*,")


def literals(text: str) -> dict[tuple[str, str], float]:
    found: dict[tuple[str, str], float] = {}
    owner = ""
    for line in text.splitlines():
        heading = CLASS.match(line)
        if heading:
            owner = heading.group(1)
            continue
        value = FIELD.match(line)
        if value and owner:
            found[(owner, value.group(1))] = float(value.group(2).replace("_", ""))
    return found


def committed(base: str) -> dict[tuple[str, str], float]:
    names = subprocess.run(["git", "ls-tree", "--name-only", base, f"{REGISTRY}/"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    found: dict[tuple[str, str], float] = {}
    for name in names:
        if name.endswith(".py"):
            found |= literals(subprocess.run(["git", "show", f"{base}:{name}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    return found


def current() -> dict[tuple[str, str], float]:
    found: dict[tuple[str, str], float] = {}
    for path in sorted((ROOT / REGISTRY).glob("*.py")):
        found |= literals(path.read_text())
    return found


def namespaces(rules: type) -> dict[str, list[str]]:
    owners: dict[str, list[str]] = {}
    for item in fields(rules):
        kind = item.type if isinstance(item.type, str) else getattr(item.type, "__name__", "")
        owners.setdefault(str(kind), []).append(item.name)
    return owners


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    rules = importlib.import_module("aerona.rules.registry").Rules
    retuned = importlib.import_module("aerona.services.integrity.retuned_rules").RETUNED
    before, after = committed(base), current()
    owners = namespaces(rules)
    defaults = rules()
    missing: list[str] = []
    for (owner, name), old in sorted(before.items()):
        new = after.get((owner, name))
        if new is None or new == old:
            continue
        for namespace in owners.get(owner, []):
            now = float(getattr(getattr(defaults, namespace), name))
            if retuned.get((namespace, name)) != (old, now):
                missing.append(f"{namespace}.{name}: {old:g} -> {now:g} is not in RETUNED of services/integrity/retuned_rules.py")
    for line in missing:
        print(line)
    print(f"retuned rules: {len(missing)} missing")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
