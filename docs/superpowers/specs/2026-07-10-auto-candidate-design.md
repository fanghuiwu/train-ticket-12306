# 自动候补功能设计

## 概述

为自动抢票功能增加「候补」能力：抢票任务查到无票时，自动调用 12306 官方候补接口提交排队，系统兑现有票后自动成交。候补与抢票复用同一任务，失败（查到无票且可候补）后自动转入候补。

## 背景

当前抢票任务（`backend/app/auto_grab/task.py`）在查到无票时只是按 `interval` 反复重试查询余票，不会进入 12306 官方候补队列。12306 的「候补」是一套独立于普通下单的机制：无票时官方排队，系统有余票时自动兑现。项目目前完全无候补实现（`booking_12306.py` 的命中仅是普通下单的「排队查询」`getQueueCount`，非候补）。

## 候补接口协议（已查证）

来源：`myxtype/12306-train-assistant`（Python，2026 年活跃维护）+ `zhulingbiezhi/go12306` 交叉验证。所有路径前缀 `https://kyfw.12306.cn`，`application/x-www-form-urlencoded`，**不传 `REPEAT_SUBMIT_TOKEN`**（与普通下单的本质区别）。

| 步骤 | 方法 | 路径 | 用途 | 关键参数 |
|---|---|---|---|---|
| 1 | POST | `/otn/afterNate/submitOrderRequest` | 候补提交 | `secretList=<secretStr>#<hb_seat_code>\|` |
| 2 | POST | `/otn/afterNate/passengerInitApi` | 初始化，取候补车次列表+兑现时长 | `_json_att` |
| 3 | POST | `/otn/afterNate/confirmHB` | 确认候补下单 | `passengerInfo`/`hbTrain`/`realize_limit_time_diff` |
| 4 | POST | `/otn/afterNate/queryQueue` | 轮询入队（`status==1` 成功） | `_json_att` |
| 5 | POST | `/otn/afterNateOrder/queryUnHonourHOrder` | 取候补单号 `reserve_no` | `page_no`/日期范围 |

**触发条件**：目标席别值 == "无" 且 `leftTicket parts[37].houbu_train_flag == "1"`（车次开放候补）且 `secretStr` 非空。无座不可候补。

**乘客串格式**（候补专用，与普通下单不同）：
```
passengerInfo = "<票种>#<姓名>#<证件code>#<证件号>#<allEncStr>#<下铺>" 逗号连，末尾加 ","
下铺标志：席别 ∈ {硬卧3,软卧4,高级软卧6,动卧F,软卧/动卧一等卧} 时为 1，否则 0
```

**候补席别码**（单字符，独立维护）：商务座`9`、特等座`P`、优选一等座`D`、一等座`M`、二等座`O`、高级软卧`6`、软卧`4`、动卧`F`、硬卧`3`、软座`2`、硬座`1`（无座不在列）。

**风控**：`passengerInitApi` 可能要求滑块（`if_check_slide_passcode==1`）、`submitOrderRequest` 可能要求人脸（`faceCheck`）——主流开源项目均无法自动处理，本项目遇到即标 failed 提示人工。

**取消**（两段式）：`reserveReturnCheck` → 可退回走 `reserveReturn`，否则走 `cancelNotComplete`。参数 `sequence_no`（=reserve_no）。

## 设计

### 1. 新增模块 `backend/app/crawler/candidate_12306.py`

函数式接口，复用 `BookingSession`（同账号 Cookie/登录/`get_passengers`/`_api_post`），不修改 `BookingSession` 类。

```python
# 候补席别码（单字符，与 booking 的 SEAT_TYPE_CODES 部分重叠但独立维护；无座不在列）
CANDIDATE_SEAT_CODES = {
    "商务座": "9", "特等座": "P", "优选一等座": "D",
    "一等座": "M", "二等座": "O",
    "高级软卧": "6", "软卧": "4", "动卧": "F", "硬卧": "3", "软座": "2", "硬座": "1",
}

def submit_candidate(session, secret_str, seat_type, passengers) -> dict:
    """提交候补并轮询入队。返回 {success, reserve_no, message, step, need_human}"""

def query_candidate_status(session, reserve_no) -> dict:
    """查候补单状态。返回 {status: 'pending'|'honoured'|'expired', message}。
    判据：queryUnHonourHOrder（进行中）有该 reserve_no → pending；
    queryProcessedHOrder（已处理）且兑现 → honoured；候补失效 → expired。"""

def cancel_candidate(session, reserve_no) -> dict:
    """取消候补：reserveReturnCheck → reserveReturn 或 cancelNotComplete"""
```

职责单一：只管候补协议。会话与乘客数据来自 `BookingSession`，与 `booking_12306.py` 同级。

### 2. 状态机扩展

```
waiting（等待开售）→ running（查余票循环）
   ├─ 有票 → book_ticket（现有）→ success
   └─ 无票 且 可候补（parts[37]=="1" 且 该席别=="无" 且 席别≠无座）
        → submit_candidate
        ├─ 成功 → hb_waiting（轮询候补状态，~5min/次）
        │    ├─ 兑现成功 → success
        │    ├─ 失效/到期 → failed("候补未兑现")
        │    └─ 撞滑块/人脸 → failed("需人工候补")
        └─ 提交失败 → 继续 running 重试
```

