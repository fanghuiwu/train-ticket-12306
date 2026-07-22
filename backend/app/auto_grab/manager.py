"""抢票任务管理器（全局单例）"""
import uuid
import json
from typing import Optional
from app.utils import get_logger
from app.db import SessionLocal, GrabTaskRow
from .schemas import GrabTaskConfig, GrabTaskStatus, GrabLogEntry
from .task import GrabTask

logger = get_logger(__name__)


def _row_to_status(row: GrabTaskRow) -> GrabTaskStatus:
    """DB 行 → GrabTaskStatus（重启后历史任务用）"""
    try:
        config = GrabTaskConfig.model_validate_json(row.config_json)
    except Exception:
        config = GrabTaskConfig(
            from_station="?", to_station="?", date="?",
            trains=[], seats=[], passengers=[],
        )
    try:
        logs = [GrabLogEntry(**l) for l in json.loads(row.logs_json or "[]")]
    except Exception:
        logs = []
    return GrabTaskStatus(
        task_id=row.task_id, user_id=row.user_id, status=row.status,
        config=config, attempts=row.attempts,
        last_query_time=row.last_query_time, last_result=row.last_result,
        matched_train=row.matched_train, order_id=row.order_id,
        hb_reserve_no=row.hb_reserve_no,
        created_at=row.created_at, started_at=row.started_at,
        ended_at=row.ended_at, logs=logs,
    )


class GrabTaskManager:
    """管理所有用户的抢票任务"""

    def __init__(self):
        self.tasks: dict[str, GrabTask] = {}  # 内存中运行的任务

    def create(self, user_id: int, config: GrabTaskConfig) -> GrabTaskStatus:
        task_id = f"grab_{uuid.uuid4().hex[:12]}"
        task = GrabTask(task_id, user_id, config)
        self.tasks[task_id] = task
        task.persist_to_db()  # 先写库保证记录存在
        task.start()
        logger.info(f"Created grab task {task_id} for user {user_id}")
        return task.to_status()

    def cancel(self, task_id: str, user_id: int) -> Optional[GrabTaskStatus]:
        task = self.tasks.get(task_id)
        if task and task.user_id == user_id:
            task.cancel()
            return task.to_status()
        # 任务不在内存（可能重启后），直接 DB 标记
        db = SessionLocal()
        try:
            row = db.query(GrabTaskRow).filter(
                GrabTaskRow.task_id == task_id, GrabTaskRow.user_id == user_id
            ).first()
            if not row:
                return None
            row.status = "cancelled"
            db.commit()
            db.refresh(row)
            return _row_to_status(row)
        finally:
            db.close()

    def get(self, task_id: str, user_id: int) -> Optional[GrabTaskStatus]:
        # 优先内存（实时）
        task = self.tasks.get(task_id)
        if task and task.user_id == user_id:
            return task.to_status()
        # 退化到 DB
        db = SessionLocal()
        try:
            row = db.query(GrabTaskRow).filter(
                GrabTaskRow.task_id == task_id, GrabTaskRow.user_id == user_id
            ).first()
            return _row_to_status(row) if row else None
        finally:
            db.close()

    def list(self, user_id: int) -> list[GrabTaskStatus]:
        # 内存中运行的任务
        result = {tid: t.to_status() for tid, t in self.tasks.items() if t.user_id == user_id}
        # DB 中所有任务（含已结束/重启前），补上内存没有的
        db = SessionLocal()
        try:
            rows = db.query(GrabTaskRow).filter(GrabTaskRow.user_id == user_id).all()
            for row in rows:
                if row.task_id not in result:
                    result[row.task_id] = _row_to_status(row)
        finally:
            db.close()
        # 按 created_at 倒序
        return sorted(result.values(), key=lambda s: s.created_at or "", reverse=True)


def mark_running_as_failed_on_startup():
    """服务重启时，把 DB 里 status='running'/'waiting'/'hb_waiting' 的任务标记为 failed（协程无法恢复断点）"""
    db = SessionLocal()
    try:
        rows = db.query(GrabTaskRow).filter(
            GrabTaskRow.status.in_(["running", "waiting", "hb_waiting"])
        ).all()
        for row in rows:
            row.status = "failed"
            row.last_result = "服务重启，任务已终止"
            db.commit()
            logger.info(f"Marked running task {row.task_id} as failed (server restart)")
    finally:
        db.close()


# 全局单例
_manager: Optional[GrabTaskManager] = None


def get_manager() -> GrabTaskManager:
    global _manager
    if _manager is None:
        _manager = GrabTaskManager()
    return _manager
