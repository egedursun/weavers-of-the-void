import sqlalchemy as sa
from alembic import op

revision = "b8d4f0a2c6e3"
down_revision = "a7c3e9f1b5d2"
branch_labels = None
depends_on = None

OLD_SOURCES = ("god_death", "divine_act")
NEW_SOURCES = (*OLD_SOURCES, "dimming", "quiet_spell")


def widen(forward: bool) -> None:
    before, after = (OLD_SOURCES, NEW_SOURCES) if forward else (NEW_SOURCES, OLD_SOURCES)
    with op.batch_alter_table("star_modifiers", schema=None) as batch_op:
        batch_op.alter_column(
            "source",
            existing_type=sa.Enum(*before, name="source", native_enum=False, create_constraint=True, length=40),
            type_=sa.Enum(*after, name="source", native_enum=False, create_constraint=True, length=40),
            existing_nullable=False,
        )


def upgrade() -> None:
    widen(True)


def downgrade() -> None:
    widen(False)
