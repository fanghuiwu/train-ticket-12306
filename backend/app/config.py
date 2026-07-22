"""应用配置"""
import secrets
import warnings
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "12306抢票系统"
    app_version: str = "0.1.0"
    debug: bool = False

    server_host: str = "0.0.0.0"
    server_port: int = 8000

    # JWT
    secret_key: str = ""
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 7 * 24 * 60

    # 12306 爬虫
    crawler_timeout: int = 10
    crawler_max_retries: int = 2
    crawler_request_delay: float = 0.5

    # CORS
    allowed_origins: list = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ]

    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()

# SECRET_KEY 未配置或仍为内置泄露值时，临时生成随机密钥（重启后所有 token 失效），
# 强制提示运维在 .env 设置固定强密钥，避免源码泄露导致 JWT 可被伪造。
if not settings.secret_key or settings.secret_key.startswith("eee-train-ticket-secret"):
    settings.secret_key = secrets.token_urlsafe(48)
    warnings.warn(
        "SECRET_KEY 未配置或使用了内置默认值，已临时生成随机密钥（重启后所有 token 失效）。"
        "请在 .env 中设置固定的强随机 SECRET_KEY。",
        RuntimeWarning,
        stacklevel=2,
    )
