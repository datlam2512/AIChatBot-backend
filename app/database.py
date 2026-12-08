import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")
engine = create_engine(
    DATABASE_URL,
    connect_args={
        "connect_timeout": 5
    },
    pool_pre_ping=True,
    # Supabase free giới hạn số kết nối:
    # tối đa 5 ở đây + 5 của LangGraph pool trong main.py
    pool_size=3,
    max_overflow=2,
)

SessionLocal = sessionmaker(
    bind = engine,
    autoflush = False,\
    autocommit = False
)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()