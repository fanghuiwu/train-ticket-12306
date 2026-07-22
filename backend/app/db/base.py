"""数据库引擎与会话工厂"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# DB 文件放 backend/ 目录下
_DB_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DB_PATH = os.path.join(_DB_DIR, "data.db")

DATABASE_URL = f"sqlite:///{_DB_PATH}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def init_db():
    """建表（导入模型后调用）"""
    from app.db import models  # noqa: F401  确保模型已注册
    Base.metadata.create_all(bind=engine)


def get_db():
    """FastAPI 依赖：yield 一个 session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
