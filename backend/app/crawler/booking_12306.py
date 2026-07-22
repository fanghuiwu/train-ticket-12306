"""12306真实订票模块 - 扫码/密码登录 + Cookie注入 + 5步订票

订票流程:
1. submitOrderRequest  - 提交订票请求
2. initDc              - 初始化确认页面,提取token
3. checkOrderInfo      - 校验订单
4. getQueueCount       - 排队查询
5. confirmSingleForQueue - 确认下单
"""

import json
import re
import time
import base64
import urllib.parse
from datetime import datetime as _dt
from typing import Optional, Dict, List, Tuple, Any
import requests
from gmssl import sm4
from app.utils import get_logger

logger = get_logger(__name__)

BASE_URL = "https://kyfw.12306.cn"
TICKET_INIT_URL = f"{BASE_URL}/otn/leftTicket/init?linktypeid=dc"
SUBMIT_ORDER_URL = f"{BASE_URL}/otn/leftTicket/submitOrderRequest"
INIT_DC_URL = f"{BASE_URL}/otn/confirmPassenger/initDc"
USER_MESSAGE_URL = f"{BASE_URL}/otn/uamtk/userMessage"
PASSENGER_URL = f"{BASE_URL}/otn/confirmPassenger/getPassengerDTOs"
CHECK_ORDER_URL = f"{BASE_URL}/otn/confirmPassenger/checkOrderInfo"
QUEUE_COUNT_URL = f"{BASE_URL}/otn/confirmPassenger/getQueueCount"
CONFIRM_QUEUE_URL = f"{BASE_URL}/otn/confirmPassenger/confirmSingleForQueue"
# 异步出票轮询：confirmSingleForQueue 返 isAsync=1 时，必须轮询 queryOrderWaitTime 拿 orderId、
# 再调 resultOrderForDcQueue 取最终结果，否则订单不会最终生成（12306 APP 会显示“订单未生成/出票失败”）
ORDER_WAIT_URL = f"{BASE_URL}/otn/confirmPassenger/queryOrderWaitTime"
RESULT_ORDER_URL = f"{BASE_URL}/otn/confirmPassenger/resultOrderForDcQueue"

# 扫码登录（12306 已迁移到 kyfw.12306.cn HTTPS 域名，旧 http://passport.12306.cn 已 404）
PASSPORT_BASE = "https://kyfw.12306.cn"
CREATE_QR64_URL = f"{PASSPORT_BASE}/passport/web/create-qr64"
CHECK_QR_URL = f"{PASSPORT_BASE}/passport/web/checkqr"
QR_APPID = "otn"

# 密码登录 (HTTP API)
SM4_KEY = "tiekeyuankp12306"
CHECK_LOGIN_VERIFY_URL = f"{BASE_URL}/passport/web/checkLoginVerify"
PASSPORT_LOGIN_URL = f"{BASE_URL}/passport/web/login"
SMS_VERIFY_URL = f"{BASE_URL}/passport/web/getMessageCode"
UAMAUTHCLIENT_URL = f"{BASE_URL}/otn/uamauthclient"


def _sm4_encrypt_password(password: str) -> str:
    """SM4 ECB 加密密码，12306要求格式: @ + base64(SM4_ECB(password))。

    注意：gmssl 的 crypt_ecb 内部已自带 PKCS7 padding，**不要**再手动 pad，
    否则双重 padding 会让密文多一块垃圾块，12306 解密得错误密码 → "用户名或密码错误"。
    实测：任意 ≤15 字节密码用本函数产出 24 字符 base64（1 个 SM4 块），
    与 12306 官网登录真实抓包的密文格式逐字节一致。
    """
    crypt = sm4.CryptSM4()
    crypt.set_key(SM4_KEY.encode(), sm4.SM4_ENCRYPT)
    enc = crypt.crypt_ecb(password.encode())  # gmssl 自带 PKCS7 padding
    return '@' + base64.b64encode(enc).decode()


SEAT_TYPE_CODES = {
    "二等座": "O", "一等座": "M", "商务座": "9",
    "特等座": "P", "硬卧": "3", "软卧": "4",
    "硬座": "1", "软座": "2", "无座": "WZ", "动卧": "F",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
}


