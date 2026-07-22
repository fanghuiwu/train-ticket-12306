"""单个自动抢票任务的循环逻辑"""
import asyncio
from datetime import datetime, timedelta
from typing import Optional
from app.utils import get_logger
from app.crawler import get_crawler
from app.crawler.booking_12306 import get_session
from app.schemas import PassengerInfo, OrderInfo, OrderStatus
from app.api.orders import create_order_db
from app.db import SessionLocal
from .schemas import GrabTaskConfig, GrabTaskStatus
from app.crawler.candidate_12306 import (
    submit_candidate, get_existing_candidate_reserve_no,
    query_candidate_status, cancel_candidate, CANDIDATE_SEAT_CODES,
)

logger = get_logger(__name__)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# 开售规则：发车日期往前推 14 天，当日 10:00 开售（所有车次固定早上 10:00 开售）
# 与前端 utils/format.js 的 computeSaleTime 对齐
SALE_LEAD_DAYS = 14
SALE_HOUR = 10


def compute_sale_time(date_str: str) -> Optional[datetime]:
    """开售时刻 = 发车日期 - 14 天 的 10:00。返回本地时间 datetime 或 None（日期非法/为空）。"""
    if not date_str:
        return None
    try:
        dep = datetime.strptime(date_str, "%Y-%m-%d")
    except (ValueError, TypeError):
        return None
    sale = dep - timedelta(days=SALE_LEAD_DAYS)
    return sale.replace(hour=SALE_HOUR, minute=0, second=0, microsecond=0)


