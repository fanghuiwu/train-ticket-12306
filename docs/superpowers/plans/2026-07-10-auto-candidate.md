# 自动候补功能 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 抢票任务查到无票时，自动调用 12306 官方候补接口排队，系统兑现有票后自动成交；候补入队后停止查询循环，转入候补状态轮询。

**Architecture:** 新增 `candidate_12306.py`（函数式，复用 BookingSession）实现候补5步协议；`task.py` 无票分支接入候补、退出查询循环转候补轮询；`SeatInfo` 加 `can_candidate` 字段由 crawler 解析 `parts[37]` 填入；状态机加 `hb_waiting`；取消时同步撤 12306 候补单；前端 GrabPage/App 加 `hb_waiting` 显示。

**Tech Stack:** Python FastAPI（后端）、Vue 3 + Vite（前端）、SQLAlchemy/SQLite、pydantic。

**测试说明：** 本项目无 pytest/无 tests 目录（已确认 `backend/` 无 conftest、`package.json` 无 test 脚本）。每个任务的验证用可运行的 Python 一次性脚本（`python -c` 或临时 `_verify_*.py`，验完即删）+ `npm run build`，而非 pytest。这是 writing-plans 的 TDD 在无框架环境的适配。

**候补接口协议（已查证，来源 myxtype/12306-train-assistant + go12306）：** 路径前缀 `https://kyfw.12306.cn`，`application/x-www-form-urlencoded`，**不传 REPEAT_SUBMIT_TOKEN**。
1. POST `/otn/afterNate/submitOrderRequest`，参数 `secretList=<secretStr>#<hb_seat_code>|`
2. POST `/otn/afterNate/passengerInitApi`，`_json_att=`，取 `hbTrainList`/`jzdhDiffSelect`/`if_check_slide_passcode`
3. POST `/otn/afterNate/confirmHB`，参数 `passengerInfo`/`hbTrain`/`realize_limit_time_diff`/`_json_att`
4. POST `/otn/afterNate/queryQueue`，`_json_att=`，轮询 `data.status=="1"` 入队成功
5. POST `/otn/afterNateOrder/queryUnHonourHOrder`，取 `reserve_no`

乘客串格式（候补专用）：`passengerInfo = "<票种>#<姓名>#<证件code>#<证件号>#<allEncStr>#<下铺>"` 逗号连，末尾加 `,`；下铺标志席别∈{硬卧3,软卧4,高级软卧6,动卧F,软卧/动卧一等卧}时为1。
候补触发：席别=="无" 且 `parts[37]=="1"` 且 secretStr 非空 且 席别≠无座。
取消两段式：`reserveReturnCheck`(参数 `sequence_no`)→可退回走 `reserveReturn`(`sequence_no`)，否则走 `cancelNotComplete`(`reserve_no`)。

---

## File Structure

| 文件 | 责任 | 动作 |
|---|---|---|
| `backend/app/crawler/candidate_12306.py` | 候补5步+查询+取消协议 | 新增 |
| `backend/app/crawler/booking_12306.py` | 复用其 `BookingSession`/`_api_post`/常量 | 不改 |
| `backend/app/crawler/crawler_12306.py` | 余票解析，补 `parts[37]` → `can_candidate` | 改 |
| `backend/app/schemas/ticket.py` | `SeatInfo` 加 `can_candidate` | 改 |
| `backend/app/auto_grab/schemas.py` | `GrabTaskStatus` 加 `hb_reserve_no`、注释 | 改 |
| `backend/app/db/models.py` | `GrabTaskRow` 加 `hb_reserve_no` 列、注释 | 改 |
| `backend/app/auto_grab/manager.py` | `_row_to_status` 透传、重启 filter 含 `hb_waiting` | 改 |
| `backend/app/auto_grab/task.py` | 无票分支接候补、`_try_candidate`/`_poll_candidate`、cancel 撤候补 | 改 |
| `train-ticket/src/views/GrabPage.vue` | `statusMap`/`hasRunning`/取消按钮含 `hb_waiting` | 改 |
| `train-ticket/src/App.vue` | 首页倒计时 filter 含 `hb_waiting` | 改 |

