# 12306 登录态真校验修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

> **实施状态（2026-07-13）：** Tasks 1-3 已全部实施完成（subagent-driven-development + 两阶段 review）。实施期间据 review 做了两处偏离下方原始代码块的修正——以**实际代码** `backend/app/crawler/booking_12306.py` 为准，本计划下方嵌入的代码块保留原始设计供溯源：
> 1. **C1（Task 3 review）**：`check_session` 抛弃原 `prelim_ok = (has_login_cookie and not has_login_form) or has_username`（`J-btn-login` 取反会误杀在线会话），改为「有 cookie 或用户名即放行到探测」，预筛只在「既无 cookie 也无用户名」短路。详见下方 Task 3 的修正说明。
> 2. **I-1（final review）**：`_probe_login_alive` 由 `bool` 改为 3 态 `str`（`alive`/`dead`/`unknown`）：仅 `dead`（HTTP 200+非 JSON，权威失效）落库登出；`unknown`（超时/异常/非 200）返回失败但**不**落库，避免一次网络抖动粘性置死在线会话。`check_session` 探测段相应改为 `probe == "dead"` / `probe == "unknown"` 分支。Task 1 的原始代码块（bool 版）已被此修正覆盖。
> 3. 符号订正：原计划 `save_to_db` 实为 `persist`（line 94），Task 2 已据实修正。

**Goal:** 让 `check_session` 对失效会话如实返回 `success: False` 并落库清 `cookies_ok`，前端重新露出登录入口。

**Architecture:** `check_session` 现有判定通过后追加 `_probe_login_alive` 真校验（访问 `userMessage`，判据：响应是否 JSON）；新增 `_mark_logged_out` 失效时清内存 `cookies_ok=False` 并复用 `save_to_db` 落库（cookie 内容不清）。前端无需改。

**Tech Stack:** Python（requests），FastAPI，SQLite/SQLAlchemy。

**测试说明：** 本项目无 pytest/无 tests 目录（已确认 `backend/` 无 conftest、`package.json` 无 test 脚本）。验证用可运行的一次性 Python 脚本（`python -c` 或临时 `_verify_*.py`，验完即删）+ 对失效账号 user_id=2 的真实接口实测，而非 pytest。这是 writing-plans 的 TDD 在无框架环境的适配。

**关键依赖（已确认存在）：** `booking_12306.BASE_URL`（line 24）、`TICKET_INIT_URL`（line 25）、`BookingSession.persist`（line 94，会把 `self.cookies_ok` 与 `cookie_json` 一起写库）、`BookingSession._extract_token`（line 242）、`BookingSession.session`（requests.Session）、`get_session(user_id)`（line 649）。

**实测佐证（user_id=2，2026-07-13）：** `check_session` → `success: True`（误报）；`GET /otn/uamtk/userMessage` → HTTP 200 但 `Content-Type: text/html`（非 JSON，登录跳转页）；`get_passengers` → 空。即 cookie 在、会话失效。

---

## File Structure

| 文件 | 责任 | 动作 |
|---|---|---|
| `backend/app/crawler/booking_12306.py` | 新增 `USER_MESSAGE_URL` 常量、`_probe_login_alive`/`_mark_logged_out` 方法，改 `check_session` | 改 |

仅一个文件。前端不动（后端如实返回 False 后前端登录区自动露出）。

---

## Task 1: 新增 `USER_MESSAGE_URL` 常量 + `_probe_login_alive` 方法

**Files:**
- Modify: `backend/app/crawler/booking_12306.py`（常量区 line 25 附近；方法加在 `_extract_token` 之后 line ~254）

- [x] **Step 1: 新增 `USER_MESSAGE_URL` 常量**

`booking_12306.py` 的常量区（`TICKET_INIT_URL = f"{BASE_URL}/otn/leftTicket/init?linktypeid=dc"` 附近），在 `INIT_DC_URL` 之后加一行：

```python
INIT_DC_URL = f"{BASE_URL}/otn/confirmPassenger/initDc"
USER_MESSAGE_URL = f"{BASE_URL}/otn/uamtk/userMessage"
```

- [x] **Step 2: 新增 `_probe_login_alive` 方法**

在 `_extract_token` 方法之后（line ~254，`logger.warning("未提取到 REPEAT_SUBMIT_TOKEN")` 那行之后、`# ── 扫码登录 ──` 注释之前）加：

