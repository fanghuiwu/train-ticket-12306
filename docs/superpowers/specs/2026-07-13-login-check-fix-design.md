# 12306 登录态真校验修复设计

## 概述

`check_session` 当前把「cookie 字段名还在」误判为「已登录」，导致失效会话被报成已登录、前端藏掉重新登录入口、用户无法重新登录。改为对必须登录才返回 JSON 的接口做真校验，失效即如实报失败并落库清 `cookies_ok`。

## 背景

现状链路：

1. 前端 `Login12306Page.vue` 进入时调 `check12306Status()` → 后端 `GET /check-12306`（`api/orders.py:133`）→ `session.check_session()`（`crawler/booking_12306.py:154`）。
2. `check_session` 判据：cookie 名集合含 `{uamtk, tk, RAIL_EXPIRY}` 之一 且 `TICKET_INIT_URL`（余票页）页面文本里**不含** `'id="J-btn-login"'`（登录按钮 id）→ 判已登录。
3. 12306 改版后余票页不再可靠含 `J-btn-login`，`has_login_form` 恒为 False，于是「有 cookie 名 + 无登录表单」恒成立 → **失效会话被误报 `success: True`**。
4. 前端 `Login12306Page.vue:182` 用 `v-if="train12306.loggedIn"` 渲染 success-box，登录区（扫码/密码/Cookie 三 tab）被替代掉，无重新登录入口。
5. 同时 `get_passengers`（`booking_12306.py:333`）从被误报已登录的会话取乘客 → `REPEAT_SUBMIT_TOKEN` 取不到 → 返回空 → 前端显示「常用乘客 0 人」/「未找到常用乘客」。表象像「账号没购票人」，实为会话失效。

实测佐证（user_id=2，2026-07-13）：
- `check_session` → `success: True, "Cookie有效，已登录12306"`
- `GET /otn/uamtk/userMessage` → HTTP 200 但 `Content-Type: text/html`（返回登录跳转页 HTML，非 JSON）
- `get_passengers` → `success: False, "未找到常用乘客"`

即 cookie 字段在、但会话已登出。

## 设计

### 1. `check_session` 增加真校验探测

`crawler/booking_12306.py` 的 `check_session`：在现有「cookie 名 + 页面」判定**通过**后，追加一次真校验——访问一个**仅登录态返回 JSON** 的接口，看响应 `Content-Type` 是否含 `json` 且能否 `json()` 解析。无法解析（HTML）→ 会话失效。

接口选用 `https://kyfw.12306.cn/otn/uamtk/userMessage`（12306 既有接口，登录有效返回 JSON `{result_code, ...}`，失效返回 HTML 登录页）。新增模块常量 `USER_MESSAGE_URL = f"{BASE_URL}/otn/uamtk/userMessage"`。

判据**不依赖具体 JSON 字段**，只看「是不是 JSON」——对 12306 字段改名/改值鲁棒。

改后逻辑骨架：

```python
def check_session(self) -> Dict[str, Any]:
    if not self.cookies_ok:
        return {"success": False, "message": "未设置Cookie"}
    try:
        resp = self.session.get(TICKET_INIT_URL, timeout=15)
        if resp.status_code != 200:
            return {"success": False, "message": f"请求失败 (HTTP {resp.status_code})"}
        text = resp.text
        cookie_names = {c.name for c in self.session.cookies}
        has_login_cookie = bool({'uamtk', 'tk', 'RAIL_EXPIRY'} & cookie_names)
        has_username = '欢迎您' in text or 'user-name' in text
        # 预筛：无任何登录态特征（既无登录 cookie 也无用户名）→ 直接判失效落库。
        # 不再用 J-btn-login 字符串判断（12306 改版使其不可靠，会误杀在线会话）。
        if not has_login_cookie and not has_username:
            logger.warning("Cookie无效或已过期")
            self._mark_logged_out()
            return {"success": False, "message": "Cookie已过期。请重新登录12306"}
        # 真校验：仅登录态返回 JSON 的接口（3 态区分权威失效与瞬时错误）
        probe = self._probe_login_alive()
        if probe == "dead":
            logger.warning("会话探测失败：userMessage 非 JSON，判定已登出")
            self._mark_logged_out()
            return {"success": False, "message": "登录已失效。请重新登录12306"}
        if probe == "unknown":
            logger.warning("会话探测不确定（网络异常/超时），不落库登出，便于重试")
            return {"success": False, "message": "登录状态校验失败，请重试"}
        logger.info("Cookie验证通过，已登录12306")
        self._extract_token(text)
        return {"success": True, "message": "Cookie有效，已登录12306"}
    except Exception as e:
        logger.error(f"验证Cookie失败: {e}")
        return {"success": False, "message": f"验证失败: {e}"}
```

> 设计修正（code-review C1）：初版用 `prelim_ok = (has_login_cookie and not has_login_form) or has_username` 把 `J-btn-login` 字符串（取反）作为预筛门——但这正是本次要抛弃的不可靠启发式，若在线页恰好含该 id 且 `has_username` 为假，会误判在线会话失效并落库（`restore` 不可恢复，粘性强）。改为「有登录 cookie 或用户名即放行到探测」，预筛只在「既无 cookie 也无用户名」这一明显失效情形短路。探测（`_probe_login_alive`）在放行后权威裁决。