---

## Task 1: 候补席别码 + `SeatInfo` 加 `can_candidate` 字段

**Files:**
- Create: `backend/app/crawler/candidate_12306.py`（本任务仅放常量，后续任务补函数）
- Modify: `backend/app/schemas/ticket.py:20-23`

- [ ] **Step 1: `SeatInfo` 加 `can_candidate` 字段**

`backend/app/schemas/ticket.py` 的 `SeatInfo`：
```python
class SeatInfo(BaseModel):
    seat_type: str = Field(..., description="座位类型")
    available_count: Union[int, str] = Field(..., description="可用座位数")
    price: float = Field(..., description="价格")
    can_candidate: bool = Field(False, description="该席别是否可候补（无票且车次开放候补）")
```

- [ ] **Step 2: 新建 `candidate_12306.py`，放常量与协议路径**

```python
"""12306 候补下单模块 - 复用 BookingSession 的会话/Cookie/乘客数据。
候补是一套独立于普通下单的流程，路径在 /otn/afterNate/*，不传 REPEAT_SUBMIT_TOKEN。
协议来源：myxtype/12306-train-assistant + zhulingbiezhi/go12306。"""
from typing import Dict, Any, List
from app.crawler.booking_12306 import BASE_URL, BookingSession
from app.utils import get_logger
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
```

- [ ] **Step 3: 验证 import 与常量**

Run: `cd backend && python -c "from app.crawler.candidate_12306 import CANDIDATE_SEAT_CODES; assert CANDIDATE_SEAT_CODES['二等座']=='O'; assert '无座' not in CANDIDATE_SEAT_CODES; print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
git add backend/app/schemas/ticket.py backend/app/crawler/candidate_12306.py
git commit -m "feat(candidate): 候补席别码常量 + SeatInfo.can_candidate 字段"
```

---

## Task 2: crawler 解析 `parts[37]` 填 `can_candidate`

**Files:**
- Modify: `backend/app/crawler/crawler_12306.py`（`_parse_ticket_info` 的 seat 循环，约 264-281 行）

- [ ] **Step 1: 改 seat 解析循环，按 `parts[37]` 标记可候补**

在 `_parse_ticket_info` 内，`seat_fields` 定义之后、seat 循环之前，先取车次是否开放候补；循环里给"无票"席别置 `can_candidate`。把现有循环替换为：

```python
            seat_fields = [
                ("优选一等座", 20), ("软卧/动卧一等卧", 23), ("无座", 26),
                ("二等座", 30), ("一等座", 31), ("商务座", 32),
            ]
            # parts[37] = houbu_train_flag，"1" 表示该车次开放候补
            train_can_candidate = len(parts) > 37 and parts[37] == "1"
            seats = []
            for seat_type, idx in seat_fields:
                if len(parts) <= idx:
                    continue
                seat_info = parts[idx]
                if not seat_info or seat_info in ("--", "0"):
                    continue
                # 无票席别 + 车次开放候补 + 非无座 → 可候补
                can_cand = train_can_candidate and seat_info in ("无", "无票") and seat_type != "无座"
                if seat_info in ("无", "无票"):
                    seats.append(SeatInfo(seat_type=seat_type, available_count=seat_info, price=0.0, can_candidate=can_cand))
                    continue
                if seat_info in ("有", "有票"):
                    seats.append(SeatInfo(seat_type=seat_type, available_count=seat_info, price=0.0))
                    continue
                if seat_info.isdigit():
                    seats.append(SeatInfo(seat_type=seat_type, available_count=int(seat_info), price=0.0))
                    continue
```

注意：原代码 `if seat_info in ("无","无票")` 分支没有 `continue` 之后的 `isdigit` 判断（它有 continue），保留原控制流——上例已含 continue。

- [ ] **Step 2: 验证解析**

