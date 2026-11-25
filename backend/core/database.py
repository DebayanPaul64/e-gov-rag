from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# 1. Use 'localhost' instead of 127.0.0.1 so Docker's internal proxy handles the route.
# 2. Add ?gssencmode=disable to prevent PostgreSQL from hanging on authentication lookups.
import os

SQLALCHEMY_DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:mysecretpassword@localhost:5433/postgres?gssencmode=disable"
)

# 3. Enforce a strict 5-second connection timeout so it fails fast instead of hanging for 3 minutes.
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"connect_timeout": 5}
)

# Create a configured "Session" class
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for our ORM models
Base = declarative_base()

# Dependency to get a database session for FastAPI endpoints
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()