"""API路由 - 车票查询"""
from fastapi import APIRouter, HTTPException, status, Query
from app.schemas import TicketSearchResponse, TrainRouteResponse
from app.crawler import get_crawler
from app.utils import decode_token, get_logger
from typing import Optional
from datetime import datetime

logger = get_logger(__name__)
router = APIRouter(prefix="/tickets", tags=["tickets"])


@router.get("/search", response_model=TicketSearchResponse)
async def search_tickets(
    from_station: str = Query(..., description="出发站"),
    to_station: str = Query(..., description="到达站"),
    date: str = Query(..., description="出发日期 YYYY-MM-DD"),
):
    """查询车票（无需登录）"""
    try:
        logger.info(f"Searching tickets: {from_station} -> {to_station} on {date}")
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="日期格式错误，应为 YYYY-MM-DD")
        crawler = get_crawler()
        tickets = await crawler.query_tickets(from_station, to_station, date)
        return TicketSearchResponse(success=True, data=tickets, total=len(tickets), message="查询成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Search error: {str(e)}")
        return TicketSearchResponse(success=False, message=f"查询失败: {str(e)}", total=0)


@router.get("/route", response_model=TrainRouteResponse)
async def get_train_route(
    train_no: str = Query(..., description="车次编号（12306内部train_no）"),
    from_station: str = Query(..., description="出发站电报码"),
    to_station: str = Query(..., description="到达站电报码"),
    date: str = Query(..., description="出发日期 YYYY-MM-DD"),
):
    """查询车次经停站（无需登录）"""
    try:
        logger.info(f"Querying train route: {train_no} on {date}")
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="日期格式错误，应为 YYYY-MM-DD")
        crawler = get_crawler()
        stations = await crawler.query_train_stations(train_no, from_station, to_station, date)
        return TrainRouteResponse(success=True, data=stations, total=len(stations), message="查询成功")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Route query error: {str(e)}")
        return TrainRouteResponse(success=False, message=f"查询失败: {str(e)}", total=0)


@router.get("/stations")
async def get_stations():
    """获取所有车站列表"""
    crawler = get_crawler()
    return {
        "success": True,
        "data": [{"name": name, "code": code}
                 for name, code in sorted(crawler.station_codes.items())],
    }
