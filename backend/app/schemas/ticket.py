"""车票数据模型"""
from pydantic import BaseModel, Field
from typing import List, Optional, Union
from datetime import datetime


class TrainInfo(BaseModel):
    train_no: str = Field(..., description="车次号")
    train_code: str = Field(..., description="车次代码")
    departure_time: str = Field(..., description="出发时间 HH:MM")
    arrival_time: str = Field(..., description="到达时间 HH:MM")
    duration: str = Field(..., description="耗时")
    from_station: str = Field(..., description="出发站")
    to_station: str = Field(..., description="到达站")

    class Config:
        json_encoders = {datetime: lambda v: v.isoformat()}


class SeatInfo(BaseModel):
    seat_type: str = Field(..., description="座位类型")
    available_count: Union[int, str] = Field(..., description="可用座位数")
    price: float = Field(..., description="价格")
    can_candidate: bool = Field(False, description="该席别是否可候补（无票且车次开放候补）")


class TicketResponse(BaseModel):
    train: TrainInfo
    seats: List[SeatInfo]
    last_update: datetime
    secret_str: str = ""
    left_ticket: str = ""
    from_station_code: str = ""
    to_station_code: str = ""
    train_location: str = ""

    class Config:
        json_encoders = {datetime: lambda v: v.isoformat()}


class TicketQueryRequest(BaseModel):
    from_station: str
    to_station: str
    date: str


class TicketSearchResponse(BaseModel):
    success: bool
    data: Optional[List[TicketResponse]] = None
    message: Optional[str] = None
    total: int = 0


class TrainStationInfo(BaseModel):
    station_no: int = Field(..., description="站序（从1开始）")
    station_name: str = Field(..., description="站名")
    arrive_time: str = Field(..., description="到达时间，始发站为 '----'")
    start_time: str = Field(..., description="发车时间，终到站为 '----'")
    stopover_time: str = Field(..., description="停留时长，始发/终到为 '----'")


class TrainRouteResponse(BaseModel):
    success: bool
    data: Optional[List[TrainStationInfo]] = None
    message: Optional[str] = None
    total: int = 0