无票且无任何可候补车次时，保持 running 继续重试（现有行为）。

### 3. `task.py` 改动

- `_run()` 循环「无票」分支（现 ~159-160）增加候补尝试：调 `_try_candidate(tickets)` 找第一个「无票且可候补」的席别 → `submit_candidate`；成功则置 `hb_reserve_no`、`status="hb_waiting"`、`break` 退出查询循环；`need_human` 则 failed。
- `_run()` 末尾 `while` 之后新增候补轮询段：`if status=="hb_waiting": _poll_candidate(session)`，每 ~5 分钟 `query_candidate_status`，兑现→success，失效→failed。
- 新增 `_try_candidate(tickets)`：遍历监控车次，返回第一个可候补的 `(ticket, seat_type)`（ticket 为后端 `TicketResponse`，其 `secret_str` 字段供候补提交用）或 None。
- 新增 `_poll_candidate(session)`：分段 sleep 5 分钟循环检查，响应取消。
- `cancel()` 时若 `status=="hb_waiting"` 且有 `hb_reserve_no`：调 `cancel_candidate` 撤 12306 候补单再标 cancelled。
- `manager.mark_running_as_failed_on_startup` filter 含 `hb_waiting`（重启后候补任务标 failed，协程无法恢复断点）。

### 4. 数据结构改动

**`schemas/ticket.py`**：`SeatInfo` 加 `can_candidate: bool = False`。

**`crawler_12306.py._parse_ticket_info`**：解析 `parts[37]`（`houbu_train_flag`），值 `"1"` 时给该车次的无票席别（且非无座）置 `can_candidate=True`。

**`auto_grab/schemas.py`**：
- `GrabTaskStatus` 加 `hb_reserve_no: Optional[str] = None`；`status` 注释加 `hb_waiting`。

**`db/models.py`**：
- `GrabTaskRow` 加 `hb_reserve_no = Column(String, nullable=True)`（持久化，重启后能继续查/取消）；`status` 注释加 `hb_waiting`。

**`auto_grab/manager.py`**：
- `_row_to_status` 透传 `hb_reserve_no`。
- `mark_running_as_failed_on_startup` filter 扩为 `status.in_(["running","waiting","hb_waiting"])`。

### 5. 前端改动（轻量）

**`GrabPage.vue`**：
- `statusMap` 加 `hb_waiting: { text: '候补中', color: 'var(--neon-yellow)' }`。
- `hasRunning`、取消按钮 `v-if` 含 `hb_waiting`（候补中可取消，后端同步撤候补）。
- `TrainCard` 可选显示「可候补」角标（基于 `seat.can_candidate`）——锦上添花，非必须。

**`App.vue`** 首页倒计时 filter 含 `hb_waiting`（活跃任务统一纳入；候补中车次已开售，倒计时显示「已开售·抢票中」）。

**API**：无新增。取消复用现有 `/grab/{task_id}/cancel`。

## 复用与不改动

- 复用：`BookingSession`（Cookie/登录/SM4/扫码/`get_passengers`/`_api_post`）、`crawler` 余票查询、`create_order_db`、现有 `/grab/*` API。
- 不改：`GrabTaskConfig`（现有 trains/seats/passengers 足够，候补自动判定）、`booking_12306.py` 普通下单逻辑、`FilterBar`。

## 风险与边界

- **风控**：滑块/人脸无法自动绕过，遇即 failed 提示人工。不接打码平台（费用+不稳定+封号风险）。
- **重启丢失**：hb_waiting 任务重启后标 failed（与 waiting/running 同），用户重创。持久化+重建候补轮询远超本次范围。
- **兑现时效**：`realize_limit_time_diff` 默认 "360"（分钟），从 `passengerInitApi` 的 `jzdhDiffSelect` 取，优先 "360"。
- **候补席别**：无座不可候补，提交前过滤。
- **时区**：沿用 naive 本地时间，与现有 task 一致。
- **未确认项**：候补排队人数上限、单账号候补单数量上限的具体数值（12306 业务规则，源码无，需官方帮助页或实测）——不影响实现，遇超限 12306 会返回失败，按 message 提示。

## 验证

1. `candidate_12306.py` 单元逻辑：构造 mock BookingSession，验证 `secretList`/`passengerInfo`/`hbTrain` 拼装格式正确（与查证报告一致）。
2. `crawler_12306.py`：查无票车次，确认 `parts[37]=="1"` 的席别 `can_candidate=True`。
3. 端到端：登录 12306 → 创建抢票任务选一个已无票且开放候补的车次 → 观察 status 转 `hb_waiting`、`hb_reserve_no` 有值 → 取消任务确认 12306 候补单已撤。
4. 风控路径：若撞滑块/人脸，任务 failed 且文案提示「需人工候补」。
5. 前端 `npm run build` 无报错；GrabPage 显示「候补中」状态。
