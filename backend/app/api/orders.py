"""API路由 - 订单管理 + 12306登录/订票"""
from fastapi import APIRouter, HTTPException, status, Header, Query, Depends, Body
from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from app.schemas import (
    OrderCreateRequest, OrderInfo, OrderListResponse, OrderDetailResponse,
    OrderStatus, PassengerInfo,
    RealBookRequest, RealBookResponse, PassengerListResponse,
)
from app.utils import decode_token, get_logger, is_token_revoked
from app.crawler.booking_12306 import get_session
from app.db import get_db, Order as OrderRow
import uuid

logger = get_logger(__name__)
router = APIRouter(prefix="/orders", tags=["orders"])


# ── ORM ↔ Schema 转换 ──────────────────────────

def order_row_to_info(row: OrderRow) -> OrderInfo:
    """ORM 行 → OrderInfo schema"""
    return OrderInfo(
        id=row.id, order_no=row.order_no, user_id=row.user_id,
        train_no=row.train_no, from_station=row.from_station, to_station=row.to_station,
        departure_date=row.departure_date, seat_type=row.seat_type,
        passenger=PassengerInfo(
            name=row.passenger_name or "",
            id_type=row.passenger_id_type or "身份证",
            id_number=row.passenger_id_number or "",
            phone=row.passenger_phone or "",
        ),
        total_price=row.total_price or 0,
        status=OrderStatus(row.status) if row.status in [s.value for s in OrderStatus] else OrderStatus.PENDING,
        created_at=row.created_at, updated_at=row.updated_at,
    )


