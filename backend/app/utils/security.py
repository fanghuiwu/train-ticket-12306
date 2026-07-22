"""安全工具 - 密码加密和 JWT"""
import time
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from app.config import settings

# 用 pbkdf2_sha256 避免 bcrypt 版本兼容问题
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")


def hash_password(password: str) -> str:
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > 72:
        password = password_bytes[:72].decode("utf-8", errors="ignore")
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError:
        return None


# ── Token 黑名单（内存，单实例）──────────────────────────
# 登出时把 token 加入黑名单，避免 JWT 无状态导致登出后 token 仍可用。
# 简单实现：token -> exp 时间戳；过期的记录在写入/查询时自动清理。
# 重启后清空（token 仍有效至自然过期），多实例部署需改用 Redis/DB 共享。
_revoked: dict = {}


def revoke_token(token: str) -> None:
    """将 token 加入黑名单，并顺带清理已过期的记录。"""
    payload = decode_token(token)
    if payload:
        _revoked[token] = float(payload.get("exp", 0))
    now = time.time()
    for t in [t for t, exp in _revoked.items() if 0 < exp < now]:
        _revoked.pop(t, None)


def is_token_revoked(token: str) -> bool:
    """token 是否已被吊销（过期的记录顺便清理）。"""
    exp = _revoked.get(token)
    if exp is None:
        return False
    if 0 < exp < time.time():
        _revoked.pop(token, None)
        return False
    return True
