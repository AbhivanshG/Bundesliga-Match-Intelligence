"""Central configuration: folders, API settings and the database engine.

The database URL is read from the .env file (never hard-coded).
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)

BASE_URL = "https://api.openligadb.de"
RAW_DIR = ROOT / "data" / "raw"
RAW_TABLES_DIR = ROOT / "data" / "raw_tables"
SQL_DIR = ROOT / "sql"

LEAGUES = ["bl1", "bl2"]
FIRST_SEASON = 2010
LAST_SEASON = 2025
MATCHES_PER_SEASON = 306  # 18 teams x 17 x 2


def get_engine():
    """Create the SQLAlchemy engine from DATABASE_URL (.env locally, Secrets on Streamlit Cloud)."""
    url = os.getenv("DATABASE_URL")
    if not url:
        try:
            import streamlit as st
            url = st.secrets["DATABASE_URL"]
        except Exception:  # no Streamlit secrets available (for example on a laptop)
            url = None
    if not url:
        raise RuntimeError(
            "DATABASE_URL is missing. Copy .env.example to .env and fill it in."
        )
    return create_engine(url, pool_pre_ping=True)
