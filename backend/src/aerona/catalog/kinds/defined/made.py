from aerona.catalog.kinds.definition import Defined
from aerona.core.total import total
from aerona.domain.enums.made import AugmentMake, Authenticity, RealmPurpose, RelicUse, ReplicatorOutput, SurveillanceFocus

AUGMENT_MAKE = total(
    AugmentMake,
    {
        AugmentMake.MADE: Defined(
            "Made",
            checked_by=("catalog.life.made.MAKE_UPKEEP", "engine.made.backfill.prostheses"),
            used_by=(
                "db.tables.made.AugmentRow",
                "engine.augments.make_known",
                "engine.made.backfill.prostheses",
                "services.player.minds.AugmentDraft",
                "tools.mortal.minds.InstallAugmentInput",
            ),
        ),
        AugmentMake.RITE_BOUND: Defined("Rite-bound", checked_by=("catalog.life.made.MAKE_UPKEEP",), used_by=("engine.augments.make_known",)),
        AugmentMake.GROWN: Defined("Grown", checked_by=(), used_by=("engine.augments.make_known", "engine.living.grown.grow_organ")),
        AugmentMake.POWER_BOUND: Defined(
            "Power-bound", checked_by=("catalog.life.made.MAKE_UPKEEP", "engine.augments.keep_one"), used_by=("engine.augments.make_known",)
        ),
    },
)

AUTHENTICITY = total(
    Authenticity,
    {
        Authenticity.GENUINE: Defined(
            "Genuine",
            checked_by=("engine.made.trust.tend",),
            used_by=(
                "db.tables.collective.AccountRow",
                "engine.collective.accounts.record",
                "engine.made.trust.find_forgeries",
                "engine.reckoning.measures.testify",
                "tools.mortal.minds.publish",
            ),
        ),
        Authenticity.ALTERED: Defined(
            "Altered",
            checked_by=(),
            used_by=("engine.leader_cults.cults.chronicle", "engine.made.intrusion.land", "engine.made.trust.FALSE", "engine.powers.effects.alter_record"),
        ),
        Authenticity.FORGED: Defined(
            "Forged",
            checked_by=(),
            used_by=("engine.made.intrusion.land", "engine.made.trust.FALSE", "services.player.minds.RecordMark", "tools.mortal.minds.forge_record"),
        ),
        Authenticity.GENERATED: Defined("Generated", checked_by=(), used_by=("engine.made.trust.FALSE",)),
        Authenticity.UNKNOWN: Defined("Unknown", checked_by=("engine.made.trust.find_forgeries",), used_by=("engine.collective.accounts.record",)),
    },
)

REALM_PURPOSE = total(
    RealmPurpose,
    {
        RealmPurpose.DWELLING: Defined(
            "Dwelling",
            checked_by=(),
            used_by=(
                "db.tables.made.MadeRealmRow",
                "engine.made.kinds.dwelling",
                "engine.made.realms.house_minds",
                "services.player.minds.RealmDraft",
                "tools.mortal.minds.BuildRealmInput",
            ),
        ),
        RealmPurpose.AFTERLIFE: Defined("Afterlife", checked_by=(), used_by=("engine.made.kinds.steadied",)),
        RealmPurpose.CONFINEMENT: Defined("Confinement", checked_by=("engine.made.realms.escapes",), used_by=("engine.made.kinds.dwelling",)),
        RealmPurpose.TRAINING: Defined("Training", checked_by=(), used_by=("engine.made.kinds.trained",)),
        RealmPurpose.LEISURE: Defined("Leisure", checked_by=(), used_by=("engine.made.kinds.rested",)),
        RealmPurpose.LABOUR: Defined("Labour", checked_by=("engine.made.realms.keep_realm",), used_by=("engine.made.kinds.labour",)),
        RealmPurpose.WORSHIP: Defined("Worship", checked_by=(), used_by=("engine.made.kinds.worshipped",)),
        RealmPurpose.REFUGE: Defined("Refuge", checked_by=(), used_by=("engine.made.kinds.steadied",)),
        RealmPurpose.EXPERIMENT: Defined("Experiment", checked_by=(), used_by=("engine.made.kinds.strained",)),
        RealmPurpose.FREE: Defined("Free", checked_by=(), used_by=("engine.made.kinds.freed",)),
        RealmPurpose.MEMORIAL: Defined("Memorial", checked_by=(), used_by=("engine.made.kinds.remembered",)),
        RealmPurpose.MARKET: Defined("Market", checked_by=(), used_by=("engine.made.kinds.traded",)),
    },
)