def create_order_db(db: Session, user_id: int, *, train_no: str, from_station: str,
                    to_station: str, departure_date: str, seat_type: str,
                    passenger: PassengerInfo, total_price: float = 0,
                    status: OrderStatus = OrderStatus.PENDING) -> OrderInfo:
    """创建订单写库（供 real-book / create / auto_grab.task 复用）"""
    order_no = f"ORD{datetime.now().strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now()
    row = OrderRow(
        order_no=order_no, user_id=user_id, train_no=train_no,
        from_station=from_station, to_station=to_station,
        departure_date=departure_date, seat_type=seat_type,
        passenger_name=passenger.name, passenger_id_type=passenger.id_type,
        passenger_id_number=passenger.id_number, passenger_phone=passenger.phone,
        total_price=total_price, status=status.value,
        created_at=now, updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return order_row_to_info(row)



def get_current_user_id(authorization: str = Header(None)) -> int:
    if not authorization:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少认证Token")
    try:
        scheme, token = authorization.split()
        if scheme.lower() != "bearer":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的认证方案")
        if is_token_revoked(token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已失效，请重新登录")
        payload = decode_token(token)
        if not payload:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的Token")
        return int(payload.get("sub"))
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的认证")


# ── 12306 QR 扫码登录 ──────────────────────────

_qr_map: dict = {}


@router.get("/qrcode")
@router.get("/login/qrcode")
@router.get("/12306-qrcode")
def get_12306_qrcode(user_id: int = Depends(get_current_user_id)):
    """获取12306扫码登录二维码"""
    try:
        session = get_session(str(user_id))
        result = session.create_qr64()
        if result["success"]:
            _qr_map[result["uuid"]] = str(user_id)
            return {"success": True, "uuid": result["uuid"], "image": result["image"]}
        return {"success": False, "message": result.get("message", "获取二维码失败")}
    except Exception as e:
        logger.error(f"QR码创建失败: {e}")
        return {"success": False, "message": str(e)}


@router.get("/qrcode/check")
@router.get("/login/qrcode/check")
@router.get("/12306-qrcode/check")
def check_12306_qrcode(
    uuid_val: str = Query(..., alias="uuid"),
    user_id: int = Depends(get_current_user_id),
):
    """检查扫码状态 code: 0未扫/1已扫/2成功/3过期"""
    try:
        session = get_session(str(user_id))
        result = session.check_qr(uuid_val)
        if result.get("code") == "2":
            _qr_map.pop(uuid_val, None)
        return result
    except Exception as e:
        logger.error(f"检查QR状态失败: {e}")
        return {"code": "-1", "message": str(e), "success": False}


# ── 12306 Cookie（手动粘贴）──────────────────

@router.post("/set-12306-cookies")
def set_12306_cookies(
    cookie_str: str = Header(..., alias="X-12306-Cookies"),
    user_id: int = Depends(get_current_user_id),
):
    session = get_session(str(user_id))
    ok = session.set_cookies(cookie_str)
    if ok:
        return session.check_session()
    return {"success": False, "message": "Invalid cookie format"}


@router.get("/check-12306")
def check_12306_login(user_id: int = Depends(get_current_user_id)):
    """检查12306登录状态"""
    session = get_session(str(user_id))
    if not session.cookies_ok:
        return {"success": False, "message": "未登录12306"}
    return session.check_session()


@router.post("/logout-12306")
def logout_12306(user_id: int = Depends(get_current_user_id)):
    """退出12306登录，清除会话"""
    session = get_session(str(user_id))
    session.cookies_ok = False
    session.session.cookies.clear()
    session.persist()
    logger.info(f"User {user_id} logged out from 12306")
    return {"success": True, "message": "已退出12306"}


# ── 密码登录 ──

@router.post("/login/password/start")
def password_login_start(body: dict = Body(...), user_id: int = Depends(get_current_user_id)):
    """启动密码登录，返回 step: done / sms_verify"""
    try:
        username = body.get("username", "")
        password = body.get("password", "")
        if not username or not password:
            return {"success": False, "message": "用户名和密码不能为空"}
        session = get_session(str(user_id))
        result = session.check_login_verify(username)
        if not result.get("success"):
            return result
        login_check_code = result.get("login_check_code", -1)
        if login_check_code in (0, 1, 2):
            login_result = session.password_login(username, password)
            if login_result.get("success"):
                login_result["step"] = "done"
            return login_result
        elif login_check_code == 3:
            return {"success": True, "step": "sms_verify", "need_sms": True,
                    "message": "需要短信验证，请填写证件号后4位获取验证码"}
        else:
            return {"success": False, "message": f"不支持的验证类型: {login_check_code}"}
    except Exception as e:
        logger.error(f"Password login start error: {e}")
        return {"success": False, "message": f"登录失败: {e}"}


@router.post("/login/password/send-sms")
def password_login_send_sms(body: dict = Body(...), user_id: int = Depends(get_current_user_id)):
    try:
        username = body.get("username", "")
        id_last4 = body.get("id_last4", "")
        if not username or not id_last4:
            return {"success": False, "message": "缺少 username 或 id_last4"}
        if len(id_last4) != 4:
            return {"success": False, "message": "请输入4位证件号码后4位"}
        allowed = set('0123456789Xx')
        if not all(c in allowed for c in id_last4):
            return {"success": False, "message": "请输入4位证件号码后4位"}
        session = get_session(str(user_id))
        return session.send_sms_code(username, id_last4)
    except Exception as e:
        logger.error(f"Send SMS error: {e}")
        return {"success": False, "message": f"发送失败: {e}"}


@router.post("/login/password/sms-login")
def password_login_sms_login(body: dict = Body(...), user_id: int = Depends(get_current_user_id)):
    try:
        username = body.get("username", "")
        password = body.get("password", "")
        sms_code = body.get("sms_code", "")
        if not username or not password or not sms_code:
            return {"success": False, "message": "缺少 username / password / sms_code"}
        session = get_session(str(user_id))
        return session.password_login(username, password, sms_code)
    except Exception as e:
        logger.error(f"SMS login error: {e}")
        return {"success": False, "message": f"登录失败: {e}"}


# ── 12306 乘客 ──────────────────────────

@router.get("/12306-passengers", response_model=PassengerListResponse)
def get_12306_passengers(user_id: int = Depends(get_current_user_id)):
    try:
        session = get_session(str(user_id))
        if not session.cookies_ok:
            return PassengerListResponse(success=False, message="请先登录12306")
        result = session.get_passengers()
        return PassengerListResponse(
            success=result["success"], data=result.get("data", []),
            message=result.get("message", ""),
        )
    except Exception as e:
        logger.error(f"Get passengers failed: {e}")
        return PassengerListResponse(success=False, message=f"失败: {str(e)}")


# ── 真实订票 ─────────────────────────

@router.post("/real-book", response_model=RealBookResponse)
def real_book_ticket(book_req: RealBookRequest, user_id: int = Depends(get_current_user_id),
                           db: Session = Depends(get_db)):
    try:
        logger.info(f"User {user_id} booking: {book_req.train_no} {book_req.seat_type}")
        session = get_session(str(user_id))
        if not session.cookies_ok:
            return RealBookResponse(success=False, message="请先登录12306")
        passengers_dicts = [p.model_dump() for p in book_req.passengers]
        result = session.book_ticket(
            secret_str=book_req.secret_str, train_date=book_req.train_date,
            train_no=book_req.train_no, station_train_code=book_req.station_train_code,
            from_station=book_req.from_station, to_station=book_req.to_station,
            from_station_code=book_req.from_station_code, to_station_code=book_req.to_station_code,
            seat_type=book_req.seat_type, passengers=passengers_dicts,
            left_ticket=book_req.left_ticket, train_location=book_req.train_location,
            choose_seats=book_req.choose_seats,
        )
        if result["success"]:
            p0 = book_req.passengers[0] if book_req.passengers else None
            passenger = PassengerInfo(
                name=p0.name if p0 else "",
                id_type=p0.id_type if p0 else "身份证",
                id_number=p0.id_number if p0 else "",
                phone=p0.phone if p0 else "",
            )
            order_info = create_order_db(
                db, user_id, train_no=book_req.station_train_code,
                from_station=book_req.from_station, to_station=book_req.to_station,
                departure_date=book_req.train_date, seat_type=book_req.seat_type,
                passenger=passenger, total_price=0, status=OrderStatus.BOOKED,
            )
            return RealBookResponse(success=True, message=result["message"],
                                    step=result.get("step", 5), order_data=order_info.model_dump())
        return RealBookResponse(success=False, message=result["message"], step=result.get("step", 0))
    except Exception as e:
        logger.error(f"Real booking error: {e}")
        return RealBookResponse(success=False, message=f"Error: {str(e)}")


# ── Demo 订单 ────────────────────────────

@router.post("/create", response_model=OrderDetailResponse)
async def create_order(order_req: OrderCreateRequest, user_id: int = Depends(get_current_user_id),
                       db: Session = Depends(get_db)):
    try:
        order_info = create_order_db(
            db, user_id, train_no=order_req.train_no, from_station=order_req.from_station,
            to_station=order_req.to_station, departure_date=order_req.departure_date,
            seat_type=order_req.seat_type, passenger=order_req.passenger,
            total_price=order_req.total_price, status=OrderStatus.PENDING,
        )
        return OrderDetailResponse(success=True, data=order_info, message="订单已创建")
    except Exception as e:
        logger.error(f"Create order error: {str(e)}")
        return OrderDetailResponse(success=False, message=f"失败: {str(e)}")


@router.get("/list", response_model=OrderListResponse)
async def list_orders(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db),
                      status_filter: Optional[str] = Query(None)):
    try:
        q = db.query(OrderRow).filter(OrderRow.user_id == user_id)
        if status_filter and status_filter in [s.value for s in OrderStatus]:
            q = q.filter(OrderRow.status == status_filter)
        rows = q.order_by(OrderRow.id.desc()).all()
        orders = [order_row_to_info(r) for r in rows]
        return OrderListResponse(success=True, data=orders, total=len(orders))
    except Exception as e:
        logger.error(f"List orders error: {str(e)}")
        return OrderListResponse(success=False, data=[], total=0)


@router.get("/{order_id}", response_model=OrderDetailResponse)
async def get_order_detail(order_id: int, user_id: int = Depends(get_current_user_id),
                           db: Session = Depends(get_db)):
    try:
        row = db.query(OrderRow).filter(OrderRow.id == order_id).first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
        if row.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问")
        return OrderDetailResponse(success=True, data=order_row_to_info(row))
    except HTTPException:
        raise
    except Exception as e:
        return OrderDetailResponse(success=False, message=f"失败: {str(e)}")


@router.post("/{order_id}/pay", response_model=OrderDetailResponse)
async def pay_order(order_id: int, user_id: int = Depends(get_current_user_id),
                    db: Session = Depends(get_db)):
    try:
        row = db.query(OrderRow).filter(OrderRow.id == order_id).first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
        if row.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问")
        if row.status != OrderStatus.PENDING.value:
            return OrderDetailResponse(success=False, message=f"订单状态为 {row.status}")
        row.status = OrderStatus.PAID.value
        row.updated_at = datetime.now()
        db.commit()
        db.refresh(row)
        return OrderDetailResponse(success=True, data=order_row_to_info(row), message="支付成功")
    except HTTPException:
        raise
    except Exception as e:
        return OrderDetailResponse(success=False, message=f"失败: {str(e)}")


@router.delete("/{order_id}", response_model=OrderDetailResponse)
async def cancel_order(order_id: int, user_id: int = Depends(get_current_user_id),
                       db: Session = Depends(get_db)):
    try:
        row = db.query(OrderRow).filter(OrderRow.id == order_id).first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
        if row.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问")
        if row.status == OrderStatus.CANCELLED.value:
            return OrderDetailResponse(success=False, message="订单已取消")
        row.status = OrderStatus.CANCELLED.value
        row.updated_at = datetime.now()
        db.commit()
        db.refresh(row)
        return OrderDetailResponse(success=True, data=order_row_to_info(row), message="已取消")
    except HTTPException:
        raise
    except Exception as e:
        return OrderDetailResponse(success=False, message=f"失败: {str(e)}")
