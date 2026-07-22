"""订单数据模型"""
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime
from enum import Enum


class OrderStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    CANCELLED = "cancelled"
    QUEUING = "queuing"
    BOOKED = "booked"
    FAILED = "failed"


class PassengerInfo(BaseModel):
    name: str
    id_type: str
    id_number: str
    phone: str


class OrderCreateRequest(BaseModel):
    train_no: str
    from_station: str
    to_station: str
    departure_date: str
    seat_type: str
    passenger: PassengerInfo
    total_price: float = Field(..., ge=0)


class OrderInfo(BaseModel):
    id: int
    order_no: str
    user_id: int
    train_no: str
    from_station: str
    to_station: str
    departure_date: str
    seat_type: str
    passenger: PassengerInfo
    total_price: float
    status: OrderStatus
    created_at: datetime
    updated_at: datetime

    class Config:
        json_encoders = {datetime: lambda v: v.isoformat()}


class OrderListResponse(BaseModel):
    success: bool
    data: List[OrderInfo]
    total: int


class OrderDetailResponse(BaseModel):
    success: bool
    data: Optional[OrderInfo] = None
    message: Optional[str] = None


class PassengerInfo12306(BaseModel):
    name: str = Field(...)
    id_type: str = Field("身份证")
    id_type_code: str = Field("1")
    id_number: str = Field(...)
    phone: str = Field("")
    passenger_type: str = Field("1")
    allEncStr: str = Field("")


class RealBookRequest(BaseModel):
    secret_str: str
    train_date: str
    train_no: str
    station_train_code: str
    from_station: str
    to_station: str
    from_station_code: str
    to_station_code: str
    seat_type: str
    passengers: List[PassengerInfo12306]
    left_ticket: str = ""
    train_location: str = ""
    # 选座偏好：逗号分隔的座位字母（每位乘客一个），A/F 靠窗、C/D 靠过道、B 中间。
    # 仅动车组二等座/一等座/商务座生效；无效时 12306 静默忽略并自动分配。
    choose_seats: str = ""


class RealBookResponse(BaseModel):
    success: bool
    message: str
    step: int = 0
    order_data: Optional[dict] = None


class PassengerListResponse(BaseModel):
    success: bool
    data: List[PassengerInfo12306] = []
    message: str = ""
