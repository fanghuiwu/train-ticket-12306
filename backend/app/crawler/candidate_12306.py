"""12306 候补下单模块 - 复用 BookingSession 的会话/Cookie/乘客数据。
候补是一套独立于普通下单的流程，路径在 /otn/afterNate/*，不传 REPEAT_SUBMIT_TOKEN。
协议来源：myxtype/12306-train-assistant + zhulingbiezhi/go12306。"""
from typing import Dict, Any, List
from app.crawler.booking_12306 import BASE_URL, BookingSession
from app.utils import get_logger
import json
import urllib.parse

logger = get_logger(__name__)

# 候补相关 URL
SUBMIT_URL = f"{BASE_URL}/otn/afterNate/submitOrderRequest"
PASSENGER_INIT_URL = f"{BASE_URL}/otn/afterNate/passengerInitApi"
CONFIRM_HB_URL = f"{BASE_URL}/otn/afterNate/confirmHB"
QUERY_QUEUE_URL = f"{BASE_URL}/otn/afterNate/queryQueue"
LINEUP_PAGE_URL = f"{BASE_URL}/otn/view/lineUp_order.html"
QUERY_UNHONOUR_URL = f"{BASE_URL}/otn/afterNateOrder/queryUnHonourHOrder"
QUERY_PROCESSED_URL = f"{BASE_URL}/otn/afterNateOrder/queryProcessedHOrder"
RESERVE_RETURN_CHECK_URL = f"{BASE_URL}/otn/afterNateOrder/reserveReturnCheck"
RESERVE_RETURN_URL = f"{BASE_URL}/otn/afterNateOrder/reserveReturn"
CANCEL_NOT_COMPLETE_URL = f"{BASE_URL}/otn/afterNateOrder/cancelNotComplete"

# 候补席别码（单字符，与 booking 的 SEAT_TYPE_CODES 部分重叠但独立维护；无座不在列）
CANDIDATE_SEAT_CODES: Dict[str, str] = {
    "商务座": "9", "特等座": "P", "优选一等座": "D",
    "一等座": "M", "二等座": "O",
    "高级软卧": "6", "软卧": "4", "动卧": "F", "硬卧": "3", "软座": "2", "硬座": "1",
}

# 卧铺类（下铺标志为1）
LOWER_BERTH_SEATS = {"硬卧", "软卧", "高级软卧", "动卧", "软卧/动卧一等卧"}

# 兑现时效默认值（分钟）
DEFAULT_REALIZE_LIMIT = "360"


def _build_passenger_info(passengers: List[dict], seat_type: str) -> str:
    """候补专用乘客串：<票种>#<姓名>#<证件code>#<证件号>#<allEncStr>#<下铺>，逗号连，末尾加,"""
    lower = "1" if seat_type in LOWER_BERTH_SEATS else "0"
    chunks = []
    for p in passengers:
        chunks.append("#".join([
            str(p.get("passenger_type", "1")),
            p.get("name", ""),
            str(p.get("id_type_code", "1")),
            p.get("id_number", ""),
            p.get("allEncStr", ""),
            lower,
        ]))
    return ",".join(chunks) + ","


def _build_secret_list(secret_str: str, hb_seat_code: str) -> str:
    """secretList = <secretStr>#<hb_seat_code>|"""
    return f"{secret_str}#{hb_seat_code}|"


def _has_active_candidate(session: BookingSession) -> bool:
    """查 queryQueue：队列里有活跃候补单（data.flag 为 True）即视为已提交成功。
    用于 submit 返回非 JSON（HTML）时核验——afterNate submit 偶发返页面 HTML 但实际已入队，
    不能只凭“非 JSON”就判失败。判据复用 Step 4 轮询既有 queryQueue 调用与 flag 语义。"""
    try:
        r = session._api_post(QUERY_QUEUE_URL, {"_json_att": ""}, referer=LINEUP_PAGE_URL)
        qdata = r.json().get("data", {})
        return qdata.get("flag") is True
    except Exception as e:
        logger.warning(f"查候补队列失败: {e}")
        return False


