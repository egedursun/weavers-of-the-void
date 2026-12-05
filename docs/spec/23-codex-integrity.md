# 23 — Codex integrity: four defect classes closed for good

Status: approved plan, 2026-12-05. Not started.

## 0. Why this spec exists

A fresh information-age universe ("Quality Probe", Haiku 5.5, three LLM epochs, commit 10c880e42) measured 0.00, 0.31 and 0.27 Codex findings per thousand lines (0.00, ~0.26 and ~0.24 once scanner false alarms are removed). The remaining real findings fall into four classes. Each class had been patched case by case during the Codex loop and kept coming back, because no fix closed the class and no guard stopped it from returning. This spec closes each class at its root, adds a mechanical guard for each, and defines when the work is done.

Existing worlds are test worlds; nothing in this spec repairs old records. Every change applies to what the engine writes from now on.

### 0.1 Measurement

- Scanner: `loop-scratch/scan_full.py` (outside the repo). Rate = distinct findings of the epoch outside the `I.*` classes, divided by the history lines of that epoch, times 1000.
- Probe run: `loop-scratch/fresh_probe.py` (genesis: small cosmos, one sun, information age, magic 50, danger 70, four peoples, chaotic storyteller, made minds 40, information reach 60), then `loop-scratch/probe_round.sh` once per epoch.

## 1. Class A — a happening told twice

### 1.1 Root cause (verified)

`record_transformation` (`engine/transform/record.py`) tells its own happening unless it is given `told=`. Of its 20 callers only one passes `told=`. A caller that also records its own happening for the same event tells it twice. In the probe world: a famous mortal's spirit is told by `mortal.spirit` ("The spirit of X rose among the ancestors", year 60) and again by `transform.spirit_rising` ("X died and rose again as the spirit Y", year 62), eleven times. The second line also claims a death at a year when no one died; the death was in year 52. `transform.city_state` and `polity.founded` tell the same founding twice (four times).

### 1.2 Changes

- A1. `told` becomes a required keyword of `record_transformation` (no default). Every caller decides: pass the incident of its own telling, or `None` when the transformation is the only telling.
- A2. Callers that record their own happening for the same event call it first and pass its incident as `told`: `_leave_spirit` (`engine/lifecycle/mortal_death.py`), the city-state founding (`engine/polity/formation.py`) and every other caller found in A1.
- A3. The `transform.spirit_rising` template no longer asserts a death at the moment of the rising.

### 1.3 Guard

- A4. The type rule of A1: mypy rejects a call without `told`. Transformations are written only through `record_transformation` (verified; the integrity backfill in `services/integrity/transformations.py` is the only other writer of `TransformationRow`).

### 1.4 Tests

- A5. A famous mortal's death that leaves a spirit produces exactly one happening that names the spirit (fails on the current code).
- A6. A city-state founding produces one happening.

## 2. Class B — identical lines in one year

### 2.1 Root causes (verified)

- `council.task` (`engine/polity/council.py`, `choose`): a mortal who holds several ambassador offices, one per foreign realm, tells "X, ambassador of R, took up a task: promote trade." once per office. The office's target realm is neither recorded nor told, so the lines are identical.
- `unit.honoured` (`engine/military/w52_war.py`, `honour_army`, naming in `engine/honours/units.py` `name_unit`): two unit rows raised from the same origin are named alike ("X of Kasirin" twice), so the honours of two different units read as one line told twice.

### 2.2 Changes

- B1. `council.task` records the office's target (`task_target_node_id` or the office's `target_entity_id`) as a role and tells it ("…, ambassador of R to T, …").
- B2. A new named unit takes a name no other named unit holds; a name already held gets the next ordinal (II, III, …), as node names do.

### 2.3 Guard

- B3. A whole-epoch test on the stirred cosmos (`tests/engine/core/stirring.py`, every chance certain): no two incidents of one epoch share the same year, the same rendered text and the same participants, unless the kind is `repeatable` in the catalogue. Each kind marked `repeatable` states why the same line can rightly happen twice in one year.

### 2.4 Tests

- B4. One mortal with two ambassador offices tells two different lines.
- B5. Two units raised from the same origin get different names, and their honours read as two different lines.

## 3. Class C — the ended are written to

### 3.1 Root cause (verified)

The ended guard (`db/write_guard.py` `EndedGuard`, `engine/interconnect/ended.py`, `db/profile_guard.py`) exists but has four holes:

1. It knows only nodes ended before the current epoch (`end_epoch < epoch`). A mortal who dies in an epoch is unguarded for the rest of that epoch.
2. It only reverts updates of existing rows; new rows (`state.pending`) pass unchecked.
3. It sees 212 profile tables and five registered holder columns, out of 896 tables that hold a node column.
4. It reverts silently with a counter; no test fails, so the steps that cause the writes were never found. `tests/engine/core/test_ended_stay_still.py` checks only updates of nodes ended in an earlier epoch.