class BookingSession:
    """封装12306会话，用于API调用"""

    def __init__(self, user_id: str = ""):
        self.user_id = str(user_id)
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(HEADERS)
        self.session.headers.update({
            "Accept-Encoding": "gzip, deflate, br",
            "Pragma": "no-cache",
            "Connection": "keep-alive",
        })
        self.cookies_ok = False
        self._repeat_submit_token = ""
        self._ticket_info_for_passenger_form = None
        self._order_request_dto = None

    # ── Cookie 管理 ──────────────────────────────

    def persist(self):
        """把当前 cookie 持久化到 DB（登录成功后调用）"""
        if not self.user_id:
            return
        try:
            from app.db import SessionLocal, UserSession
            from datetime import datetime
            cookie_dict = requests.utils.dict_from_cookiejar(self.session.cookies)
            import json
            db = SessionLocal()
            try:
                row = db.query(UserSession).filter(UserSession.user_id == int(self.user_id)).first()
                if not row:
                    row = UserSession(user_id=int(self.user_id))
                    db.add(row)
                row.cookie_json = json.dumps(cookie_dict, ensure_ascii=False)
                row.cookies_ok = self.cookies_ok
                row.updated_at = datetime.utcnow()
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"persist session failed: {e}")

    def restore(self):
        """从 DB 恢复 cookie（get_session 时调用）。

        只要 DB 里有 cookie_json 就加载进 jar，不门禁于 cookies_ok。
        cookies_ok 仅代表“上次已知是否在线”，不阻止加载 cookie——这样即使上次
        被标记登出，RAIL_EXPIRY 仍在 jar 里，check_session 可尝试免密续期，
        避免重新登录 EEE 后 12306 账号信息“丢失”（拿不回仍有效的长期凭证）。
        """
        if not self.user_id:
            return
        try:
            from app.db import SessionLocal, UserSession
            import json
            db = SessionLocal()
            try:
                row = db.query(UserSession).filter(UserSession.user_id == int(self.user_id)).first()
                if row and row.cookie_json:
                    cookie_dict = json.loads(row.cookie_json)
                    jar = requests.cookies.cookiejar_from_dict(cookie_dict)
                    self.session.cookies.update(jar)
                    # cookies_ok 仅作为“上次已知状态”提示，真实状态由 check_session 探测决定
                    self.cookies_ok = bool(row.cookies_ok)
                    if self.cookies_ok:
                        logger.info(f"Restored 12306 session for user {self.user_id}")
                    else:
                        logger.info(f"Restored cookies (last known offline) for user {self.user_id}, will probe/renew on check")
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"restore session failed: {e}")

    def set_cookies(self, cookie_str: str) -> bool:
        if not cookie_str or not cookie_str.strip():
            self.cookies_ok = False
            return False
        jar = requests.cookies.RequestsCookieJar()
        for item in cookie_str.split(';'):
            item = item.strip()
            if '=' in item:
                name, value = item.split('=', 1)
                jar.set(name.strip(), value.strip(), domain='kyfw.12306.cn')
        self.session.cookies.update(jar)
        self.cookies_ok = True
        logger.info(f"已设置 {len(jar)} 个Cookie")
        self.persist()
        return True

    def check_session(self) -> Dict[str, Any]:
        # 只要 jar 里有 cookie（哪怕上次已知为离线）就探测+续期；
        # 完全没有 cookie 才是“从未登录过”。用 jar 判断而非 cookies_ok，
        # 这样重新登录后仍可能有效的 RAIL_EXPIRY 不会被锁在 DB 里。
        if not {c.name for c in self.session.cookies}:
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
            # 真校验：探测 getPassengerDTOs，判据是“JSON 且 normal_passengers 非空”
            # （修复 cookie 字段在但会话已 noLogin 的半死态误报——仅看 Content-Type 会漏判）
            probe = self._probe_login_alive()
            if probe == "dead":
                # 会话 cookie 失效，但 RAIL_EXPIRY 可能仍在有效期内
                # → 先尝试免密续期，续回来了直接复用，续不回来才真正登出
                logger.info("会话探测为 dead，尝试用 RAIL_EXPIRY 免密续期...")
                if self._try_renew_with_rail_expiry():
                    logger.info("RAIL_EXPIRY 续期成功，会话已恢复")
                    try:
                        resp2 = self.session.get(TICKET_INIT_URL, timeout=15)
                        self._extract_token(resp2.text)
                    except Exception as e:
                        logger.warning(f"续期后重新提取 token 失败: {e}")
                    return {"success": True, "message": "会话已通过 RAIL_EXPIRY 自动续期"}
                logger.warning("会话探测失败且 RAIL_EXPIRY 续期失败，已登出")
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

    # ── 密码登录 ──────────────────────────────

    def check_login_verify(self, username: str) -> Dict[str, Any]:
        try:
            resp = self.session.post(CHECK_LOGIN_VERIFY_URL, data={
                "username": username, "appid": "otn",
            }, timeout=15)
            data = resp.json()
            if resp.status_code != 200:
                return {"success": False, "message": f"请求失败: HTTP {resp.status_code}"}
            result_code = int(data.get("result_code", -1))
            if result_code != 0:
                return {"success": False, "message": data.get("result_message", "检查失败")}
            login_check_code = int(data.get("login_check_code", -1))
            return {"success": True, "login_check_code": login_check_code}
        except Exception as e:
            logger.error(f"check_login_verify error: {e}")
            return {"success": False, "message": f"检查失败: {e}"}

    def password_login(self, username: str, password: str, sms_code: str = "") -> Dict[str, Any]:
        try:
            enc_pw = _sm4_encrypt_password(password)
            post_data = {
                "username": username, "password": enc_pw, "appid": "otn",
                "sessionId": "", "sig": "", "if_check_slide_passcode_token": "",
                "scene": "", "randCode": sms_code,
            }
            if sms_code:
                post_data["checkMode"] = "0"
            headers = {
                "Referer": f"{BASE_URL}/otn/resources/login.html",
                "Origin": BASE_URL, "isPasswordCopy": "", "appFlag": "",
            }
            resp = self.session.post(PASSPORT_LOGIN_URL, data=post_data, headers=headers, timeout=15)
            data = resp.json()
            result_code = int(data.get("result_code", -1))
            if result_code == 0:
                self._transfer_uamtk()
                self.cookies_ok = True
                self.persist()
                return {"success": True, "message": "登录成功"}
            msg = data.get("result_message", "") or data.get("msg", "") or "登录失败"
            return {"success": False, "message": msg}
        except Exception as e:
            logger.error(f"password_login error: {e}")
            return {"success": False, "message": f"登录失败: {e}"}

    def send_sms_code(self, username: str, id_card_last4: str) -> Dict[str, Any]:
        try:
            resp = self.session.post(SMS_VERIFY_URL, data={
                "appid": "otn", "username": username, "castNum": id_card_last4,
            }, timeout=15)
            data = resp.json()
            result_code = int(data.get("result_code", -1))
            msg = data.get("result_message", "")
            if result_code in (0, 6, 11):
                return {"success": True, "message": msg or "验证码已发送"}
            return {"success": False, "message": msg or "发送失败"}
        except Exception as e:
            logger.error(f"send_sms_code error: {e}")
            return {"success": False, "message": f"发送失败: {e}"}

    def _extract_token(self, page_text: str):
        for pattern in [
            r"var\s+globalRepeatSubmitToken\s*=\s*'([^']+)'",
            r'globalRepeatSubmitToken\s*=\s*"([^"]+)"',
            r"globalRepeatSubmitToken['\"]?\s*[:=]\s*['\"]([^'\"]+)",
        ]:
            match = re.search(pattern, page_text)
            if match:
                self._repeat_submit_token = match.group(1)
                logger.info(f"提取到token: {self._repeat_submit_token[:20]}...")
                return
        logger.warning("未提取到 REPEAT_SUBMIT_TOKEN")

    def _probe_login_alive(self) -> str:
        """真校验：POST getPassengerDTOs（空 token），看响应是否 JSON **且确实在线**。
        返回 'alive' | 'dead' | 'unknown'。
        - alive：HTTP 200 且响应是 JSON 且 normal_passengers 非空（在线，能取乘客）。
        - dead：HTTP 200 且响应非 JSON（12306 登录跳转页，权威失效），
                或虽是 JSON 但 data.noLogin=='true' / normal_passengers 为空
                （服务端判未登录的“半死”态：cookie 字段在但会话已登出）。
        - unknown：网络异常/超时/非 200/JSON 解析失败（不确定，不应据此落库登出）。
        判据不只看 Content-Type，还看服务端权威裁决（noLogin/normal_passengers），
        对字段改名鲁棒，且能识破“半死会话”——仅靠“是否 JSON”会把 noLogin 的 JSON 误判成在线。
        userMessage 端点经实测在线也返 HTML，不可用，故用 getPassengerDTOs。"""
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
            try:
                data = r.json()
            except Exception:
                return "unknown"
            d = data.get("data") or {}
            # 服务端权威判未登录：noLogin=true 或拿不到乘客 → 半死态，按登出处理
            if str(d.get("noLogin", "")).lower() == "true":
                return "dead"
            if not d.get("normal_passengers"):  # None 或空列表
                return "dead"
            return "alive"
        except Exception as e:
            logger.warning(f"_probe_login_alive 失败: {e}")
            return "unknown"

    def _mark_logged_out(self):
        """会话失效：清内存 cookies_ok=False，并落库（复用 persist，cookie_json 不清，便于同账号重登）。"""
        self.cookies_ok = False
        try:
            self.persist()
        except Exception as e:
            logger.warning(f"标记登出落库失败: {e}")

    def _try_renew_with_rail_expiry(self) -> bool:
        """会话 cookie 失效时，尝试用持久化的 RAIL_EXPIRY cookie 免密续会话。

        12306 没有官方 refresh_token，RAIL_EXPIRY 是登录成功后下发的“记住我”
        长期凭证（约 7~30 天）。短期会话 cookie（uamtk/tk/JSESSIONID）过期后，
        只要 RAIL_EXPIRY 仍有效，就能重新换回新的会话 cookie，无需扫码/输密码。

        续期链路（复用既有 _transfer_uamtk）：
          1) GET /otn/login/init —— 凭 RAIL_EXPIRY 触发服务端重签 uamtk cookie
          2) POST /passport/web/auth/uamtk {appid} —— 换取 newapptk
          3) POST /otn/uamauthclient {tk} —— 激活登录会话
          4) _probe_login_alive —— 探测是否真续回来了
        成功后 persist() 落库刷新后的 cookie。失败返回 False，由调用方走登出。

        设计为防御式：任何环节异常/续期失败都返回 False，不影响原有登出流程，
        最坏情况即“RAIL_EXPIRY 也过期了”，退化为请用户重新登录，不劣于现状。
        """
        cookie_names = {c.name for c in self.session.cookies}
        if "RAIL_EXPIRY" not in cookie_names:
            logger.info("无 RAIL_EXPIRY cookie，无法免密续期")
            return False
        try:
            logger.info("尝试用 RAIL_EXPIRY 免密续期会话...")
            # Step 1：访问登录初始化页，凭 RAIL_EXPIRY 让服务端重签 uamtk cookie
            self.session.get(
                f"{BASE_URL}/otn/login/init",
                timeout=15,
                headers={
                    "Referer": f"{BASE_URL}/otn/resources/login.html",
                    "User-Agent": HEADERS["User-Agent"],
                },
            )
            # Step 2+3：uamtk → newapptk → uamauthclient 激活会话
            self._transfer_uamtk()
            # Step 4：探测续期是否真的成功
            probe = self._probe_login_alive()
            if probe == "alive":
                self.cookies_ok = True
                self.persist()
                logger.info("RAIL_EXPIRY 续期成功，会话已恢复")
                return True
            logger.warning(f"RAIL_EXPIRY 续期后探测仍为 {probe}，续期失败")
            return False
        except Exception as e:
            logger.error(f"RAIL_EXPIRY 续期异常: {e}")
            return False

    # ── 扫码登录 ──────────────────────────────────

    def create_qr64(self) -> Dict[str, Any]:
        try:
            resp = self.session.post(CREATE_QR64_URL, data={"appid": QR_APPID}, timeout=15, headers={
                "Referer": f"{BASE_URL}/otn/resources/login.html",
                "Origin": BASE_URL, "X-Requested-With": "XMLHttpRequest",
            })
            data = resp.json()
            uuid_val = data.get("uuid")
            image = data.get("image", "")
            if uuid_val and int(data.get("result_code", -1)) == 0:
                logger.info(f"QR码创建成功: uuid={uuid_val[:16]}...")
                return {"success": True, "uuid": uuid_val, "image": image}
            msg = data.get("result_message", "获取二维码失败")
            return {"success": False, "message": msg}
        except Exception as e:
            logger.error(f"创建QR码失败: {e}")
            return {"success": False, "message": str(e)}

    def check_qr(self, uuid_val: str) -> Dict[str, Any]:
        try:
            resp = self.session.post(CHECK_QR_URL, data={
                "uuid": uuid_val, "appid": QR_APPID,
            }, timeout=15, headers={
                "Referer": f"{BASE_URL}/otn/resources/login.html",
                "Origin": BASE_URL, "X-Requested-With": "XMLHttpRequest",
            })
            data = resp.json()
            code = str(data.get("result_code", "-1"))
            message = data.get("result_message", "")
            if code == "2":
                self.cookies_ok = True
                logger.info("扫码登录成功, Cookie已保存")
                self._transfer_uamtk()
                self.persist()
            return {"code": code, "message": message, "success": code == "2"}
        except Exception as e:
            logger.error(f"检查QR状态失败: {e}")
            return {"code": "-1", "message": str(e), "success": False}

    def _transfer_uamtk(self):
        """扫码/密码登录后，将uamtk票据转移到 kyfw.12306.cn"""
        try:
            resp = self.session.post(f"{PASSPORT_BASE}/passport/web/auth/uamtk",
                                     data={"appid": QR_APPID}, timeout=15, headers={
                                         "Referer": f"{BASE_URL}/otn/resources/login.html",
                                         "Origin": BASE_URL,
                                     })
            data = resp.json()
            if int(data.get("result_code", -1)) != 0:
                logger.warning(f"uamtk 验证失败: {data.get('result_message', '')}")
                return
            newapptk = data.get("newapptk", "")
            if not newapptk:
                logger.warning("未获取到 newapptk")
                return
            logger.info("uamtk → newapptk 获取成功")

            resp2 = self.session.post(UAMAUTHCLIENT_URL, data={"tk": newapptk}, timeout=15, headers={
                "Referer": f"{BASE_URL}/otn/resources/login.html",
                "Origin": BASE_URL,
            })
            data2 = resp2.json()
            if int(data2.get("result_code", -1)) != 0:
                logger.warning(f"uamauthclient 失败: {data2.get('result_message', '')}")
                return
            username = data2.get("username", "") or data2.get("result_message", "")
            logger.info(f"uamauthclient 成功, 用户名: {username}")

            self.session.get(f"{BASE_URL}/otn/login/userLogin", timeout=15,
                             headers={"Referer": f"{BASE_URL}/otn/resources/login.html"})
            logger.info("已激活登录 session")
        except Exception as e:
            logger.error(f"transfer uamtk 失败: {e}")

    # ── 乘客列表 ────────────────────────────────

    def get_passengers(self) -> Dict[str, Any]:
        # 同 check_session：看 jar 里有无 cookie，而非 cookies_ok，
        # 让失效会话也能走探测 + RAIL_EXPIRY 续期
        if not {c.name for c in self.session.cookies}:
            return {"success": False, "data": [], "message": "请先设置12306 Cookie"}
        # 在线会话下空 REPEAT_SUBMIT_TOKEN 即可取到乘客（实测扫码登录后能取到）。
        # 不再先 GET 余票页取 token——globalRepeatSubmitToken 在余票页恒为 null，
        # 它属下单 initDc 页，从余票页取不到真 token，反而让服务端判 noLogin 导致取空。
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": TICKET_INIT_URL, "Origin": BASE_URL,
            "X-Requested-With": "XMLHttpRequest",
        }
        try:
            resp = self.session.post(PASSENGER_URL, data="REPEAT_SUBMIT_TOKEN=",
                                     headers=headers, timeout=15)
            result = resp.json()
            d = result.get("data") or {}
            # 会话实际未登录（半死态）：服务端判 noLogin
            # → 先尝试 RAIL_EXPIRY 免密续期，续期成功则重取一次乘客列表，
            #   续期失败或续期后仍 noLogin 才落库登出
            if str(d.get("noLogin", "")).lower() == "true":
                logger.warning("get_passengers 命中 noLogin，尝试用 RAIL_EXPIRY 续期后重试")
                if self._try_renew_with_rail_expiry():
                    try:
                        resp = self.session.post(PASSENGER_URL, data="REPEAT_SUBMIT_TOKEN=",
                                                 headers=headers, timeout=15)
                        result = resp.json()
                        d = result.get("data") or {}
                    except Exception as e:
                        logger.error(f"续期后重取乘客异常: {e}")
                        return {"success": False, "data": [], "message": f"续期后重取失败: {e}"}
                if str(d.get("noLogin", "")).lower() == "true":
                    logger.warning("RAIL_EXPIRY 续期失败或续期后仍 noLogin，已登出")
                    self._mark_logged_out()
                    return {"success": False, "data": [], "message": "登录已失效，请重新登录12306"}
            # d 为有效数据，继续下面的正常解析
            if result.get('status') and d.get('normal_passengers'):
                normal = d['normal_passengers']
                passengers = []
                for p in normal:
                    passengers.append({
                        "name": p.get("passenger_name", ""),
                        "id_type": p.get("passenger_id_type_name", "身份证"),
                        "id_type_code": p.get("passenger_id_type_code", "1"),
                        "id_number": p.get("passenger_id_no", ""),
                        "phone": p.get("mobile_no", ""),
                        "passenger_type": p.get("passenger_type", "1"),
                        "allEncStr": p.get("allEncStr", ""),
                    })
                logger.info(f"获取到 {len(passengers)} 个常用乘客")
                return {"success": True, "data": passengers,
                        "message": f"获取到 {len(passengers)} 个常用乘客"}
            return {"success": False, "data": [],
                    "message": "未找到常用乘客。请在12306官网添加乘车人"}
        except Exception as e:
            logger.error(f"获取乘客异常: {e}")
            return {"success": False, "data": [], "message": f"获取失败: {e}"}

    # ── 订票流程 ────────────────────────────────

    def _api_post(self, url: str, data: Dict[str, str], referer: str = None) -> requests.Response:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": referer or INIT_DC_URL, "Origin": BASE_URL,
            "X-Requested-With": "XMLHttpRequest",
        }
        body = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in data.items())
        resp = self.session.post(url, data=body, headers=headers, timeout=15)
        # 非 200 时日志记录，便于排查（12306 可能返回 302/403/502 等，静默失败难定位）
        if resp.status_code != 200:
            preview = resp.text[:200] if resp.text else "(empty body)"
            logger.warning(f"_api_post {resp.status_code} {url}: {preview}")
        return resp

    def submit_order_request(self, secret_str: str, train_date: str,
                             from_station: str, to_station: str) -> Dict[str, Any]:
        try:
            data = {
                "secretStr": urllib.parse.unquote(secret_str),
                "train_date": train_date, "back_train_date": train_date,
                "tour_flag": "dc", "purpose_codes": "ADULT",
                "query_from_station_name": from_station,
                "query_to_station_name": to_station,
            }
            headers = {
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Referer": TICKET_INIT_URL, "Origin": BASE_URL,
                "X-Requested-With": "XMLHttpRequest",
            }
            body = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in data.items())
            resp = self.session.post(SUBMIT_ORDER_URL, data=body, headers=headers, timeout=15)
            # 12306 在会话失效 / secretStr 过期 / 反爬时，可能返回空体或 HTML 登录跳转页，
            # resp.json() 会抛 "Expecting value: line 1 column 1 (char 0)"。
            # 这里先看响应再解析，给出可定位的错误信息，不再吞成一句无意义的报错。
            status = resp.status_code
            body_text = resp.text or ""
            ct = resp.headers.get("Content-Type", "")
            if status != 200 or not body_text or "json" not in ct.lower():
                preview = body_text[:300] if body_text else "(empty body)"
                logger.warning(f"submitOrderRequest 非 JSON: HTTP {status} CT={ct} body={preview}")
                # 空响应 / 登录跳转页 → 会话实际已失效，提示重登（上层可走 RAIL_EXPIRY 续期）
                if not body_text or "login" in body_text.lower() or "userLogin" in body_text:
                    return {"success": False,
                            "message": "12306 会话已失效（提交订票返回空/登录页），请重新登录12306"}
                return {"success": False,
                        "message": f"提交订票请求失败 (HTTP {status}): {preview}"}
            try:
                result = resp.json()
            except Exception as e:
                logger.warning(f"submitOrderRequest JSON 解析失败: HTTP {status} body={body_text[:300]}")
                return {"success": False, "message": f"提交订票响应解析失败: {e}"}
            logger.info(f"submitOrderRequest: {json.dumps(result, ensure_ascii=False)[:300]}")
            # py12306 成功判据：data == '0'；status=true 作为兜底
            data_val = result.get("data")
            if str(data_val) == "0" or result.get("status"):
                return {"success": True, "data": data_val}
            messages = result.get("messages") or result.get("validateMessages") or {}
            msg_str = messages if isinstance(messages, str) else (str(messages) if messages else "")
            # 识别“未处理订单”卡单（py12306 特判）：提示用户去 12306 取消未完成订单
            if msg_str and "未处理" in msg_str:
                return {"success": False, "message": "存在未处理订单，请到12306取消未完成订单后重试"}
            return {"success": False, "message": msg_str or "提交订票请求失败"}
        except Exception as e:
            logger.error(f"submit_order_request 异常: {e}")
            return {"success": False, "message": str(e)}

    def request_init_dc_page(self) -> Dict[str, Any]:
        try:
            data = {"_json_att": ""}
            resp = self._api_post(INIT_DC_URL, data, referer=TICKET_INIT_URL)
            html = resp.text
            if "系统忙，请稍后重试" in html:
                return {"success": False, "message": "12306系统繁忙，请稍后重试"}

            token_match = re.search(r"var\s+globalRepeatSubmitToken\s*=\s*'(.+?)'", html)
            if token_match:
                self._repeat_submit_token = token_match.group(1)
                logger.info(f"提取到token: {self._repeat_submit_token[:20]}...")
            else:
                return {"success": False, "message": "未能提取到 REPEAT_SUBMIT_TOKEN"}

            # 提取 ticketInfoForPassengerForm 字段。
            # 旧做法把 JS 对象 .replace("'",'"') 后 json.loads，遇值里含反斜杠会报
            # "Invalid \escape"（实测 char 1347），整个 initDc 失败导致下单中断。
            # 改为直接正则提取需要的标量字段，彻底避开 JS对象→JSON 的脆弱转换。
            fields = self._extract_form_fields(html, self._NEED_FORM_KEYS)
            if not fields.get("leftTicketStr") or not fields.get("key_check_isChange"):
                if "ticketInfoForPassengerForm" not in html:
                    return {"success": False, "message": "未能提取到 ticketInfoForPassengerForm"}
                logger.warning(f"initDc 表单部分字段缺失，已提取: {list(fields.keys())}")
            self._ticket_info_for_passenger_form = fields
            logger.info(f"initDc 提取字段: {list(fields.keys())}")
            return {"success": True, "need_slide": False}
        except Exception as e:
            logger.error(f"request_init_dc_page异常: {e}")
            return {"success": False, "message": str(e)}

    def check_order_info(self, passenger_ticket_str: str, old_passenger_str: str,
                         slide_info: Dict = None) -> Dict[str, Any]:
        try:
            data = {
                "cancel_flag": "2",
                "bed_level_order_num": "000000000000000000000000000000",
                "passengerTicketStr": passenger_ticket_str,
                "oldPassengerStr": old_passenger_str,
                "tour_flag": "dc", "whatsSelect": "1",
                "sessionId": "", "sig": "", "scene": "nc_login",
                "_json_att": "", "REPEAT_SUBMIT_TOKEN": self._repeat_submit_token,
            }
            if slide_info:
                if slide_info.get("session_id"):
                    data["sessionId"] = slide_info["session_id"]
                if slide_info.get("sig"):
                    data["sig"] = slide_info["sig"]
            resp = self._api_post(CHECK_ORDER_URL, data, referer=INIT_DC_URL)
            result = resp.json()
            logger.info(f"checkOrderInfo: {json.dumps(result, ensure_ascii=False)[:300]}")
            if isinstance(result.get("data"), dict):
                if result["data"].get("submitStatus"):
                    return {"success": True}
                err = result["data"].get("errMsg", "")
                if err:
                    return {"success": False, "message": err}
            if result.get("status"):
                return {"success": True}
            return {"success": False, "message": str(result.get("messages", result.get("data", "校验失败")))}
        except Exception as e:
            return {"success": False, "message": str(e)}

    # initDc 表单里实际用到的标量字段（top-level + queryLeftTicketRequestDTO 内同名）
    _NEED_FORM_KEYS = (
        "leftTicketStr", "key_check_isChange", "train_location", "purpose_codes",
        "train_no", "station_train_code", "from_station", "to_station",
    )

    @staticmethod
    def _extract_form_fields(html: str, keys) -> Dict[str, str]:
        """从 initDc 页面正则提取表单标量字段，避免 JS对象→JSON 转换的脆弱性
        （值含反斜杠时 json.loads 报 "Invalid \escape"）。
        匹配 'key': 'value' / key: 'value' / key: bareword，返回首个命中。"""
        out = {}
        for key in keys:
            # 优先匹配单引号字符串值
            m = re.search(r"['\"]?" + re.escape(key) + r"['\"]?\s*:\s*'([^']*)'", html)
            if m:
                out[key] = m.group(1)
                continue
            # 再匹配不带引号的值（数字/标识符，如 train_location 的数字）
            m = re.search(r"['\"]?" + re.escape(key) + r"['\"]?\s*:\s*([A-Za-z0-9_]+)", html)
            if m:
                out[key] = m.group(1)
        return out

    def _get_init_dc_data(self, key: str, default: Any = "") -> Any:
        # _extract_form_fields 产出的是扁平 dict（top-level + DTO 内同名键已合并），
        # 直接按 key 取即可；保留嵌套 DTO 回退以防将来改回 JSON 解析。
        if not self._ticket_info_for_passenger_form:
            return default
        if key in self._ticket_info_for_passenger_form:
            return self._ticket_info_for_passenger_form[key]
        dto = self._ticket_info_for_passenger_form.get("queryLeftTicketRequestDTO", {})
        return dto.get(key, default)

    def get_queue_count(self, train_date: str, seat_type: str) -> Dict[str, Any]:
        try:
            seat_code = SEAT_TYPE_CODES.get(seat_type, seat_type)
            _WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            _MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                       "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
            try:
                dt = _dt.strptime(train_date, "%Y-%m-%d")
                wd = _WEEKDAYS[dt.weekday()]
                mo = _MONTHS[dt.month - 1]
                train_date_formatted = f"{wd} {mo} {dt.day:02d} {dt.year} 00:00:00 GMT+0800 (China Standard Time)"
            except ValueError:
                train_date_formatted = train_date
            data = {
                "train_date": train_date_formatted,
                "train_no": self._get_init_dc_data("train_no"),
                "stationTrainCode": self._get_init_dc_data("station_train_code"),
                "seatType": seat_code,
                "fromStationTelecode": self._get_init_dc_data("from_station"),
                "toStationTelecode": self._get_init_dc_data("to_station"),
                "leftTicket": self._get_init_dc_data("leftTicketStr"),
                # py12306：getQueueCount 用 initDc 表单里的 purpose_codes（通常 "00"），非 ADULT
                "purpose_codes": self._get_init_dc_data("purpose_codes", "00"),
                "train_location": self._get_init_dc_data("train_location"),
                "_json_att": "", "REPEAT_SUBMIT_TOKEN": self._repeat_submit_token,
            }
            resp = self._api_post(QUEUE_COUNT_URL, data, referer=INIT_DC_URL)
            result = resp.json()
            logger.info(f"getQueueCount: {json.dumps(result, ensure_ascii=False)[:300]}")
            if result.get("status"):
                qdata = result.get("data", {})
                return {"success": True, "queue_count": qdata.get("count", 0)}
            return {"success": False, "message": str(result.get("messages", "排队查询失败"))}
        except Exception as e:
            logger.error(f"getQueueCount exception: {e}")
            return {"success": False, "message": str(e)}

    def confirm_single_for_queue(self, passenger_ticket_str: str,
                                 old_passenger_str: str,
                                 choose_seats: str = "") -> Dict[str, Any]:
        try:
            data = {
                "passengerTicketStr": passenger_ticket_str,
                "oldPassengerStr": old_passenger_str,
                # py12306：confirm 用 initDc 表单里的 purpose_codes（通常 "00"），非 ADULT
                "purpose_codes": self._get_init_dc_data("purpose_codes", "00"),
                "key_check_isChange": self._get_init_dc_data("key_check_isChange"),
                "leftTicketStr": self._get_init_dc_data("leftTicketStr"),
                "train_location": self._get_init_dc_data("train_location"),
                "choose_seats": choose_seats, "seatDetailType": "000", "whatsSelect": "1",
                "roomType": "00", "dwAll": "N", "_json_att": "",
                "REPEAT_SUBMIT_TOKEN": self._repeat_submit_token,
            }
            resp = self._api_post(CONFIRM_QUEUE_URL, data, referer=INIT_DC_URL)
            result = resp.json()
            logger.info(f"confirmSingleForQueue: {json.dumps(result, ensure_ascii=False)[:300]}")
            is_async = ""
            if isinstance(result.get("data"), dict):
                is_async = str(result["data"].get("isAsync", ""))
                if result["data"].get("submitStatus"):
                    # isAsync=1 表示异步出票，需后续轮询 queryOrderWaitTime 才能拿到订单号并最终出票
                    return {"success": True, "message": "提交成功，等待出票", "is_async": is_async}
                err = result["data"].get("errMsg", "下单失败")
                return {"success": False, "message": err}
            if result.get("status"):
                return {"success": True, "message": "提交成功，等待出票", "is_async": is_async}
            return {"success": False, "message": str(result.get("messages", "下单失败"))}
        except Exception as e:
            return {"success": False, "message": str(e)}

    # 12306 queryOrderWaitTime data.msg 常见失败码 → 中文（便于用户理解）
    _ORDER_FAIL_MSGS = {
        "prompt.displaytext.userNumTooMany": "用户数过多（选座席位数与乘客数不匹配，或账号存在未完成订单）",
        "prompt.displaytext.userNotEnough": "用户数不足",
        "prompt.displaytext.noResult": "无可用余票",
    }

    @classmethod
    def _explain_order_fail(cls, raw: str) -> str:
        """把 12306 的 data.msg 失败码翻译成中文，未知码原样返回。"""
        if not raw:
            return "未知原因"
        return cls._ORDER_FAIL_MSGS.get(raw, raw)

    def wait_order_result(self, max_wait: int = 60) -> Dict[str, Any]:
        """Step 6+7：异步出票轮询。confirmSingleForQueue 返 isAsync=1 后必调。

        链路：轮询 queryOrderWaitTime 取 orderId → 调 resultOrderForDcQueue 取最终结果。
        不做这步，提交虽被接受但订单不会最终生成，12306 显示“订单未生成/出票失败”。
        """
        import time
        deadline = time.time() + max_wait
        order_id = ""
        last_raw = ""
        while time.time() < deadline:
            try:
                params = {
                    "random": str(int(time.time() * 1000)),
                    "tourFlag": "dc",
                    "_json_att": "",
                    "REPEAT_SUBMIT_TOKEN": self._repeat_submit_token,
                }
                r = self.session.get(ORDER_WAIT_URL, params=params, timeout=15, headers={
                    "Referer": INIT_DC_URL, "Origin": BASE_URL,
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                })
                last_raw = (r.text or "")[:500]
                data = r.json()
                d = data.get("data") or {}
                order_id = d.get("orderId") or ""
                wait_time = d.get("waitTime")
                wait_count = d.get("waitCount", "")
                wait_status = d.get("queryOrderWaitTimeStatus", "")
                # messages/validateMessages：失败时 12306 会这里给原因
                msgs = data.get("messages") or data.get("validateMessages") or ""
                if isinstance(msgs, list):
                    msgs = "; ".join(str(m) for m in msgs) if msgs else ""
                # 12306 异步出票失败原因常在 data.msg + data.errorcode（非顶层 messages，
                # 顶层 messages 常为空）。例如选座不匹配会返 data.msg=userNumTooMany。
                data_msg = d.get("msg") or ""
                data_err = str(d.get("errorcode") or "")
                logger.info(f"queryOrderWaitTime: status={wait_status} waitTime={wait_time} "
                            f"waitCount={wait_count} orderId={order_id} msg={data_msg} "
                            f"err={data_err} messages={msgs}")
                # 1) 拿到 orderId → 出票成功，去取最终结果
                if order_id:
                    break
                # 2) 失败判据：顶层 messages 有值，或 data.msg 有值，或 errorcode 为负
                if msgs or data_msg or (data_err and data_err not in ("0", "")):
                    reason = self._explain_order_fail(msgs or data_msg or f"errorcode={data_err}")
                    return {"success": False, "message": f"出票失败：{reason}", "order_id": ""}
                # 3) orderId 空且无错误 → 还在排队，继续轮询
                #    （不要因为 waitTime<=0 就 break：成功响应 waitTime 也是负的，
                #     判据是 orderId 是否出现，不是 waitTime 正负）
            except Exception as e:
                logger.warning(f"queryOrderWaitTime 异常: {e}")
            time.sleep(3)

        if not order_id:
            # 轮询超时仍未拿到 orderId：记录最后响应，便于定位是静默失败还是排队未结束
            return {"success": False,
                    "message": f"轮询超时未拿到订单号。最后响应: {last_raw or '(空)'}。请到12306查看未完成订单",
                    "order_id": ""}

        # Step 7：取最终出票结果
        try:
            r = self.session.get(RESULT_ORDER_URL, params={"orderSequenceNo": order_id},
                                 timeout=15, headers={
                "Referer": INIT_DC_URL, "Origin": BASE_URL,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            })
            result = r.json()
            logger.info(f"resultOrderForDcQueue: {json.dumps(result, ensure_ascii=False)[:300]}")
            d = result.get("data")
            submit = False
            if isinstance(d, dict):
                submit = bool(d.get("submitStatus"))
                err = d.get("errMsg") or d.get("error") or ""
            else:
                err = str(result.get("messages", ""))
            if submit or result.get("status"):
                return {"success": True, "message": "订票成功！请尽快前往12306支付",
                        "order_id": order_id}
            return {"success": False, "message": f"出票失败：{err or '请到12306查看'}",
                    "order_id": order_id}
        except Exception as e:
            logger.error(f"resultOrderForDcQueue 异常: {e}")
            return {"success": False, "message": f"取订单结果失败: {e}", "order_id": order_id}

    _SEAT_FIELD_INDEX = {
        "优选一等座": 20, "软卧/动卧一等卧": 23, "无座": 26,
        "二等座": 30, "一等座": 31, "商务座": 32,
        "硬卧": 28, "硬座": 29, "软座": 27, "动卧": 23,
    }

    def _check_local_availability(self, left_ticket: str, seat_type: str) -> Tuple[bool, str]:
        if not left_ticket:
            return True, ""
        idx = self._SEAT_FIELD_INDEX.get(seat_type)
        if idx is None:
            return True, ""
        parts = left_ticket.split('|')
        if len(parts) <= idx:
            return True, ""
        seat_info = parts[idx]
        if not seat_info or seat_info in ("--", "无", "无票", "0", "*"):
            return False, f"该车次 {seat_type} 已售罄，请返回重新查询选择其他车次"
        if seat_info in ("有", "有票"):
            return True, ""
        if seat_info.isdigit() and int(seat_info) > 0:
            return True, ""
        return True, ""

    def book_ticket(self, secret_str: str, train_date: str, train_no: str,
                    station_train_code: str, from_station: str, to_station: str,
                    from_station_code: str, to_station_code: str,
                    seat_type: str, passengers: List[Dict[str, str]],
                    left_ticket: str = "", train_location: str = "",
                    choose_seats: str = "") -> Dict[str, Any]:
        """完整订票流程。

        choose_seats: 选座偏好，仅对动车组（C/D/G 字头）的二等座/一等座/商务座
        生效。格式为逗号分隔的座位字母（每位乘客一个）：A/F 靠窗、C/D 靠过道、
        B 中间。如单乘客靠窗传 "A"。无效或不支持时 12306 会静默忽略并自动分配，
        不影响下单成功。
        """
        if not passengers:
            return {"success": False, "message": "请提供至少一位乘客"}
        if not self.cookies_ok:
            return {"success": False, "message": "请先设置12306 Cookie"}

        # Step 0: 本地预检
        available, pre_check_msg = self._check_local_availability(left_ticket, seat_type)
        if not available:
            return {"success": False, "message": pre_check_msg, "step": 0}

        # Step 0.5: 预热余票页，刷新 JSESSIONID/BIGipServerotn 等“页面访问 cookie”。
        # 会话从 DB restore 后可能缺这些（或服务端已过期），直接 POST submitOrderRequest
        # 会被 12306 判为非法请求而返回空体/HTML → 前端看到“提交失败: Expecting value...”。
        try:
            self.session.get(TICKET_INIT_URL, timeout=15, headers={
                "Referer": f"{BASE_URL}/",
                "User-Agent": HEADERS["User-Agent"],
            })
        except Exception as e:
            logger.warning(f"预热余票页失败（忽略，继续提交）: {e}")

        # Step 1
        logger.info("Step 1/5: 提交订票请求")
        r = self.submit_order_request(secret_str, train_date, from_station, to_station)
        if not r["success"]:
            return {"success": False, "message": f"提交失败: {r['message']}", "step": 1}
        time.sleep(0.5)

        # Step 2
        logger.info("Step 2/5: 初始化确认页面")
        r = self.request_init_dc_page()
        if not r["success"]:
            return {"success": False, "message": f"初始化失败: {r['message']}", "step": 2}
        time.sleep(0.3)

        # 构建乘客字符串
        seat_code = SEAT_TYPE_CODES.get(seat_type, seat_type)
        pt_parts, op_parts = [], []
        for p in passengers:
            all_enc = p.get('allEncStr', '')
            pt_parts.append(
                f"{seat_code},0,1,{p['name']},{p.get('id_type_code','1')},"
                f"{p['id_number']},{p.get('phone','')},N"
                + (f",{all_enc}" if all_enc else "")
            )
            op_parts.append(
                f"{p['name']},{p.get('id_type_code','1')},"
                f"{p['id_number']},{p.get('passenger_type','1')}"
            )
        passenger_ticket_str = "_".join(pt_parts)
        old_passenger_str = "_".join(op_parts) + "_"

        # Step 3
        logger.info("Step 3/5: 校验订单")
        r = self.check_order_info(passenger_ticket_str, old_passenger_str, {})
        if not r["success"]:
            return {"success": False, "message": f"校验失败: {r['message']}", "step": 3}
        time.sleep(0.5)

        # Step 4
        logger.info("Step 4/5: 排队查询")
        r = self.get_queue_count(train_date, seat_type)
        if not r["success"]:
            time.sleep(1)
            r = self.get_queue_count(train_date, seat_type)
        if not r["success"]:
            return {"success": False, "message": f"排队失败: {r['message']}", "step": 4}
        time.sleep(0.5)

        # Step 5
        logger.info("Step 5/6: 确认下单")
        r = self.confirm_single_for_queue(passenger_ticket_str, old_passenger_str, choose_seats)
        if not r["success"]:
            return {"success": False, "message": f"下单失败: {r['message']}", "step": 5}

        # Step 6: 异步出票轮询。confirmSingleForQueue 返 isAsync=1 时必做，
        # 否则提交虽被接受但订单不会最终生成，12306 会显示“订单未生成/出票失败”。
        if str(r.get("is_async") or "") == "1":
            logger.info("Step 6/6: 异步出票，轮询 queryOrderWaitTime 取订单结果...")
            w = self.wait_order_result(max_wait=60)
            if w["success"]:
                return {"success": True,
                        "message": f"订票成功！请尽快前往12306支付（订单号: {w.get('order_id', '')}）",
                        "step": 6, "order_id": w.get("order_id", "")}
            # 提交已成功但出票未完成：给明确提示，避免误以为成功
            return {"success": False,
                    "message": f"提交成功但出票未完成: {w['message']}",
                    "step": 6, "order_id": w.get("order_id", "")}

        # 非异步（isAsync!=1）：提交成功即出票
        return {"success": True, "message": "订票成功！请尽快前往12306支付", "step": 5}


# ── 全局会话管理（每个用户一个session） ──────────

_sessions: Dict[str, BookingSession] = {}


def get_session(user_id: str) -> BookingSession:
    key = str(user_id)
    if key not in _sessions:
        sess = BookingSession(user_id=key)
        sess.restore()  # 从 DB 恢复 cookie
        _sessions[key] = sess
    return _sessions[key]