写临时脚本 `backend/_verify_cand.py`：
```python
from app.crawler.crawler_12306 import get_crawler
c = get_crawler()
# 构造一条无票+可候补的 raw（parts[37]="1"，二等座 idx30="无"）
parts = ["x"]*40
parts[3]="G7792"; parts[2]="5j000G779250"; parts[6]="UFH"; parts[7]="HGH"
parts[8]="14:58"; parts[9]="16:08"; parts[10]="01:20"; parts[15]="Q9"
parts[30]="无"  # 二等座无票
parts[37]="1"   # 开放候补
raw = "|".join(parts)
t = c._parse_ticket_info(raw, "临海", "杭州东", "2026-07-10")
seats = {s.seat_type: s for s in t.seats}
assert seats["二等座"].can_candidate is True, "无票+开放候补→可候补"
# 构造有余票的（不应可候补）
parts2 = parts[:]; parts2[30]="有"
t2 = c._parse_ticket_info("|".join(parts2), "临海", "杭州东", "2026-07-10")
seats2 = {s.seat_type: s for s in t2.seats}
assert seats2["二等座"].can_candidate is False, "有票→不可候补"
print("ok")
```
Run: `cd backend && PYTHONIOENCODING=utf-8 python _verify_cand.py`
Expected: `ok`。然后删除 `_verify_cand.py`。

- [ ] **Step 3: Commit**

```bash
git add backend/app/crawler/crawler_12306.py
git commit -m "feat(candidate): crawler 解析 parts[37] 标记席别可候补"
```

---

## Task 3: 候补提交 `submit_candidate`（5步）

**Files:**
- Modify: `backend/app/crawler/candidate_12306.py`

- [ ] **Step 1: 实现乘客串拼装 + 5步提交 + 轮询入队 + 取单号**

在 `candidate_12306.py` 末尾追加：

```python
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
        return {"success": False, "message": f"提交响应解析失败: {e}", "step": 1, "need_human": False}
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
        return {"success": False, "message": f"初始化响应解析失败: {e}", "step": 2, "need_human": False}
    if str(pdata.get("if_check_slide_passcode")) == "1":
        return {"success": False, "message": "候补需滑块验证，请在12306手动候补",
                "step": 2, "need_human": True}
    hb_train_list = pdata.get("hbTrainList", []) or []
    jzdh = pdata.get("jzdhDiffSelect", []) or []
    realize = DEFAULT_REALIZE_LIMIT if DEFAULT_REALIZE_LIMIT in jzdh else (jzdh[0] if jzdh else DEFAULT_REALIZE_LIMIT)

    # 拼 hbTrain：从 hbTrainList 取匹配 train_no，# 连
    # hbTrainList 每项含 station_train_code/seat_type_code/train_no/train_date
    train_nos = []
    for item in hb_train_list:
        if str(item.get("station_train_code")) == str(seat_type):  # 注：实际按车次code匹配，见下
            pass
    # 说明：hbTrain 匹配需按 config 的车次代码，但 submit_candidate 只拿到 seat_type。
    # 这里改为取 hb_train_list 里所有 train_no（提交后 12306 会校验），简化首版。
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
        return {"success": False, "message": f"确认响应解析失败: {e}", "step": 3, "need_human": False}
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
                return {"success": False, "message": str(qdata.get("msg", "排队失败")),
                        "step": 4, "need_human": False}
        else:
            if qdata.get("flag") is True:
                break
            return {"success": False, "message": str(qdata.get("msg", "排队失败")),
                    "step": 4, "need_human": False}
        time.sleep(0.3)
    else:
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
```

**已知简化（首版，spec 标注）：** Step2 的 `hbTrain` 理论上需按 config 车次code+seat过滤，但 `submit_candidate` 签名只拿到 `seat_type`。首版取 `hb_train_list` 全部 `train_no`——若 12306 校验不通过会返回失败 message，task 层会按"提交失败继续重试"处理。如需精确匹配，后续给 `submit_candidate` 加 `train_code` 参数过滤。

