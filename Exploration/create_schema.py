import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(override=True)
engine = create_engine(os.getenv("DATABASE_URL", ""))

sql = Path("sql/01_schema.sql").read_text(encoding="utf-8")
with engine.begin() as conn:
    conn.execute(text(sql))
print("Schema created.")