"""FastAPI 应用主入口"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.config import settings
from app.api import auth_router, tickets_router, orders_router, grab_router
from app.crawler import close_crawler
from app.db import init_db
from app.utils import get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting application...")
    init_db()  # 建表
    # 把重启前 running 的抢票任务标记为 failed（协程无法恢复断点）
    from app.auto_grab.manager import mark_running_as_failed_on_startup
    mark_running_as_failed_on_startup()
    logger.info("Database initialized")
    yield
    logger.info("Shutting down application...")
    close_crawler()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="12306抢票系统 - 真实查询/登录/订票",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(tickets_router)
app.include_router(orders_router)
app.include_router(grab_router)


@app.get("/", tags=["root"])
async def root():
    return {
        "message": "欢迎使用12306抢票系统",
        "app_name": settings.app_name,
        "version": settings.app_version,
        "docs_url": "/docs",
    }


@app.get("/health", tags=["health"])
async def health_check():
    return {"status": "healthy", "version": settings.app_version}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.server_host, port=settings.server_port,
                log_level="info" if settings.debug else "warning")