```python
    def _probe_login_alive(self) -> bool:
        """真校验：访问仅登录态返回 JSON 的接口，看响应是否 JSON。失效时 12306 返回 HTML 登录页。判据不依赖具体 JSON 字段，对字段改名鲁棒。"""
        try:
            r = self.session.get(USER_MESSAGE_URL, timeout=15, headers={
                "Referer": TICKET_INIT_URL,
                "X-Requested-With": "XMLHttpRequest",
            })
            if "json" not in r.headers.get("Content-Type", ""):
                return False
            r.json()  # 能解析即视为在线；解析失败抛异常 → False
            return True
        except Exception:
            return False
```

- [x] **Step 3: 验证 import + 常量 + 方法存在**

Run: `cd backend && python -c "import app.main; from app.crawler.booking_12306 import BookingSession, USER_MESSAGE_URL; assert hasattr(BookingSession, '_probe_login_alive'); assert USER_MESSAGE_URL.endswith('/otn/uamtk/userMessage'); print('ok')"`
Expected: `ok`

- [x] **Step 4: Commit**

```bash
git add backend/app/crawler/booking_12306.py
git commit -m "feat(login-check): 新增 USER_MESSAGE_URL 与 _probe_login_alive 真校验探测"
```

---

## Task 2: 新增 `_mark_logged_out` 方法（清内存 + 落库）

**Files:**
- Modify: `backend/app/crawler/booking_12306.py`（`_probe_login_alive` 之后）

- [x] **Step 1: 新增 `_mark_logged_out` 方法**

在 Task 1 加的 `_probe_login_alive` 方法之后追加：

```python
    def _mark_logged_out(self):
        """会话失效：清内存 cookies_ok=False，并落库（复用 persist，cookie_json 不清，便于同账号重登）。"""
        self.cookies_ok = False
        try:
            self.persist()
        except Exception as e:
            logger.warning(f"标记登出落库失败: {e}")
```

- [x] **Step 2: 验证方法存在 + persist 可用**

Run: `cd backend && python -c "import app.main; from app.crawler.booking_12306 import BookingSession; assert hasattr(BookingSession,'_mark_logged_out'); assert hasattr(BookingSession,'persist'); print('ok')"`
Expected: `ok`

- [x] **Step 3: Commit**

```bash
git add backend/app/crawler/booking_12306.py
git commit -m "feat(login-check): 新增 _mark_logged_out 失效时清 cookies_ok 并落库"
```

（注：实际执行时本仓库非 git；原计划中 `save_to_db` 为误写，实际方法名为 `persist`，已据实修正。）

---

## Task 3: 改 `check_session` 接入真校验 + 失效落库

**Files:**
- Modify: `backend/app/crawler/booking_12306.py`（`check_session` 方法，line 154-178）

- [x] **Step 1: 改 `check_session`**

把现有 `check_session` 整体替换为：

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
            # 真校验：仅登录态返回 JSON 的接口（修复 cookie 字段在但会话失效的误报）
            if not self._probe_login_alive():
                logger.warning("会话探测失败：userMessage 非 JSON，判定已登出")
                self._mark_logged_out()
                return {"success": False, "message": "登录已失效。请重新登录12306"}
            logger.info("Cookie验证通过，已登录12306")
            self._extract_token(text)
            return {"success": True, "message": "Cookie有效，已登录12306"}
        except Exception as e:
            logger.error(f"验证Cookie失败: {e}")
            return {"success": False, "message": f"验证失败: {e}"}