Writes found in the probe world that treat the dead as living (all same-epoch deaths, all through the holes above): a right claimed for a dead author (`engine/crafts/rights.py` `claim_works`, also rites and `claim_recipes`; `house_of` returns a dissolved house or the dead maker), housework done by a dead household head (daily life), a dead mortal summoned as the accused of a trial gathering, a dream setup opened for a dead subject (arcs), a secret held by a dead mortal (intrigue survey), patronage ties of the dead changing strength and role and raising the dead's renown (patronage).

Writes found that are rightly about the dead and must stay allowed: the dead as `mourned` at a funeral gathering, historians' stances on the dead, renown after death, a posthumous name, robbery of a grave, the end of oaths, gifts, plans, quests, schemes and ideas when their party dies, rumours and collections that speak of the dead.

### 3.2 Changes

- C1. One catalogue (`catalog/ended_columns.py`) classifies every node column of every table, every incident role and every bond kind:
  - columns: `self` (the sole primary key of a node's own profile; the existing profile guard keeps it, with `LASTING` columns allowed), `about` (may name an ended node: the subject of a memory, a mourning, a grave or a history, a predecessor, an origin, a cause, a killer, a place, a world, a language), `keep` (the doer of a past act kept on a living row: maker, author, founder, inventor, issuer; existing values stay, no write may make it name an ended node) and `living` (an actor, holder, owner, doer, member or party) with its settlement when the node ends: `delete`, `vacate` (set to none), `close` (the table's end marker set), `inherit` (to the living heir, else none) or `freeze` (on a relation row, one whose primary key spans several columns or whose table holds ties, members, links, seats, guests or parties, the row stays as it was and only its end marker may change or the row be deleted; on any other row the column simply stays);
  - every table of append-only histories (the registry `scripts/check_control.py` reads) is `about` throughout;
  - roles: `living` (actor, leader, holder, giver, receiver, doer, accused, guest that attends, …) or `about` (subject, victim, predecessor, mourned, deceased, and the opponent and target a happening may itself end, …), total over `IncidentRole`;
  - bonds: a bond kind that does not outlive its party (`catalog/affairs.py` `OUTLIVES`) is `living`.
  Rules by column name decide most columns; explicit entries decide the rest; a column no rule or entry decides is unclassified.
- C2. Settlement at the end. `retire` (`engine/primitives/records.py`) and `die` (`engine/lifecycle/mortal_death.py`), the two ways a node ends, settle every `living` column that names it by its settlement, inside the ending flow and after heirs have taken what passes to them. The hand lists of `engine/lifecycle/affairs.py` (`AFFAIRS`, `SEATS`, `BOUND`, `drop_holdings_of_the_ended`) become entries of the catalogue, and `affairs_of_the_ended` settles from the catalogue whatever ended outside those flows. Status is set to ended only through `EntityRepository.set_status`; the four direct assignments (`route_control`, `record_keepers/legacy`, `divine/avatars`) go through it.
- C3. The guard at flush covers every node column of every table, for inserts and updates alike, from the moment a node's ended status is written (the guard's ended set grows in `set_status`): no write may make a `living` or `keep` column name an ended node; on a relation row whose `living` column names an ended node only its end marker (ended or closed epoch, an ending state) may change, or the row be deleted; a new active bond of a `living` kind may not name an ended node. The ending flows (`ENDING_STEPS`, `closing_the_ended()`, `retire`, `die`) are exempt.
- C3b. `record()` refuses a happening that puts an ended node in a `living` role, so no line tells the dead acting.
- C4. In tests every refusal fails the test, through a conftest guard like the existing ones; a test that writes to the ended on purpose is marked. In a live world the guard refuses the write and counts it.
- C5. The god's levers are exempt: the god may edit every value, the dead included (rule 6). Son and mortal tools run under the guard. A tool whose purpose concerns the dead (raising, summoning, speaking with the dead) is marked as such in its catalogue entry. `tests/tools/every_son_tool.py` and `every_mortal_tool.py` gain a case that aims each tool at a dead target and expects a refusal or the marked behaviour.
- C6. Root fixes for every step the guard stops in the stirred cosmos, the god-control run, the eager epochs, every tool and every lever: the step stops choosing ended nodes, or the catalogue gains the settlement that removes what the step tripped on. The six steps of 3.1 are the first: rights (author, inventor, origin and house must be living; none living means no right), housework, the trial's accused, dream setups, secrets, patronage.
- C7. The ended are every node whose status is in `ENDED_STATUSES` (dead, destroyed): mortals, communities, factions, armies, items, routes, laws, every other entity.

### 3.3 Guards

