"""SQLAlchemy ORM 模型"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Text
from app.db.base import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, nullable=True)
    hashed_password = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True, autoincrement=True)
    order_no = Column(String, unique=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    train_no = Column(String)
    from_station = Column(String)
    to_station = Column(String)
    departure_date = Column(String)
    seat_type = Column(String)
    passenger_name = Column(String)
    passenger_id_type = Column(String)
    passenger_id_number = Column(String)
    passenger_phone = Column(String)
    total_price = Column(Float, default=0)
    status = Column(String, default="pending")  # OrderStatus 枚举值
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)


class UserSession(Base):
    """12306 会话 cookie，按 user_id 存"""
    __tablename__ = "user_sessions"
    user_id = Column(Integer, primary_key=True)
    cookie_json = Column(Text)      # 序列化的 cookie dict
    cookies_ok = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=datetime.utcnow)


class GrabTaskRow(Base):
    """抢票任务配置 + 状态（协程本身在内存，这里持久化配置和历史）"""
    __tablename__ = "grab_tasks"
    task_id = Column(String, primary_key=True)
    user_id = Column(Integer, index=True, nullable=False)
    status = Column(String, default="pending")  # waiting/running/hb_waiting/success/cancelled/failed
    config_json = Column(Text)       # GrabTaskConfig 序列化
    attempts = Column(Integer, default=0)
    last_query_time = Column(String, nullable=True)
    last_result = Column(String, nullable=True)
    matched_train = Column(String, nullable=True)
    order_id = Column(Integer, nullable=True)
    hb_reserve_no = Column(String, nullable=True)  # 候补单号
    created_at = Column(String, nullable=True)
    started_at = Column(String, nullable=True)
    ended_at = Column(String, nullable=True)
    logs_json = Column(Text)          # 日志列表序列化