class GrabTask:
    """一个抢票任务：反复查询余票，有票就下单"""

    def __init__(self, task_id: str, user_id: int, config: GrabTaskConfig):
        self.task_id = task_id
        self.user_id = user_id
        self.config = config
        self.status = "pending"
        self.attempts = 0
        self.last_query_time: Optional[str] = None
        self.last_result: Optional[str] = None
        self.matched_train: Optional[str] = None
        self.order_id: Optional[int] = None
        self.hb_reserve_no: Optional[str] = None
        self.created_at = _now_iso()
        self.started_at: Optional[str] = None
        self.ended_at: Optional[str] = None
        self.logs: list[dict] = []
        self._cancel = False
        self._asyncio_task: Optional[asyncio.Task] = None
        # 退避：被风控时拉长间隔
        self._current_interval = config.interval
        # 候补已提交但待支付（12306 报"已有待支付候补订单"）：不轮询，待用户付款。
        # 运行期标志，不持久化——重启后 hb_waiting 任务被标 failed，不会带此态复活。
        self._hb_pending_pay: bool = False

    def log(self, msg: str):
        entry = {"time": _now_iso(), "msg": msg}
        self.logs.append(entry)
        # 只保留最近 100 条
        if len(self.logs) > 100:
            self.logs = self.logs[-100:]
        logger.info(f"[grab {self.task_id}] {msg}")
        self.persist_to_db()

    def to_status(self) -> GrabTaskStatus:
        return GrabTaskStatus(
            task_id=self.task_id, user_id=self.user_id, status=self.status,
            config=self.config, attempts=self.attempts,
            last_query_time=self.last_query_time, last_result=self.last_result,
            matched_train=self.matched_train, order_id=self.order_id,
            hb_reserve_no=self.hb_reserve_no,
            created_at=self.created_at, started_at=self.started_at,
            ended_at=self.ended_at, logs=self.logs,
        )

    def persist_to_db(self):
        """把当前状态写库（协程内用独立 session）"""
        try:
            import json
            from app.db import SessionLocal, GrabTaskRow
            db = SessionLocal()
            try:
                row = db.query(GrabTaskRow).filter(GrabTaskRow.task_id == self.task_id).first()
                if not row:
                    row = GrabTaskRow(task_id=self.task_id, user_id=self.user_id)
                    db.add(row)
                row.status = self.status
                row.config_json = self.config.model_dump_json()
                row.attempts = self.attempts
                row.last_query_time = self.last_query_time
                row.last_result = self.last_result
                row.matched_train = self.matched_train
                row.order_id = self.order_id
                row.hb_reserve_no = self.hb_reserve_no
                row.created_at = self.created_at
                row.started_at = self.started_at
                row.ended_at = self.ended_at
                row.logs_json = json.dumps(self.logs, ensure_ascii=False)
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"[grab {self.task_id}] persist failed: {e}")

    def cancel(self):
        self._cancel = True
        # 立即更新状态，不等协程清理完成（用户体验：取消立刻生效）
        if self.status in ("running", "waiting", "hb_waiting"):
            self.status = "cancelled"
            self.last_result = "已取消"
        # 立即中断协程里的 asyncio.sleep()，不等自然醒
        if self._asyncio_task and not self._asyncio_task.done():
            self._asyncio_task.cancel()
        # 若在候补排队中，撤销 12306 候补单。该调用是阻塞 HTTP，丢进线程池
        # 异步执行（best-effort），避免取消请求卡住事件循环。
        if self.hb_reserve_no:
            try:
                loop = asyncio.get_running_loop()
                loop.run_in_executor(None, self._cancel_candidate_in_bg)
            except RuntimeError:
                # 无事件循环时降级同步执行
                self._cancel_candidate_in_bg()
        self.log("收到取消请求")

    def _cancel_candidate_in_bg(self):
        """后台撤销候补单（在线程池中执行，勿阻塞事件循环）。"""
        try:
            session = get_session(str(self.user_id))
            r = cancel_candidate(session, self.hb_reserve_no)
            self.log(f"撤销候补单 {self.hb_reserve_no}：{r.get('message')}")
        except Exception as e:
            self.log(f"撤销候补单失败：{e}（请到12306手动取消）")

    def _deadline_passed(self) -> bool:
        if not self.config.deadline:
            return False
        try:
            return datetime.now() > datetime.fromisoformat(self.config.deadline)
        except Exception:
            return False

    async def _wait_until(self, target_dt: datetime) -> bool:
        """等待到 target_dt。返回 True=到点；False=被取消或异常中断。
        分段 60s sleep 循环检查取消标志，避免超长 sleep 无法响应取消。"""
        seg = 0
        while not self._cancel:
            remaining = (target_dt - datetime.now()).total_seconds()
            if remaining <= 0:
                return True
            # 最后阶段（<60s）睡剩余时间精确到点；否则睡 60s 再循环检查取消
            chunk = min(remaining, 60)
            try:
                await asyncio.sleep(chunk)
            except asyncio.CancelledError:
                return False
            seg += 1
            if seg % 5 == 0:  # 约 5 分钟心跳，让前端看到仍在等待
                self.last_result = f"等待开售，剩余约 {int(remaining // 60)} 分钟"
                self.persist_to_db()
        return False

    def _find_available(self, tickets):
        """在查询结果里找配置监控的车次+席别，返回 (ticket, seat_type) 或 None"""
        wanted_trains = set(self.config.trains)
        wanted_seats = self.config.seats  # 按优先级
        for t in tickets:
            tr = t.train
            if tr.train_code not in wanted_trains:
                continue
            for seat_type in wanted_seats:
                for s in t.seats:
                    if s.seat_type != seat_type:
                        continue
                    # 判断有余票：数字>0 或 "有"/"有票"
                    cnt = s.available_count
                    if isinstance(cnt, str):
                        if cnt in ("有", "有票"):
                            return t, seat_type
                        if cnt.isdigit() and int(cnt) > 0:
                            return t, seat_type
                    elif isinstance(cnt, (int, float)) and cnt > 0:
                        return t, seat_type
        return None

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

    async def _run(self):
        self.status = "running"
        self.started_at = _now_iso()
        self.log(f"任务启动：{self.config.from_station}→{self.config.to_station} "
                 f"{self.config.date}，监控 {len(self.config.trains)} 车次 "
                 f"{len(self.config.seats)} 席别，间隔 {self.config.interval}s")

        # 前置：必须已登录12306
        session = get_session(str(self.user_id))
        if not session.cookies_ok:
            self.status = "failed"
            self.last_result = "未登录12306，请先在12306账号页登录"
            self.log(self.last_result)
            self.ended_at = _now_iso()
            return

        crawler = get_crawler()

        # === 开售等待：预售期外车次，到开售时刻才开始抢，期间不查询、不计 attempts ===
        sale_time = compute_sale_time(self.config.date)
        if sale_time and sale_time > datetime.now():
            # deadline 早于开售 -> 等不到开售就该终止
            deadline_dt = None
            if self.config.deadline:
                try:
                    deadline_dt = datetime.fromisoformat(self.config.deadline)
                except Exception:
                    deadline_dt = None
            if deadline_dt is not None and deadline_dt < sale_time:
                self.status = "failed"
                self.last_result = "截止时间早于开售时刻，无法等到开售"
                self.log(self.last_result)
                self.ended_at = _now_iso()
                return

            self.status = "waiting"
            self.last_result = f"等待开售：{sale_time.strftime('%m-%d %H:%M')}，到点自动开始抢票"
            self.log(self.last_result)

            ok = await self._wait_until(sale_time)
            if not ok or self._cancel:
                if self.status == "waiting":
                    self.status = "cancelled"
                    self.last_result = "等待开售期间已取消"
                    self.log(self.last_result)
                self.ended_at = _now_iso()
                self.log(f"任务结束：{self.status}")
                return

            self.status = "running"
            self.log("开售时刻到，开始抢票")
        # sale_time 为 None（日期非法）或已过去 -> 不等待，直接进 while

        while not self._cancel:
            if self._deadline_passed():
                self.status = "failed"
                self.last_result = "已达截止时间"
                self.log(self.last_result)
                break

            self.attempts += 1
            self.last_query_time = _now_iso()
            self._current_interval = self.config.interval  # 重置退避

            try:
                tickets = await crawler.query_tickets(
                    self.config.from_station, self.config.to_station, self.config.date
                )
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
                        result = await asyncio.to_thread(submit_candidate, session, ticket.secret_str, seat_type, passengers_dicts)
                        if result.get("success"):
                            self.hb_reserve_no = result.get("reserve_no")  # 待付款时可能为 None
                            if result.get("pending_pay"):
                                # submit 返非 JSON 但队列确认已入队 → 待付款，不轮询
                                self._hb_pending_pay = True
                                self.last_result = "候补已提交待支付，请到12306付款"
                            else:
                                self.last_result = f"已提交候补：{ticket.train.train_code} {seat_type}，排队中"
                            self.status = "hb_waiting"
                            self.log(self.last_result)
                            break  # 退出查询循环，转候补轮询
                        elif result.get("need_human"):
                            self.status = "failed"
                            self.last_result = "候补需人工验证（滑块/人脸），请在12306手动候补"
                            self.log(self.last_result)
                            break
                        else:
                            err_msg = result.get("message", "")
                            # 12306 报"已有待支付候补订单" → 候补实际已成功，只是待付款。
                            # 待支付态不在 queryUnHonourHOrder（未兑现）列表，单号可能取不到，
                            # 但取不到不影响"待付款"提示的正确性（实测该接口对待支付单返回空）。
                            if any(kw in err_msg for kw in ("已有", "待支付", "无法再次下单")):
                                existing = await asyncio.to_thread(get_existing_candidate_reserve_no, session)
                                if existing:
                                    self.hb_reserve_no = existing
                                    self.last_result = f"候补已提交待支付（单号 {existing}），请到12306付款"
                                else:
                                    self.hb_reserve_no = None
                                    self.last_result = "候补已提交待支付（12306已有待支付候补订单），请到12306付款"
                                self.status = "hb_waiting"
                                self._hb_pending_pay = True  # 待付款，不轮询
                                self.log(self.last_result)
                                break
                            else:
                                self.last_result = f"候补提交失败：{err_msg}，继续重试"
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
            except Exception as e:
                self.last_result = f"查询异常: {e}"
                self.log(self.last_result)
                # 异常时退避
                self._current_interval = min(self.config.interval * 3, 30)

            try:
                await asyncio.sleep(self._current_interval)
            except asyncio.CancelledError:
                break

        if self._cancel and self.status in ("running", "waiting"):
            self.status = "cancelled"
            self.last_result = "已取消"

        # 候补轮询（若进入 hb_waiting 且非待付款态）
        if (self.status == "hb_waiting" and self.hb_reserve_no
                and not self._hb_pending_pay and not self._cancel):
            await self._poll_candidate(session)

        self.ended_at = _now_iso()
        self.log(f"任务结束：{self.status}")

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
                st = await asyncio.to_thread(query_candidate_status, session, self.hb_reserve_no)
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

    async def _do_book(self, ticket, seat_type: str) -> bool:
        """执行下单，成功则写订单库。返回是否成功"""
        session = get_session(str(self.user_id))
        tr = ticket.train
        passengers_dicts = [p.model_dump() for p in self.config.passengers]
        try:
            result = await asyncio.to_thread(
                session.book_ticket,
                secret_str=ticket.secret_str, train_date=self.config.date,
                train_no=tr.train_no, station_train_code=tr.train_code,
                from_station=tr.from_station, to_station=tr.to_station,
                from_station_code=ticket.from_station_code,
                to_station_code=ticket.to_station_code,
                seat_type=seat_type, passengers=passengers_dicts,
                left_ticket=ticket.left_ticket, train_location=ticket.train_location,
            )
        except Exception as e:
            self.log(f"下单异常: {e}")
            return False

        if not result.get("success"):
            self.log(f"下单失败: {result.get('message')} (step {result.get('step')})")
            return False

        # 写订单库（独立 session，协程内不跨协程共享）
        p0 = self.config.passengers[0] if self.config.passengers else None
        passenger = PassengerInfo(
            name=p0.name if p0 else "",
            id_type=p0.id_type if p0 else "身份证",
            id_number=p0.id_number if p0 else "",
            phone=p0.phone if p0 else "",
        )
        db = SessionLocal()
        try:
            order_info = create_order_db(
                db, self.user_id, train_no=tr.train_code,
                from_station=tr.from_station, to_station=tr.to_station,
                departure_date=self.config.date, seat_type=seat_type,
                passenger=passenger, total_price=0, status=OrderStatus.BOOKED,
            )
            self.order_id = order_info.id
            self.log(f"订单已创建：{order_info.order_no}")
        finally:
            db.close()
        return True

    def start(self):
        """在当前事件循环里启动后台协程"""
        async def _runner():
            try:
                await self._run()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                # 未捕获异常：标记失败，避免任务永久卡在 running
                if self.status in ("running", "waiting", "hb_waiting", "pending"):
                    self.status = "failed"
                    self.last_result = f"任务异常终止: {e}"
                    self.ended_at = _now_iso()
                    self.log(self.last_result)
        self._asyncio_task = asyncio.create_task(_runner())