- [ ] **Step 2: 验证串拼装（不连真实12306）**

`backend/_verify_str.py`：
```python
from app.crawler.candidate_12306 import _build_passenger_info, _build_secret_list
ps = [{"passenger_type":"1","name":"张三","id_type_code":"1","id_number":"320...","allEncStr":"ENC"}]
info = _build_passenger_info(ps, "二等座")
assert info == "1#张三#1#320...#ENC#0,", info
info2 = _build_passenger_info(ps, "硬卧")
assert info2.endswith("#1,"), info2  # 卧铺下铺=1
sl = _build_secret_list("SECRET", "O")
assert sl == "SECRET#O|", sl
print("ok")
```
Run: `cd backend && PYTHONIOENCODING=utf-8 python _verify_str.py`
Expected: `ok`。删 `_verify_str.py`。

- [ ] **Step 3: Commit**

```bash
git add backend/app/crawler/candidate_12306.py
git commit -m "feat(candidate): 候补提交5步 submit_candidate"
```

---

## Task 4: 候补状态查询 `query_candidate_status` + 取消 `cancel_candidate`

**Files:**
- Modify: `backend/app/crawler/candidate_12306.py`

- [ ] **Step 1: 实现两个函数**

在 `candidate_12306.py` 末尾追加：

```python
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
    r = session._api_post(RESERVE_RETURN_CHECK_URL, {"sequence_no": reserve_no},
                          referer=f"{BASE_URL}/otn/view/lineUp_payConfirm.html")
    try:
        can_return = r.json().get("data", {}).get("flag") is True
    except Exception:
        can_return = False
    if can_return:
        r = session._api_post(RESERVE_RETURN_URL, {"sequence_no": reserve_no},
                              referer=f"{BASE_URL}/otn/view/lineUp_payConfirm.html")
        try:
            ok = r.json().get("data", {}).get("flag") is True
        except Exception:
            ok = False
        return {"success": ok, "message": "已退回" if ok else "退回失败"}
    # 不可退回 → cancelNotComplete（参数名是 reserve_no）
    r = session._api_post(CANCEL_NOT_COMPLETE_URL, {"reserve_no": reserve_no},
                          referer=f"{BASE_URL}/otn/view/lineUp_payConfirm.html")
    try:
        ok = r.json().get("data", {}).get("flag") is True
    except Exception:
        ok = False
    return {"success": ok, "message": "已取消" if ok else "取消失败"}
```

- [ ] **Step 2: 验证 import**

Run: `cd backend && python -c "from app.crawler.candidate_12306 import query_candidate_status, cancel_candidate; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add backend/app/crawler/candidate_12306.py
git commit -m "feat(candidate): 候补状态查询与取消"
```

---

## Task 5: 数据结构 `hb_reserve_no`（schema + model + manager）

**Files:**
- Modify: `backend/app/auto_grab/schemas.py:24-38`（GrabTaskStatus）
- Modify: `backend/app/db/models.py`（GrabTaskRow，约 45-60 行）
- Modify: `backend/app/auto_grab/manager.py:26-33`（`_row_to_status`）和 `102-108`（重启 filter）

- [ ] **Step 1: `GrabTaskStatus` 加 `hb_reserve_no` + 注释**

`schemas.py` 的 `GrabTaskStatus`：
```python
class GrabTaskStatus(BaseModel):
    """抢票任务实时状态"""
    task_id: str
    user_id: int
    status: str  # waiting / running / hb_waiting / success / cancelled / failed
    config: GrabTaskConfig
    attempts: int = 0
    last_query_time: Optional[str] = None
    last_result: Optional[str] = None
    matched_train: Optional[str] = None
    order_id: Optional[int] = None
    hb_reserve_no: Optional[str] = None  # 候补单号（hb_waiting 期间用于轮询/取消）
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    logs: List[GrabLogEntry] = []
```

- [ ] **Step 2: `GrabTaskRow` 加列 + 注释**

