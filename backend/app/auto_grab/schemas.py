"""自动抢票任务数据模型"""
from pydantic import BaseModel, Field
from typing import List, Optional
from app.schemas import PassengerInfo12306


class GrabTaskConfig(BaseModel):
    """抢票任务配置"""
    from_station: str = Field(..., description="出发站")
    to_station: str = Field(..., description="到达站")
    date: str = Field(..., description="出发日期 YYYY-MM-DD")
    trains: List[str] = Field(..., description="监控车次代码列表，如 ['G101','G103']")
    seats: List[str] = Field(..., description="席别列表（按优先级），如 ['二等座','一等座']")
    passengers: List[PassengerInfo12306] = Field(..., description="乘客列表")
    interval: int = Field(5, ge=3, le=120, description="查询间隔秒")
    deadline: Optional[str] = Field(None, description="截止时间 ISO，超过则停止")


class GrabLogEntry(BaseModel):
    time: str
    msg: str


class GrabTaskStatus(BaseModel):
    """抢票任务实时状态"""
    task_id: str
    user_id: int
    status: str  # waiting / running / hb_waiting / success / cancelled / failed
    config: GrabTaskConfig
    attempts: int = 0
    last_query_time: Optional[str] = None
    last_result: Optional[str] = None
    matched_train: Optional[str] = None
    order_id: Optional[int] = None
    hb_reserve_no: Optional[str] = None  # 候补单号（hb_waiting 期间用于轮询/取消）
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    logs: List[GrabLogEntry] = []