### 2. 新增 `_probe_login_alive` 与 `_mark_logged_out`

同文件追加两个私有方法：

```python
def _probe_login_alive(self) -> str:
    """访问仅登录态返回 JSON 的接口。返回 'alive' | 'dead' | 'unknown'。
    - alive：HTTP 200 且响应是 JSON（在线）。
    - dead：HTTP 200 且响应非 JSON（12306 登录跳转页，权威失效）。
    - unknown：网络异常/超时/非 200（不确定，不应据此落库登出）。
    判据不依赖具体 JSON 字段，对字段改名鲁棒。"""
    try:
        r = self.session.get(USER_MESSAGE_URL, timeout=15, headers={
            "Referer": TICKET_INIT_URL, "X-Requested-With": "XMLHttpRequest",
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

def _mark_logged_out(self):
    """会话失效：清内存 + 落库 cookies_ok=False（cookie 本身保留，便于同账号重登）。"""
    self.cookies_ok = False
    try:
        self.persist()  # 复用现有持久化（写 cookies_ok=False，cookie_json 不动）
    except Exception as e:
        logger.warning(f"标记登出落库失败: {e}")
```

`persist`（`booking_12306.py` 现有方法，line 94）已会把 `self.cookies_ok` 与 `cookie_json` 一起写库；`_mark_logged_out` 复用之，**不清空 `cookie_json`**——cookie 内容保留，仅 `cookies_ok=False`，便于同账号扫码/密码重登时 session 仍带旧 cookie 上下文，cookie 注入也能直接覆盖。

> 注：执行时确认该方法实际命名为 `persist`（line 94），非 `save_to_db`。设计意图不变，仅符号名订正。

### 3. 前端无需改

`Login12306Page.vue` 已据 `train12306.loggedIn` 切换「已登录 success-box」与「登录区三 tab」。后端如实返回 `success: False` 后，`check12306Status()` 会把 `loggedIn` 置 False，登录区自动重新露出——用户即可走 Cookie/扫码/密码重新登录。无需动前端。

## 复用与不改动

- 复用：`persist`、`TICKET_INIT_URL`、`BASE_URL`、`_extract_token`、前端 `check12306Status`/`Login12306Page` 既有切换逻辑。
- 不改：`get_passengers`（其取 token 用错页是独立 bug，见「已知遗留」；本修复让会话先恢复在线，`get_passengers` 在在线会话下能否正常取乘客留待实测）、`book_ticket`/下单流程、登录三方式接口。

## 已知遗留（不在本次范围）

`get_passengers`（line 337）从 `TICKET_INIT_URL`（余票页）取 `REPEAT_SUBMIT_TOKEN`，而该 token 实属下单 `initDc` 页。本次只修登录态校验；会话恢复在线后 `get_passengers` 是否仍因 token 不对而取空，需实测确认，若仍空再单独立项修。

## 风险与边界

- **多一次请求**：`check_session` 现多打一次 `userMessage`（在线 ~0.3s）。`/check-12306` 前端仅在进入 12306 账号页时调一次，频率低，可接受。
- **网络抖动误判（已缓解）**：`_probe_login_alive` 网络 5xx/超时/异常 → 返回 `"unknown"`（非 `"dead"`）→ `check_session` 返回 `success: False` 但**不落库** `cookies_ok=False`，故不会粘性置死在线会话；用户重进页面/任务重试时探测可恢复。仅 HTTP 200+非 JSON（真实登录跳转页）才落库登出。
- **`userMessage` 改版**：12306 若下线该接口，`_probe_login_alive` 恒 `"unknown"` → 所有账号始终报「校验失败，请重试」（不落库，不误杀）。判据用「是否 JSON」而非固定字段，对字段改版鲁棒；但接口本身若消失需换接口，列入遗留监控。
- **不影响下单**：`check_session` 只读探测，不改会话状态（除 `_mark_logged_out` 清 `cookies_ok`，仅在 `probe=="dead"` 确认权威失效时）。

## 验证

1. 单元逻辑：mock `BookingSession`，`_probe_login_alive` 对 `{Content-Type: text/html, status 200}` 返回 `"dead"`、对 `application/json` 可解析体返回 `"alive"`、对超时/异常返回 `"unknown"`。`check_session` 对 `"dead"` 落库登出、对 `"unknown"` 返回失败但**不**调 `_mark_logged_out`。
2. 失效账号实测（user_id=2）：`check_session` 改后返回 `success: False, "登录已失效…"`；DB `user_sessions` 该行 `cookies_ok=0`（cookie_json 非空保留）。
3. 前端：失效账号进入「12306账号」页 → 不再显示 success-box，露出扫码/密码/Cookie 三 tab → 可重新登录。
4. 在线账号回归（用户重登后）：`check_session` → `success: True`，前端正常显示已登录 + 乘客列表。
