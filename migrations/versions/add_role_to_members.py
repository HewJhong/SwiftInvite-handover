"""Add role column to members table

Revision ID: add_role_to_members
Revises: fe46f8f59575
Create Date: 2026-01-23 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'add_role_to_members'
down_revision: Union[str, Sequence[str], None] = 'fe46f8f59575'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add role column to members table."""
    op.add_column('members', sa.Column('role', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """Remove role column from members table."""
    op.drop_column('members', 'role')
