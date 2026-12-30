#!/usr/bin/env python3
"""
Database initialization script
Runs Alembic migrations to set up or upgrade the database schema
"""
import sys
from alembic import command
from alembic.config import Config


def init_database():
    print("🔄 Running database migrations...")
    
    try:
        alembic_cfg = Config("alembic.ini")
        command.upgrade(alembic_cfg, "head")
        print("✅ Database migrations completed successfully")
        return True
    except Exception as e:
        print(f"❌ Error running migrations: {e}")
        return False


if __name__ == "__main__":
    success = init_database()
    sys.exit(0 if success else 1)
