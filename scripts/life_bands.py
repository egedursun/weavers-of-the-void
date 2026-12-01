import json
import sqlite3
import sys
from pathlib import Path

BANDS = json.loads((Path(__file__).resolve().parent.parent / "docs" / "spec" / "13-life-bands.json").read_text())["bands"]


def one(c, sql):
    row = c.execute(sql).fetchone()
    return float(row[0] or 0) if row else 0.0


def table(c, name):
    return c.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone() is not None


def measure(path, epoch):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    canon = "status='canon'"
    worlds = max(1, one(c, f"select count(*) from entities where entity_type='world' and {canon}") or one(c, "select count(*) from worlds"))
    mortals = max(1, one(c, f"select count(*) from entities where entity_type='mortal' and {canon}"))
    towns = max(1, one(c, f"select count(*) from entities where entity_type='settlement' and {canon}"))
    realms = one(c, f"select count(*) from entities where entity_type='polity' and {canon}")
    ruled = one(c, f"select count(*) from offices o join entities p on p.id=o.polity_entity_id join entities m on m.id=o.holder_entity_id where o.kind='ruler' and p.{canon} and m.{canon}")
    moods = dict(c.execute(f"select p.mood, count(*) from mortal_profiles p join entities e on e.id=p.entity_id where e.{canon} group by 1").fetchall())
    alive = max(1, sum(moods.values()))
    live_powers = c.execute(f"select p.state, count(*) from powers p join entities e on e.id=p.holder_node_id where e.{canon} group by 1").fetchall()
    powers = dict(live_powers)
    per_epoch = max(1, epoch)
    v = {
        "ruled_realm_share_pct": 100 * ruled / realms if realms else 100.0,
        "content_or_better_share_pct": 100 * (moods.get("content", 0) + moods.get("elated", 0)) / alive,
        "unhappy_or_worse_share_pct": 100 * (moods.get("unhappy", 0) + moods.get("miserable", 0)) / alive,
        "active_power_share_pct": 100 * (powers.get("active", 0) + powers.get("strained", 0)) / max(1, sum(powers.values())) if powers else 0.0,
        "wizards_per_hundred_mortals": 100 * one(c, f"select count(*) from entity_flags f join entities e on e.id=f.entity_id where f.flag='wizard' and e.{canon}") / mortals,
        "species_per_world": one(c, f"select count(*) from entities where entity_type='species' and {canon}") / worlds,
        "plant_species_per_world": one(c, f"select count(*) from species_profiles s join entities e on e.id=s.species_entity_id where s.species_class='plant' and e.{canon}") / worlds,
        "beasts_per_world": one(c, f"select count(*) from entities where entity_type='beast' and {canon}") / worlds,
        "brands_per_town": one(c, "select count(*) from brands") / towns,
        "labour_disputes_per_epoch": one(c, "select count(*) from labour_disputes") / per_epoch,
        "constructions_finished_per_epoch": one(c, "select count(*) from incidents where kind = 'structures.finished'") / per_epoch,
        "deepened_branches_per_epoch": one(c, "select count(*) from incidents where kind = 'knowledge.deepened'") / per_epoch,
        "wars_per_epoch": one(c, "select count(*) from wars") / per_epoch,
        "treaties_per_realm": (one(c, "select count(*) from treaty_profiles where status = 'in_force'") if table(c, "treaty_profiles") else 0) / max(1, realms),
        "wills_per_epoch": (one(c, "select count(*) from wills") if table(c, "wills") else 0) / per_epoch,
        "heroquests_per_epoch": (one(c, "select count(*) from heroquests") if table(c, "heroquests") else 0) / per_epoch,
        "mean_knowledge_level": one(c, "select avg(level) from holder_levels"),
        "factions_per_town": one(c, f"select count(*) from entities where entity_type='faction' and {canon}") / towns,
        "schemes_per_epoch": one(c, "select count(*) from schemes") / per_epoch,
        "designs_per_epoch": one(c, "select count(*) from workshop_designs") / per_epoch,
        "works_abandoned_share_pct": 100 * one(c, "select count(*) from structure_profiles where construction_state = 'abandoned'") / max(1, one(c, "select count(*) from structure_profiles")),
        "learned_per_epoch": one(c, "select count(*) from incidents where kind = 'knowledge.learned'") / per_epoch,
    }
    if not one(c, "select count(*) from holder_levels where branch='magic' and level > 0"):
        v.pop("wizards_per_hundred_mortals")
    out = 0
    for band in BANDS:
        name, low, high = band["metric"], band["low"], band["high"]
        if name not in v:
            print(f"n/a {name} (no community knows magic)")
            continue
        value = v[name]
        mark = "ok " if low <= value <= high else "OUT"
        out += mark == "OUT"
        print(f"{mark} {name} = {value:.2f} [{low}, {high}]")
    print(f"life bands outside: {out} of {len(BANDS)}")


if __name__ == "__main__":
    measure(sys.argv[1], int(sys.argv[2]))