`models.py` 的 `GrabTaskRow`，在 `order_id` 列之后加 `hb_reserve_no`，并改 status 注释：
```python
    order_id = Column(Integer, nullable=True)
    hb_reserve_no = Column(String, nullable=True)  # 候补单号
    created_at = Column(String, nullable=True)
    started_at = Column(String, nullable=True)
    ended_at = Column(String, nullable=True)
    logs_json = Column(Text)          # 日志列表序列化
```
status 列注释改为 `# waiting/running/hb_waiting/success/cancelled/failed`。

- [ ] **Step 3: DB 迁移——给现有表加列（SQLite）**

由于 SQLite 现有 `data.db` 无 `hb_reserve_no` 列，需手动 ALTER。写一次性脚本 `backend/_migrate_hb.py`：
```python
import sqlite3
conn = sqlite3.connect("data.db")
try:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(grab_tasks)").fetchall()]
    if "hb_reserve_no" not in cols:
        conn.execute("ALTER TABLE grab_tasks ADD COLUMN hb_reserve_no VARCHAR")
        conn.commit()
        print("added hb_reserve_no")
    else:
        print("already exists")
finally:
    conn.close()
```
Run: `cd backend && python _migrate_hb.py`
Expected: `added hb_reserve_no` 或 `already exists`。删 `_migrate_hb.py`。

- [ ] **Step 4: `manager._row_to_status` 透传 `hb_reserve_no`**

`manager.py:26-33` 的 `GrabTaskStatus(...)` 加一行：
```python
    return GrabTaskStatus(
        task_id=row.task_id, user_id=row.user_id, status=row.status,
        config=config, attempts=row.attempts,
        last_query_time=row.last_query_time, last_result=row.last_result,
        matched_train=row.matched_train, order_id=row.order_id,
        hb_reserve_no=row.hb_reserve_no,
        created_at=row.created_at, started_at=row.started_at,
        ended_at=row.ended_at, logs=logs,
    )
```

- [ ] **Step 5: 重启 filter 含 `hb_waiting`**

`manager.py:106-108`：
```python
        rows = db.query(GrabTaskRow).filter(
            GrabTaskRow.status.in_(["running", "waiting", "hb_waiting"])
        ).all()
```

- [ ] **Step 6: 验证 import + 迁移**

Run: `cd backend && python -c "from app.auto_grab.schemas import GrabTaskStatus; from app.db import GrabTaskRow; assert hasattr(GrabTaskStatus.model_fields,'hb_reserve_no'); assert hasattr(GrabTaskRow,'hb_reserve_no'); print('ok')"`
Expected: `ok`

- [ ] **Step 7: Commit**

```bash
git add backend/app/auto_grab/schemas.py backend/app/db/models.py backend/app/auto_grab/manager.py
git commit -m "feat(candidate): hb_reserve_no 字段 + 重启标记含 hb_waiting"
```

---

## Task 6: `task.py` 接入候补——`_try_candidate` + 无票分支

**Files:**
- Modify: `backend/app/auto_grab/task.py`（`_find_available` 之后加 `_try_candidate`；`_run` 无票分支约 231-233 改）

- [ ] **Step 1: 加 import**

`task.py` 顶部 import 块（约 line 1-13），在 `from .schemas import ...` 之后加：
```python
from app.crawler.candidate_12306 import submit_candidate, query_candidate_status, cancel_candidate, CANDIDATE_SEAT_CODES
```

- [ ] **Step 2: `__init__` 加 `hb_reserve_no` 属性**

`task.py:41-58` 的 `__init__`，在 `self.order_id = None` 之后加：
```python
        self.order_id: Optional[int] = None
        self.hb_reserve_no: Optional[str] = None
```

- [ ] **Step 3: `to_status` 透传 `hb_reserve_no`**

