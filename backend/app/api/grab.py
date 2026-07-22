"""API路由 - 自动抢票任务"""
from fastapi import APIRouter, HTTPException, status, Depends
from app.auto_grab import get_manager, GrabTaskConfig, GrabTaskStatus
from app.api.orders import get_current_user_id
from app.utils import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/grab", tags=["grab"])


@router.post("/create", response_model=GrabTaskStatus)
async def create_grab_task(config: GrabTaskConfig, user_id: int = Depends(get_current_user_id)):
    """创建自动抢票任务（后端循环，关浏览器也继续）"""
    if not config.trains:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少选择一个车次")
    if not config.seats:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少选择一个席别")
    if not config.passengers:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少添加一个乘客")
    manager = get_manager()
    return manager.create(user_id, config)


@router.get("/list", response_model=list[GrabTaskStatus])
async def list_grab_tasks(user_id: int = Depends(get_current_user_id)):
    """列出当前用户所有抢票任务及实时状态"""
    return get_manager().list(user_id)


@router.get("/{task_id}", response_model=GrabTaskStatus)
async def get_grab_task(task_id: str, user_id: int = Depends(get_current_user_id)):
    """单个任务详情"""
    status_ = get_manager().get(task_id, user_id)
    if not status_:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
    return status_


@router.post("/{task_id}/cancel", response_model=GrabTaskStatus)
async def cancel_grab_task(task_id: str, user_id: int = Depends(get_current_user_id)):
    """取消抢票任务"""
    status_ = get_manager().cancel(task_id, user_id)
    if not status_:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
    return status_