def submit_candidate(session: BookingSession, secret_str: str, seat_type: str,
                     passengers: List[dict]) -> Dict[str, Any]:
    """提交候补并轮询入队。
    返回 {success, reserve_no, message, step, need_human}。
    need_human=True 表示撞滑块/人脸，需人工处理。"""
    if not session.cookies_ok:
        return {"success": False, "message": "未登录12306", "step": 0, "need_human": False}
    hb_code = CANDIDATE_SEAT_CODES.get(seat_type)
    if not hb_code:
        return {"success": False, "message": f"席别 {seat_type} 不可候补", "step": 0, "need_human": False}
    if not secret_str:
        return {"success": False, "message": "secretStr 为空", "step": 0, "need_human": False}

    # 预热候补页（取 Referer 上下文）
    session.session.get(LINEUP_PAGE_URL, timeout=15, headers={
        "Referer": f"{BASE_URL}/otn/leftTicket/init?linktypeid=dc"})

    # Step 1: 提交
    r = session._api_post(SUBMIT_URL, {"secretList": _build_secret_list(secret_str, hb_code)},
                          referer=LINEUP_PAGE_URL)
    try:
        data = r.json()
    except Exception as e:
        preview = r.text[:300] if r.text else "(empty body)"
        logger.warning(f"候补提交响应非 JSON: HTTP {r.status_code}, body={preview}")
        # 非 JSON 不一定失败——afterNate submit 偶发返页面 HTML 但实际已入队。查队列核验。
        if _has_active_candidate(session):
            logger.info("提交响应非 JSON 但队列已有活跃候补单，判定提交成功（待付款）")
            return {"success": True, "message": "候补已提交，待付款",
                    "step": 1, "need_human": False, "pending_pay": True}
        return {"success": False, "message": f"提交响应解析失败 (HTTP {r.status_code}): {e}", "step": 1, "need_human": False}
    if not data.get("data", {}).get("flag"):
        # faceCheck 有值 → 需人脸
        fc = data.get("data", {}).get("faceCheck")
        if fc:
            return {"success": False, "message": "候补需人脸核验，请在12306手动候补",
                    "step": 1, "need_human": True}
        msg = data.get("data", {}).get("msg") or data.get("messages") or "提交失败"
        return {"success": False, "message": str(msg), "step": 1, "need_human": False}

    # Step 2: 初始化乘客页
    r = session._api_post(PASSENGER_INIT_URL, {"_json_att": ""}, referer=LINEUP_PAGE_URL)
    try:
        pdata = r.json().get("data", {})
    except Exception as e:
        preview = r.text[:300] if r.text else "(empty body)"
        logger.warning(f"候补初始化响应非 JSON: HTTP {r.status_code}, body={preview}")
        return {"success": False, "message": f"初始化响应解析失败 (HTTP {r.status_code}): {e}", "step": 2, "need_human": False}
    if str(pdata.get("if_check_slide_passcode")) == "1":
        return {"success": False, "message": "候补需滑块验证，请在12306手动候补",
                "step": 2, "need_human": True}
    hb_train_list = pdata.get("hbTrainList", []) or []
    jzdh = pdata.get("jzdhDiffSelect", []) or []
    realize = DEFAULT_REALIZE_LIMIT if DEFAULT_REALIZE_LIMIT in jzdh else (jzdh[0] if jzdh else DEFAULT_REALIZE_LIMIT)

    # 拼 hbTrain：从 hbTrainList 取所有 train_no（提交后 12306 会校验）
    # 首版简化：submit_candidate 签名只拿到 seat_type，无法按 config 车次 code 精确过滤。
    # 若 12306 校验不通过会返回失败 message，task 层按"提交失败继续重试"处理。
    train_nos = [item.get("train_no", "") for item in hb_train_list if item.get("train_no")]
    hb_train = "#".join(train_nos)

    # Step 3: 确认候补
    passenger_info = _build_passenger_info(passengers, seat_type)
    confirm_data = {
        "passengerInfo": passenger_info,
        "jzParam": "",
        "hbTrain": hb_train,
        "lkParam": "",
        "sessionId": "", "sig": "", "scene": "",
        "encryptedData": "",
        "if_receive_wseat": "N",
        "realize_limit_time_diff": str(realize),
        "plans": "", "tmp_train_date": "", "tmp_train_time": "",
        "add_train_flag": "N", "add_train_seat_type_code": "",
        "_json_att": "",
    }
    r = session._api_post(CONFIRM_HB_URL, confirm_data, referer=LINEUP_PAGE_URL)
    try:
        cdata = r.json().get("data", {})
    except Exception as e:
        preview = r.text[:300] if r.text else "(empty body)"
        logger.warning(f"候补确认响应非 JSON: HTTP {r.status_code}, body={preview}")
        return {"success": False, "message": f"确认响应解析失败 (HTTP {r.status_code}): {e}", "step": 3, "need_human": False}
    if cdata.get("msg"):
        return {"success": False, "message": str(cdata.get("msg")), "step": 3, "need_human": False}

    # Step 4: 轮询入队（≤30s，间隔0.3s）
    import time
    for _ in range(100):
        r = session._api_post(QUERY_QUEUE_URL, {"_json_att": ""}, referer=LINEUP_PAGE_URL)
        try:
            qdata = r.json().get("data", {})
        except Exception:
            qdata = {}
        is_async = qdata.get("isAsync")
        if is_async:
            if qdata.get("status") == "1":
                break  # 入队成功
            if qdata.get("flag") is False:
                msg = str(qdata.get("msg") or qdata)
                logger.warning(f"候补入队失败(isAsync): {msg}")
                return {"success": False, "message": msg or "排队失败",
                        "step": 4, "need_human": False}
        else:
            if qdata.get("flag") is True:
                break
            # 非异步模式也可能需要等几轮，不立即失败；继续轮询
        time.sleep(0.3)
    else:
        # 超时：记录最后一次响应，便于排查
        try:
            last_resp = json.dumps(qdata, ensure_ascii=False)
        except Exception:
            last_resp = str(qdata)
        logger.warning(f"候补入队超时，最后一轮响应: {last_resp}")
        return {"success": False, "message": "轮询入队超时", "step": 4, "need_human": False}

    # Step 5: 取候补单号
    r = session._api_post(QUERY_UNHONOUR_URL, {
        "page_no": "0", "query_start_date": "", "query_end_date": "",
    }, referer=LINEUP_PAGE_URL)
    try:
        order_list = r.json().get("data", {}).get("list", []) or []
    except Exception as e:
        return {"success": False, "message": f"取单号失败: {e}", "step": 5, "need_human": False}
    if not order_list:
        return {"success": False, "message": "未查到候补单", "step": 5, "need_human": False}
    reserve_no = order_list[0].get("reserve_no") or order_list[0].get("sequence_no") or ""
    if not reserve_no:
        return {"success": False, "message": "候补单号为空", "step": 5, "need_human": False}
    return {"success": True, "reserve_no": reserve_no, "message": "候补已提交排队", "step": 5, "need_human": False}