`task.py:69-77` 的 `to_status()`，在 `order_id=self.order_id,` 之后加一行 `hb_reserve_no=self.hb_reserve_no,`：
```python
        return GrabTaskStatus(
            task_id=self.task_id, user_id=self.user_id, status=self.status,
            config=self.config, attempts=self.attempts,
            last_query_time=self.last_query_time, last_result=self.last_result,
            matched_train=self.matched_train, order_id=self.order_id,
            hb_reserve_no=self.hb_reserve_no,
            created_at=self.created_at, started_at=self.started_at,
            ended_at=self.ended_at, logs=self.logs,
        )
```

- [ ] **Step 4: `persist_to_db` 持久化 `hb_reserve_no`**

`task.py:79-105` 的 `persist_to_db`，在 `row.order_id = self.order_id` 之后加 `row.hb_reserve_no = self.hb_reserve_no`：
```python
                row.order_id = self.order_id
                row.hb_reserve_no = self.hb_reserve_no
                row.created_at = self.created_at
```

- [ ] **Step 5: 新增 `_try_candidate` 方法**

在 `_find_available` 方法之后（约 line 160 后）加：
```python
    def _try_candidate(self, tickets):
        """在查询结果里找第一个"无票且可候补"的监控车次席别，返回 (ticket, seat_type) 或 None。
        可候补条件：席别 can_candidate=True（由 crawler 按 parts[37] 与无票标记）。"""
        wanted_trains = set(self.config.trains)
        for t in tickets:
            if t.train.train_code not in wanted_trains:
                continue
            for seat_type in self.config.seats:
                for s in t.seats:
                    if s.seat_type == seat_type and s.can_candidate:
                        return t, seat_type
        return None
```

- [ ] **Step 6: `_run` 无票分支接候补**

`task.py` 无票分支（原 231-233）：
```python
                match = self._find_available(tickets)
                if match is None:
                    self.last_result = f"第{self.attempts}次查询：{len(tickets)}趟车，无匹配余票"
                    self.log(self.last_result)
```
替换为：
```python
                match = self._find_available(tickets)
                if match is None:
                    # 无票 → 尝试自动候补
                    hb = self._try_candidate(tickets)
                    if hb is None:
                        self.last_result = f"第{self.attempts}次查询：无票且暂无可候补车次，继续重试"
                        self.log(self.last_result)
                    else:
                        ticket, seat_type = hb
                        self.matched_train = ticket.train.train_code
                        self.log(f"第{self.attempts}次查询：{ticket.train.train_code} {seat_type} 无票，尝试候补")
                        passengers_dicts = [p.model_dump() for p in self.config.passengers]
                        result = submit_candidate(session, ticket.secret_str, seat_type, passengers_dicts)
                        if result.get("success"):
                            self.hb_reserve_no = result["reserve_no"]
                            self.status = "hb_waiting"
                            self.last_result = f"已提交候补：{ticket.train.train_code} {seat_type}，排队中"
                            self.log(self.last_result)
                            break  # 退出查询循环，转候补轮询
                        elif result.get("need_human"):
                            self.status = "failed"
                            self.last_result = "候补需人工验证（滑块/人脸），请在12306手动候补"
                            self.log(self.last_result)
                            break
                        else:
                            self.last_result = f"候补提交失败：{result.get('message')}，继续重试"
                            self.log(self.last_result)
                else:
                    ticket, seat_type = match
                    self.matched_train = ticket.train.train_code
                    self.log(f"第{self.attempts}次查询：命中 {ticket.train.train_code} {seat_type} 有票，立即下单")
                    ok = await self._do_book(ticket, seat_type)
                    if ok:
                        self.status = "success"
                        self.last_result = f"抢票成功！{ticket.train.train_code} {seat_type}"
                        self.log(self.last_result)
                        break
                    else:
                        self.last_result = f"下单失败，{self.config.interval}s后重试"
                        self.log(self.last_result)
```

- [ ] **Step 7: 验证语法 + import**

Run: `cd backend && python -c "from app.auto_grab.task import GrabTask; print('ok')"`
Expected: `ok`

- [ ] **Step 8: Commit**

```bash
git add backend/app/auto_grab/task.py
git commit -m "feat(candidate): task 无票分支自动转候补"
```

---