```

与原版差异：① 预筛只在「既无登录 cookie 也无用户名」时短路失效（调 `_mark_logged_out()` 落库）；抛弃原 `J-btn-login` 字符串启发式（12306 改版不可靠，会误杀在线会话）；② 放行后用 `_probe_login_alive()` 真校验，不通过即 `_mark_logged_out()` + 返回失败。

> 设计修正（code-review C1）：原计划 `prelim_ok = (has_login_cookie and not has_login_form) or has_username` 把 `J-btn-login`（取反）当预筛门——与「抛弃该启发式」的目标矛盾，且在线页若含该 id + 无用户名会误判失效落库（`restore` 不可恢复，粘性强）。改为「有 cookie 或用户名即放行到探测」，预筛只在明显失效情形短路。

- [x] **Step 2: 验证语法 + import**

Run: `cd backend && python -c "import app.main; from app.crawler.booking_12306 import BookingSession; import inspect; src=inspect.getsource(BookingSession.check_session); assert '_probe_login_alive' in src and '_mark_logged_out' in src; assert 'has_login_form' not in src and 'prelim_ok' not in src; print('ok')"`
Expected: `ok`

- [x] **Step 3: Commit**

```bash
git add backend/app/crawler/booking_12306.py
git commit -m "feat(login-check): check_session 接入真校验，失效如实报失败并落库"
```

---

## Task 4: 失效账号实测（user_id=2）

**Files:** 无（验证）

**前置：** user_id=2 当前为失效会话（2026-07-13 实测 `check_session` 误报 success、`userMessage` 返 HTML）。本任务验证修复后如实报失败、落库 `cookies_ok=0`、cookie_json 保留。

- [x] **Step 1: 修复前先记录现状**

Run: `cd backend && python -c "import sqlite3; c=sqlite3.connect('data.db'); print('before:', c.execute('SELECT user_id, cookies_ok, length(cookie_json) FROM user_sessions WHERE user_id=2').fetchone()); c.close()"`
Expected: `before: (2, 1, 443)`（修复前 cookies_ok=1）

- [x] **Step 2: 调 `check_session`，确认如实报失败**

Run: `cd backend && PYTHONIOENCODING=utf-8 python -c "import app.main; from app.crawler.booking_12306 import get_session; s=get_session('2'); r=s.check_session(); print('result:', r); print('cookies_ok:', s.cookies_ok)"`
Expected:
- 日志含 `会话探测失败：userMessage 非 JSON，判定已登出`（或 `Cookie无效或已过期`）
- `result: {'success': False, 'message': '登录已失效。请重新登录12306'}`（或 `Cookie已过期…`）
- `cookies_ok: False`

- [x] **Step 3: 确认落库 `cookies_ok=0` 且 cookie_json 保留**

Run: `cd backend && python -c "import sqlite3; c=sqlite3.connect('data.db'); print('after:', c.execute('SELECT user_id, cookies_ok, length(cookie_json) FROM user_sessions WHERE user_id=2').fetchone()); c.close()"`
Expected: `after: (2, 0, 443)`（cookies_ok=0，cookie_json 长度仍 443 非空）

- [x] **Step 4: 模拟在线会话回归（mock 验证真校验通过路径）**

`backend/_verify_probe.py`：
```python
import app.main
from unittest.mock import patch, MagicMock
from app.crawler.booking_12306 import get_session

s = get_session('2')

# 1) userMessage 返回 JSON → 在线
resp_ok = MagicMock(); resp_ok.headers = {"Content-Type": "application/json;charset=UTF-8"}
resp_ok.json.return_value = {"result_code": 0}
with patch.object(s.session, 'get', return_value=resp_ok):
    assert s._probe_login_alive() is True, "JSON 响应应判在线"
print("probe-online: ok")

# 2) userMessage 返回 HTML → 失效
resp_html = MagicMock(); resp_html.headers = {"Content-Type": "text/html;charset=UTF-8"}
with patch.object(s.session, 'get', return_value=resp_html):
    assert s._probe_login_alive() is False, "HTML 响应应判失效"
print("probe-dead: ok")
```
Run: `cd backend && PYTHONIOENCODING=utf-8 python _verify_probe.py`
Expected: 两行 `... : ok`。然后删 `_verify_probe.py`。

**注：** Step 2-3 依赖 user_id=2 会话仍处于失效态。若 12306 已恢复该会话或账号已被重登为在线，Step 2 会返回 success: True——此时可改用其他已知失效账号，或手动把 user_sessions 里该行 cookies_ok 置 1 后再测（但真在线会话探测会通过，不应强测失败路径）。

---

## Self-Review 已完成

- **Spec 覆盖**：`USER_MESSAGE_URL` 常量 + `_probe_login_alive`（Task1）→ `_mark_logged_out`（Task2）→ `check_session` 接入真校验+失效落库（Task3）→ 失效实测+落库+在线 mock 回归（Task4）→ spec「设计」1/2/3、复用、风险、验证全覆盖。前端「无需改」spec 已述，无对应任务（正确）。
- **Placeholder**：无 TBD/TODO；Step 4 注释说明失效账号可能变动时的处理，非占位。
- **类型/签名一致**：`_probe_login_alive(self)->bool`、`_mark_logged_out(self)`、`USER_MESSAGE_URL` 在 Task1 定义、Task3 调用一致；`save_to_db` 复用现有签名；`check_session` 返回 `Dict[str,Any]` 与原签名一致。
- **遗留**：`get_passengers` 取 token 用错页（spec「已知遗留」）不在本计划，不混入。
