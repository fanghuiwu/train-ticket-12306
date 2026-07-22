"""API路由 - 车票查询"""
from fastapi import APIRouter, HTTPException, status, Query
from app.schemas import TicketSearchResponse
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


@router.get("/stations")
async def get_stations():
    """获取所有车站列表"""
    crawler = get_crawler()
    return {
        "success": True,
        "data": [{"name": name, "code": code}
                 for name, code in sorted(crawler.station_codes.items())],
    }