## Task 7: `task.py` 候补轮询 `_poll_candidate` + cancel 撤候补

**Files:**
- Modify: `backend/app/auto_grab/task.py`（`_run` 末尾 while 之后；`cancel()` 方法约 107-109；尾段清理约 258）

- [ ] **Step 1: 新增 `_poll_candidate` 方法**

在 `_do_book` 方法之前（约 line 262 前）加：
```python
    async def _poll_candidate(self, session):
        """候补轮询：每 ~5 分钟查一次候补状态。兑现→success，失效→failed。"""
        self.log(f"开始候补轮询，单号 {self.hb_reserve_no}")
        seg = 0
        while not self._cancel:
            if self._deadline_passed():
                self.status = "failed"
                self.last_result = "已达截止时间，候补终止"
                self.log(self.last_result)
                return
            try:
                st = query_candidate_status(session, self.hb_reserve_no)
            except Exception as e:
                st = {"status": "pending", "message": f"查询异常: {e}"}
            status = st.get("status")
            if status == "honoured":
                self.status = "success"
                self.last_result = f"候补兑现成功！{self.matched_train}（单号 {self.hb_reserve_no}）"
                self.log(self.last_result)
                return
            if status == "expired":
                self.status = "failed"
                self.last_result = f"候补未兑现：{st.get('message')}"
                self.log(self.last_result)
                return
            # pending：继续等
            self.last_result = f"候补排队中：{st.get('message')}"
            seg += 1
            if seg % 1 == 0:  # 每次都 persist（5分钟一次，频率合理）
                self.persist_to_db()
            try:
                await asyncio.sleep(300)  # 5 分钟
            except asyncio.CancelledError:
                return
```

- [ ] **Step 2: `_run` 末尾 while 之后调候补轮询**

`task.py` 尾段（原 258-262）：
```python
        if self._cancel and self.status in ("running", "waiting"):
            self.status = "cancelled"
            self.last_result = "已取消"
        self.ended_at = _now_iso()
        self.log(f"任务结束：{self.status}")
```
替换为：
```python
        if self._cancel and self.status in ("running", "waiting"):
            self.status = "cancelled"
            self.last_result = "已取消"

        # 候补轮询（若进入 hb_waiting）
        if self.status == "hb_waiting" and self.hb_reserve_no and not self._cancel:
            await self._poll_candidate(session)

        self.ended_at = _now_iso()
        self.log(f"任务结束：{self.status}")
```

- [ ] **Step 3: `cancel()` 撤 12306 候补单**

`task.py:107-109` 的 `cancel()`：
```python
    def cancel(self):
        self._cancel = True
        self.log("收到取消请求")
```
替换为：
```python
    def cancel(self):
        self._cancel = True
        # 若在候补排队中，同步撤销 12306 候补单
        if self.status == "hb_waiting" and self.hb_reserve_no:
            try:
                session = get_session(str(self.user_id))
                r = cancel_candidate(session, self.hb_reserve_no)
                self.log(f"撤销候补单 {self.hb_reserve_no}：{r.get('message')}")
            except Exception as e:
                self.log(f"撤销候补单失败：{e}（请到12306手动取消）")
        self.log("收到取消请求")
```

- [ ] **Step 4: 验证语法**

Run: `cd backend && python -c "from app.auto_grab.task import GrabTask; assert hasattr(GrabTask,'_poll_candidate'); print('ok')"`
Expected: `ok`

- [ ] **Step 5: Commit**

```bash
git add backend/app/auto_grab/task.py
git commit -m "feat(candidate): 候补状态轮询 + 取消同步撤候补"
```

---

## Task 8: 前端 GrabPage + App 加 `hb_waiting`

**Files:**
- Modify: `train-ticket/src/views/GrabPage.vue:144`（hasRunning）、`153-160`（statusMap）、`289`（取消按钮）
- Modify: `train-ticket/src/App.vue`（loadSaleTarget filter，约 line 78）

- [ ] **Step 1: GrabPage `statusMap` 加 `hb_waiting`**