RELIC_USE = total(
    RelicUse,
    {
        RelicUse.AS_MADE: Defined(
            "Used as made",
            checked_by=("engine.made.relics.keep_relic",),
            used_by=("db.tables.made.MadeRelicRow", "engine.made.control.mark_relic", "engine.made.relics.mark_collapse"),
        ),
        RelicUse.REPURPOSED: Defined(
            "Studied and repurposed", checked_by=("engine.made.relics.keep_relic",), used_by=("catalog.life.made.STANCE_USE", "tools.mortal.minds.study_relic")
        ),
        RelicUse.REVERED: Defined("Revered", checked_by=(), used_by=("catalog.life.made.STANCE_USE",)),
        RelicUse.DISPLAYED: Defined("Displayed", checked_by=(), used_by=("catalog.life.made.STANCE_USE",)),
        RelicUse.FEARED: Defined("Feared", checked_by=(), used_by=("catalog.life.made.STANCE_USE",)),
        RelicUse.IGNORED: Defined("Ignored", checked_by=("engine.made.relics.keep_relic",), used_by=("engine.made.relics.keep_relic",)),
        RelicUse.DISMANTLED: Defined("Dismantled", checked_by=("engine.made.relics.restore_or_dismantle",), used_by=()),
    },
)

REPLICATOR_OUTPUT = total(
    ReplicatorOutput,
    {
        ReplicatorOutput.COPIES: Defined("Copies of itself", checked_by=(), used_by=("catalog.life.made.MAKERS", "db.tables.made.ReplicatorLineRow")),
        ReplicatorOutput.GOODS: Defined(
            "Goods",
            checked_by=("catalog.life.made.OUTPUT_GOODS",),
            used_by=(
                "catalog.life.made.MAKERS",
                "engine.made.makers.maker_lines",
                "services.player.minds.LineDraft",
                "tools.mortal.minds.BuildReplicatorInput",
            ),
        ),
        ReplicatorOutput.STRUCTURES: Defined("Structures", checked_by=("engine.made.replicators.yield_to",), used_by=("catalog.life.made.MAKERS",)),
        ReplicatorOutput.REPAIR: Defined("Repair", checked_by=("engine.made.replicators.yield_to",), used_by=()),
        ReplicatorOutput.MEDICINE: Defined("Medicine", checked_by=("catalog.life.made.OUTPUT_GOODS",), used_by=()),
        ReplicatorOutput.TERRAFORMING: Defined(
            "Reshaping land",
            checked_by=("engine.made.backfill.terraformers", "engine.made.replicators.yield_to"),
            used_by=("engine.made.backfill.terraformers",),
        ),
        ReplicatorOutput.DISASSEMBLY: Defined(
            "Disassembly", checked_by=("engine.made.replicators.yield_to", "engine.minds.war_methods.replicator_weapons"), used_by=()
        ),
        ReplicatorOutput.ENERGY: Defined("Energy", checked_by=("catalog.life.made.OUTPUT_GOODS",), used_by=()),
    },
)

SURVEILLANCE_FOCUS = total(
    SurveillanceFocus,
    {
        SurveillanceFocus.CRIME: Defined(
            "Crime",
            checked_by=(),
            used_by=(
                "db.tables.made.SurveillanceProfileRow",
                "engine.made.kinds.cut_crime",
                "engine.made.surveillance.profile_for",
                "tools.mortal.minds.SurveillanceInput",
            ),
        ),
        SurveillanceFocus.DISSENT: Defined("Dissent", checked_by=(), used_by=("engine.made.kinds.cut_dissent",)),
        SurveillanceFocus.FOREIGNERS: Defined("Foreigners", checked_by=(), used_by=("engine.made.kinds.find_spies",)),
        SurveillanceFocus.FAITH: Defined("Faith", checked_by=(), used_by=("engine.made.kinds.watch_faith",)),
        SurveillanceFocus.MINDS: Defined("Minds", checked_by=(), used_by=("engine.made.kinds.watch_minds",)),
        SurveillanceFocus.GIFTED: Defined("The gifted", checked_by=(), used_by=("engine.made.kinds.register_gifted",)),
        SurveillanceFocus.EVERYTHING: Defined("Everything", checked_by=(), used_by=("engine.made.kinds.watch_all",)),
        SurveillanceFocus.KIND: Defined("Kind of being", checked_by=(), used_by=("engine.made.kinds.watch_kinds",)),
        SurveillanceFocus.LANGUAGE: Defined("Language", checked_by=(), used_by=("engine.made.kinds.watch_tongues",)),
    },
)
