"""Remove role column from members table

Revision ID: remove_role_from_members
Revises: add_role_to_members
Create Date: 2026-01-23 19:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'remove_role_from_members'
down_revision: Union[str, Sequence[str], None] = 'add_role_to_members'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Remove role column from members table."""
    op.drop_column('members', 'role')


def downgrade() -> None:
    """Re-add role column to members table."""
    op.add_column('members', sa.Column('role', sa.String(length=255), nullable=True))