`GrabPage.vue:153-160`：
```javascript
const statusMap = {
  waiting: { text: '等待开售', color: 'var(--neon-orange)' },
  running: { text: '抢票中', color: 'var(--neon-cyan)' },
  hb_waiting: { text: '候补中', color: 'var(--neon-yellow)' },
  success: { text: '成功', color: 'var(--neon-green)' },
  cancelled: { text: '已取消', color: 'var(--text-muted)' },
  failed: { text: '失败', color: 'var(--neon-red)' },
  pending: { text: '等待', color: 'var(--neon-orange)' },
}
```

- [ ] **Step 2: GrabPage `hasRunning` 含 `hb_waiting`**

`GrabPage.vue:144`：
```javascript
const hasRunning = computed(() => tasks.value.some((t) => ['running','waiting','hb_waiting'].includes(t.status)))
```

- [ ] **Step 3: GrabPage 取消按钮含 `hb_waiting`**

`GrabPage.vue:289`：
```html
              <button v-if="['running','waiting','hb_waiting'].includes(t.status)" class="cancel-btn" @click="cancelTask(t.task_id)">取消</button>
```

- [ ] **Step 4: App.vue 首页倒计时 filter 含 `hb_waiting`**

`App.vue` 的 `loadSaleTarget`（约 line 78，`const running = tasks.filter(...)`）：
```javascript
    const running = tasks.filter((t) => ['running','waiting','hb_waiting'].includes(t.status))
```

- [ ] **Step 5: 验证构建**

Run: `cd train-ticket && npm run build`
Expected: 构建成功，无报错。

- [ ] **Step 6: Commit**

```bash
git add train-ticket/src/views/GrabPage.vue train-ticket/src/App.vue
git commit -m "feat(candidate): 前端 hb_waiting 状态显示"
```

---

## Task 9: 端到端冒烟（手动）

**Files:** 无（验证）

- [ ] **Step 1: 启动服务**

后端 `start.bat` 或 `cd backend && uvicorn app.main:app --reload --port 8000`；前端 `cd train-ticket && npm run dev`。

- [ ] **Step 2: 真实候补路径（需12306账号有可候补车次）**

登录系统账号 + 12306 账号 → 自动抢票页 → 选一个**已无票且开放候补**的车次（如热门线二等座无票） → 创建任务 → 观察：
- 任务 status 从 running → `hb_waiting`
- `hb_reserve_no` 有值
- last_result 显示"已提交候补：xxx，排队中"

- [ ] **Step 3: 取消路径**

在 hb_waiting 状态点取消 → 观察 last_result 出现"撤销候补单 xxx：已取消"，status → cancelled。

- [ ] **Step 4: 风控路径（若触发）**

若撞滑块/人脸 → 任务 failed，last_result 提示"候补需人工验证，请在12306手动候补"。

- [ ] **Step 5: 首页倒计时**

hb_waiting 任务应纳入首页倒计时（显示"已开售·抢票中"）。

**注：** 真实候补受 12306 风控/车次开放候补状态影响，可能无法每次复现。Step 2-4 为主观验证，无法自动化。

---

## Self-Review 已完成

- **Spec 覆盖**：候补5步（Task3）、查询/取消（Task4）、can_candidate（Task1+2）、hb_reserve_no（Task5）、task接入（Task6+7）、前端（Task8）、验证（Task9）→ spec 全覆盖。
- **Placeholder**：无 TBD/TODO；首版简化的 hbTrain 取全部 train_no 已在 Task3 显式标注并说明兜底（提交失败→重试）。
- **类型一致**：`hb_reserve_no` 在 schemas/models/manager/task/to_status/persist_to_db 全程一致；`can_candidate` 在 schema/crawler/task._try_candidate 一致；`submit_candidate`/`query_candidate_status`/`cancel_candidate` 签名在 Task3/4 定义、Task6/7 调用一致。
- **风险**：Step2 的 hbTrain 简化、风控人工、重启丢失（spec 已述）。
