from alembic import op

revision = "c9e1a4f7b2d8"
down_revision = "b8d4f0a2c6e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_thoughts_memory", "thoughts", ["memory_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_thoughts_memory", table_name="thoughts")