- C8. A test fails when a node column of any table, an incident role or a bond kind is not classified (C1). A new table cannot be added without classifying its node columns.
- C8b. A source check fails when code sets an entity's status to an ended value anywhere but `EntityRepository.set_status`.
- C9. The guard of C3 and C4 itself.
- C10. `tests/engine/core/test_ended_stay_still.py` widens to same-epoch ends and to inserts.

### 3.4 Tests

- C11. Each hole of 3.1 has a test that fails on the current code: a death and a later write in the same epoch, an insert naming the dead, a write to an unregistered table, a refusal that fails a test.
- C12. A right for the work of a dead author goes to the living house or is not claimed.
- C13. A death settles the dead's offices, household places, ties and holdings at once.

## 4. Class D — a line that leaves out who took part

### 4.1 Root cause (verified)

- 1,588 of the 4,598 incident kinds declare at least one role that their template never names (2,262 role places). The engine records a mortal in such a role, and the chronicle line, the book's chronicle and the lines the model reads leave that mortal out ("Zemurin came to pass in Kamar" does not say who was crowned). In the probe world: tournament opponents (142), healers (57), judges and advocates (54), the crowned (18), leaders of a battle, a debate's actor, a crisis's leader.
- 53 kinds name only the first members of a many-role (`{subject[0]}`, `{subject[1]}`), so the third member of the role is left out.
- The Codex entry already adds the entry's own role (" · as actor") and lists every other participant with its role ("with judge X"), so the entry itself loses nothing; the plain line does.
- `record()` (`engine/recording/record.py` `typed_roles`) already refuses any role a kind does not declare, except the knowers (`teller`, `witness`). A rule on declared roles therefore covers every line.

### 4.2 Changes

- D1. Every declared role is named in its template, as an optional place where the role is optional. One table of plain connectives per role (before the judge #, against #, led by #, with #, for #, …) is used for the places added; wording follows rule 2 (plain verbs and nouns, no imagery, no figurative words).
- D2. A role that does not belong in its line is removed from the kind and from the code that records it, and told by the happening it belongs to (the heir in a natural death belongs to the inheritance).
- D3. A many-role is named whole; a crowd beyond the catalogue's named limit is told by its count.
- D4. Roles that stand for a crowd at the happening (`witness`, `teller`, `guest`, `member`) are listed, with the reason, in one closed exemption set; the Codex entry already names their part.
- D5. Every changed template is read in full against rule 2, recorded in the text ledger (`scripts/check_text_ledger.py --record`) and passes `scripts/check_prompt_bias.py`.

### 4.3 Guard

- D6. A whole-catalogue test: every declared role outside the exemption set of D4 appears in its kind's template, and a many-role is named whole. A new kind cannot be added with a role its line leaves out.

### 4.4 Tests

- D7. A trial names its judge and advocate; a tournament names its opponent; a coronation names the crowned; a tending names its healer; a battle names its leaders.
- D8. A happening with three members of a many-role names all three.

## 5. Measurement fidelity

The scanner must neither miss a real finding nor count a false one.

- E1. A death told as "X died N years after their birth, at a bodily age of A" is read as a death (today the scanner takes the death year from the next line that says "died", so a spirit's rising becomes a second death and the header age and the wake look wrong).
- E2. "withdrawal to religion" is not an addiction.
- E3. The loss of a dead owner's hoard and the spread of knowledge of a dead mortal's true name are after-death work (`I.after_death_work`), not changes to the dead.
- E4. Every earlier finding of the probe world is read again with the corrected scanner; no real finding may disappear.

## 6. Done

- F1. Every change above has a test that fails on the current code and passes on the new.
- F2. The guards A4, B3, C8–C10 and D6 run in the commit gate.
- F3. The full gate passes (on a failure only the failing tests run again), then commit, push, deploy to Docker prov.
- F4. A new Haiku universe built as in 0.1 lives three epochs and is measured. Done when:
  - classes A, B, C and D each count zero findings in every epoch;
  - the rate is below 0.1 per thousand lines in every epoch.
  Any finding left is fixed at its root and the measurement is run again.

## 7. Order

1. Class A (section 1).
2. Class B (section 2).
3. Class C (section 3).
4. Class D (section 4).
5. Measurement fidelity (section 5).
6. Done (section 6).

## 8. Working rules (user, 2026-12-05)

- G1. Every item of sections 1 to 5 is built before any test runs. Static checks (ruff, mypy, import layers, the source-rule scripts) may run while building; pytest, the gate and probe epochs may not.
- G2. When every item is built, the tests run once: the new tests, the guards, then the full gate.
- G3. A failure is analysed again and fixed at its root. After a fix only the failing, broken or unfixed tests run again, never the whole set.
- G4. No subagents: the work is done in one session, by hand.
- G5. A monitor wakes the session every 15 minutes for 24 hours (from 2026-12-05 03:00 local) so the work never stops unintentionally.
- G6. Nothing of this spec is deferred, warned about or left half done; the work ends only when section 6 holds.
