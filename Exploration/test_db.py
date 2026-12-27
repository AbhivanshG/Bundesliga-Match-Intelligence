import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(override=True)
url = os.getenv("DATABASE_URL", "")
print("URL is:", url)

try:
    engine = create_engine(url)
    with engine.connect() as conn:
        print(conn.execute(text("SELECT version()")).scalar())
except Exception as e:
    print("ERROR:", str(e)[:500])