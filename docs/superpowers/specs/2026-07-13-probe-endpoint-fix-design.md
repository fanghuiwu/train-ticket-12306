# 修复 _probe_login_alive 探测端点选错 设计

## 概述

`_probe_login_alive`（登录态校验修复引入）用 `/otn/uamtk/userMessage` 作在线探测端点，判据「响应是否 JSON」。实测证伪：**该端点在线会话下也返回 HTML，不是 JSON**，导致探测恒判 `dead`，所有在线会话被 `_mark_logged_out` 误杀落库，前端「登录已失效」。改为用 `getPassengerDTOs`——经验证「在线返 JSON（能取乘客）、失效返 HTML」。

## 背景

2026-07-13 先后做了两件事：

1. **自动候补功能**（候补下单）：与登录态无关，已实施。
2. **登录态真校验修复**（spec `2026-07-13-login-check-fix-design.md`）：`check_session` 原本靠 `J-btn-login` 字符串启发式误报已登录；新增 `_probe_login_alive` 真校验，探测 `userMessage`，失效落库 `cookies_ok=False`。

第 2 项的探测端点选错了。实测证据（user_id=2 扫码登录在线窗口，2026-07-13）：

| 端点 | 在线时响应 | 判据结果 |
|---|---|---|
| `/otn/uamtk/userMessage`（当前用的） | HTTP 200 `text/html`（HTML 页） | 误判 `dead` ❌ |
| `/otn/confirmPassenger/getPassengerDTOs`（备用） | HTTP 200 `application/json`，`status=True`，取到 2 乘客 | 正确判 `alive` ✅ |

即 `userMessage` 在线也返 HTML，探测恒 `dead`，把在线会话当失效 `_mark_logged_out` 落库 `cookies_ok=0`，`restore` 不再加载 → 前端「登录已失效」。这与用户反馈「之前能用、现在不行；扫码登录当下能取乘客、几秒后变未登录」完全吻合——扫码本身没问题，是我的探测误杀。

## 设计

### 1. `_probe_login_alive` 改用 `getPassengerDTOs`

`crawler/booking_12306.py` 的 `_probe_login_alive`：探测端点从 `USER_MESSAGE_URL` 改为 `PASSENGER_URL`，方式从 GET 改为 **POST（带空 token）**。实测验证：空 `REPEAT_SUBMIT_TOKEN` 也能取到乘客（在线返 JSON）。

3 态语义不变（`alive`/`dead`/`unknown`）：
- POST `getPassengerDTOs`，body `REPEAT_SUBMIT_TOKEN=`（空）。
- HTTP 200 + 响应是 JSON → `alive`（在线）。
- HTTP 200 + 响应非 JSON（HTML 登录跳转页）→ `dead`（权威失效）。
- 非 200 / 异常 / JSON 解析失败 → `unknown`（不确定，不落库）。

判据仍是「响应是否 JSON」，对字段改名鲁棒——不变。

### 2. 不改 3 态返回与 check_session 接线

`_probe_login_alive` 的 `-> str` 返回（`alive`/`dead`/`unknown`）与 `check_session` 的 `probe == "dead"` / `probe == "unknown"` 分支接线**完全不动**。只换探测端点和方式。`unknown` 不落库、`dead` 落库的行为保留（final-review I-1 的粘性登出防护继续生效）。

### 3. 不引入 token 干扰

只 POST（空 token），**不先 GET 余票页取 token、不调 `_extract_token`**。原因：探测只判在线，不需真 token（实测空 token 能取乘客）；且不覆写 `self._repeat_submit_token`，避免干扰后续 `book_ticket`/`get_passengers` 的 token 上下文。

### 改后 `_probe_login_alive` 骨架

```python
def _probe_login_alive(self) -> str:
    """真校验：POST getPassengerDTOs（空 token），看响应是否 JSON。
    返回 'alive' | 'dead' | 'unknown'。
    - alive：HTTP 200 且响应是 JSON（在线，能取乘客）。
    - dead：HTTP 200 且响应非 JSON（12306 登录跳转页，权威失效）。
    - unknown：网络异常/超时/非 200（不确定，不应据此落库登出）。
    判据不依赖具体 JSON 字段，对字段改名鲁棒。
    userMessage 端点经实测在线也返 HTML，不可用，故改用 getPassengerDTOs。"""
    try:
        r = self.session.post(PASSENGER_URL, data="REPEAT_SUBMIT_TOKEN=",
                              timeout=15, headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": TICKET_INIT_URL, "Origin": BASE_URL,
            "X-Requested-With": "XMLHttpRequest",
        })
        if r.status_code != 200:
            return "unknown"
        if "json" not in r.headers.get("Content-Type", "").lower():
            return "dead"
        r.json()  # 能解析即在线；解析失败抛异常 → unknown
        return "alive"
    except Exception as e:
        logger.warning(f"_probe_login_alive 失败: {e}")
        return "unknown"
```

注意：POST body 用原始串 `"REPEAT_SUBMIT_TOKEN="`（空值），不走 `_api_post` 的 url-encode（避免空值被编码成怪异形式）；直接 `self.session.post(..., data="REPEAT_SUBMIT_TOKEN=")`，与 `get_passengers` 的 body 构造一致（`get_passengers` line 376 也是 `f"REPEAT_SUBMIT_TOKEN={quote(token)}"`，token 为空时即 `REPEAT_SUBMIT_TOKEN=`）。

## 复用与不改动

- 复用：`PASSENGER_URL`（既有常量）、`TICKET_INIT_URL`、`BASE_URL`、`check_session` 的 3 态接线、`_mark_logged_out`、`persist`。
- 不改：`check_session`（接线不变）、`_mark_logged_out`、`get_passengers`（其完整流程独立，探测不碰它的 token）、`book_ticket`、登录三方式、前端。
- `USER_MESSAGE_URL` 常量：探测不再用它。**保留**（不删，避免牵连；如确认全项目无其他引用，可在本次一并删，见验证）。

## 风险与边界

- **空 token 取乘客的稳定性**：实测空 `REPEAT_SUBMIT_TOKEN` 能取到 2 乘客。但 12306 可能对某些账号/风控态要求真 token——若探测偶发返 HTML（被判 `dead`），会误杀。判据是「是否 JSON」，若 12306 在线但 token 不对时返 JSON 错误体（`status:false`），仍判 `alive`（是 JSON），不会误杀——这是「是否 JSON」判据的优势。仅当在线也返 HTML 才误杀，而 `getPassengerDTOs` 在线返 JSON 已实测。
- **探测副作用**：POST `getPassengerDTOs` 是只读查询，不改 12306 状态。空 token 不影响后续下单 token。
- **多一次请求**：与改前一样多一次（只是端点换了），`/check-12306` 调用频率低，可接受。
- **`USER_MESSAGE_URL` 残留**：保留无副作用；若删需确认无其他引用。

## 验证

1. 在线窗口实测（user_id=2 扫码后）：`_probe_login_alive()` 返回 `"alive"`（改前返回 `"dead"`）；`check_session` 返回 `success: True`。
2. 失效会话实测（user_id=2 cookie 失效后或 user_id=3 旧失效态）：`_probe_login_alive()` 返回 `"dead"`；`check_session` 返回 `success: False`「登录已失效」并落库 `cookies_ok=0`。
3. 刷新持久回归：扫码登录后刷新页面，前端仍显示已登录 + 乘客列表（改前刷新即「登录已失效」）。
4. `USER_MESSAGE_URL` 引用扫描：`grep -r USER_MESSAGE_URL backend/`，确认仅 `_probe_login_alive`（旧版）引用；若全项目无其他引用，本次可删该常量。