def get_existing_candidate_reserve_no(session: BookingSession) -> str:
    """查询已有的待兑现候补单号（用于接管已存在的候补订单，避免重复提交）。
    返回 reserve_no 或空字符串。"""
    try:
        r = session._api_post(QUERY_UNHONOUR_URL, {
            "page_no": "0", "query_start_date": "", "query_end_date": "",
        }, referer=LINEUP_PAGE_URL)
        order_list = r.json().get("data", {}).get("list", []) or []
        if order_list:
            reserve_no = order_list[0].get("reserve_no") or order_list[0].get("sequence_no") or ""
            if reserve_no:
                logger.info(f"找到已有候补单: {reserve_no}")
                return reserve_no
    except Exception as e:
        logger.warning(f"查询已有候补单失败: {e}")
    return ""


def query_candidate_status(session: BookingSession, reserve_no: str) -> Dict[str, Any]:
    """查候补单状态。返回 {status: 'pending'|'honoured'|'expired', message}。
    判据：进行中(queryUnHonourHOrder)有该单→pending；已处理(queryProcessedHOrder)→honoured/expired。"""
    if not reserve_no:
        return {"status": "expired", "message": "无候补单号"}
    # 进行中
    r = session._api_post(QUERY_UNHONOUR_URL, {
        "page_no": "0", "query_start_date": "", "query_end_date": "",
    }, referer=LINEUP_PAGE_URL)
    try:
        ongoing = r.json().get("data", {}).get("list", []) or []
    except Exception:
        ongoing = []
    for item in ongoing:
        if (item.get("reserve_no") or item.get("sequence_no")) == reserve_no:
            return {"status": "pending", "message": f"排队中，{item.get('queue_time', '')}"}
    # 已处理
    r = session._api_post(QUERY_PROCESSED_URL, {
        "page_no": "0", "query_start_date": "", "query_end_date": "",
    }, referer=LINEUP_PAGE_URL)
    try:
        processed = r.json().get("data", {}).get("list", []) or []
    except Exception:
        processed = []
    for item in processed:
        if (item.get("reserve_no") or item.get("sequence_no")) == reserve_no:
            status_code = str(item.get("reserve_status", ""))
            # 12306: 已兑现通常 status=4/成功；未兑现失效为其他值
            if status_code in ("4", "5"):
                return {"status": "honoured", "message": f"已兑现，单号 {reserve_no}"}
            return {"status": "expired", "message": f"候补失效，{item.get('fail_reason', '')}"}
    # 两边都查不到 → 视为失效
    return {"status": "expired", "message": "候补单未找到，可能已失效"}


def cancel_candidate(session: BookingSession, reserve_no: str) -> Dict[str, Any]:
    """取消候补（两段式）：reserveReturnCheck → reserveReturn 或 cancelNotComplete。"""
    if not reserve_no:
        return {"success": False, "message": "无候补单号"}
    pay_referer = f"{BASE_URL}/otn/view/lineUp_payConfirm.html"
    r = session._api_post(RESERVE_RETURN_CHECK_URL, {"sequence_no": reserve_no},
                          referer=pay_referer)
    try:
        can_return = r.json().get("data", {}).get("flag") is True
    except Exception:
        can_return = False
    if can_return:
        r = session._api_post(RESERVE_RETURN_URL, {"sequence_no": reserve_no},
                              referer=pay_referer)
        try:
            ok = r.json().get("data", {}).get("flag") is True
        except Exception:
            ok = False
        return {"success": ok, "message": "已退回" if ok else "退回失败"}
    # 不可退回 → cancelNotComplete（参数名是 reserve_no）
    r = session._api_post(CANCEL_NOT_COMPLETE_URL, {"reserve_no": reserve_no},
                          referer=pay_referer)
    try:
        ok = r.json().get("data", {}).get("flag") is True
    except Exception:
        ok = False
    return {"success": ok, "message": "已取消" if ok else "取消失败"}
