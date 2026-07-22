"""API路由 - 认证"""
from fastapi import APIRouter, HTTPException, status, Header, Depends
from datetime import datetime
from sqlalchemy.orm import Session
from app.schemas import UserCreate, UserLogin, TokenResponse, UserResponse
from app.utils import hash_password, verify_password, create_access_token, get_logger, revoke_token
from app.db import get_db, User

logger = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register", response_model=UserResponse)
def register(user: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == user.username).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名已存在")
    created_at = datetime.utcnow()
    db_user = User(
        username=user.username, email=user.email,
        hashed_password=hash_password(user.password), created_at=created_at,
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    logger.info(f"User registered: {user.username}")
    return UserResponse(id=db_user.id, username=db_user.username, email=db_user.email, created_at=created_at)


@router.post("/login", response_model=TokenResponse)
def login(credentials: UserLogin, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.username == credentials.username).first()
    if not db_user or not verify_password(credentials.password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    access_token = create_access_token(data={"sub": str(db_user.id), "username": db_user.username})
    logger.info(f"User logged in: {db_user.username}")
    return TokenResponse(
        access_token=access_token, token_type="bearer",
        user=UserResponse(id=db_user.id, username=db_user.username,
                          email=db_user.email, created_at=db_user.created_at),
    )


@router.post("/logout")
def logout(authorization: str = Header(None)):
    # 将 token 加入黑名单，使其立即失效（重启后黑名单清空，token 有效至自然过期）
    if authorization:
        try:
            scheme, token = authorization.split()
            if scheme.lower() == "bearer":
                revoke_token(token)
        except (ValueError, TypeError):
            pass
    return {"message": "登出成功"}
