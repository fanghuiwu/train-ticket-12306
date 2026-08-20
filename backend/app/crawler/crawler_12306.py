"""12306爬虫模块 - 查询余票与票价"""
import asyncio
import json
import re
import requests
from typing import List, Optional, Dict, Any
from datetime import datetime
from app.crawler.session_manager import SessionManager
from app.schemas import TicketResponse, TrainInfo, SeatInfo, TrainStationInfo
from app.utils import get_logger
from app.config import settings

logger = get_logger(__name__)

# 常用站点代码（启动时还会从12306下载完整列表）
STATION_CODES = {
    "北京": "BJP", "北京西": "BXP", "北京南": "BNP",
    "上海": "SHH", "上海虹桥": "AOH",
    "深圳": "SZQ", "深圳北": "SBQ",
    "广州": "GZQ", "广州南": "GGQ",
    "杭州": "HZH", "杭州东": "HEH",
    "南京": "NJH", "南京南": "NNH",
    "武汉": "WHH", "武汉站": "WZH",
    "成都": "CDW", "西安": "XAY", "天津": "TJP",
    "重庆": "CQW", "长沙": "CSQ", "昆明": "KMM",
    "郑州": "ZZF", "西安北": "XBY", "福州": "FZS", "厦门": "XMS",
}


class Crawler12306:
    """12306爬虫 - 查询车票信息"""

    BASE_URL = "https://kyfw.12306.cn"
    STATION_LIST_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"
    PRICE_URL = "https://kyfw.12306.cn/otn/leftTicket/queryTicketPrice"
    TRAIN_ROUTE_URL = "https://kyfw.12306.cn/otn/czxx/queryByTrainNo"

    SEAT_CODE_MAP = {
        'A9': '高级软卧', 'O': '二等座', 'M': '一等座', '9': '商务座',
        '1': '一等座', '2': '二等座', '3': '硬卧', '4': '软座',
        'WZ': '无座', 'OT': '特等座', 'SWZ': '商务座', 'P': '特等座',
        'F': '软卧/动卧一等卧', 'D': '优选一等座', 'C': '城际', 'I': '商务座',
    }

    def __init__(self):
        self.session_manager = SessionManager()
        self.cached_tickets = {}
        self.cached_prices = {}
        self.station_codes = dict(STATION_CODES)
        self._code_to_name = {v: k for k, v in self.station_codes.items()}  # code→name 反查索引
        self._stations_loaded = False
        self._stations_loading = False
        # 站点列表（station_name.js）在某些网络下下载极慢（可达 60s），
        # 改为后台加载，不阻塞爬虫初始化与首次查询。常用站用预置字典即可。
        self._load_station_codes_background()
        logger.info("Crawler12306 initialized (station list loading in background)")

    def get_station_code(self, station_name: str) -> str:
        return self.station_codes.get(station_name) or STATION_CODES.get(station_name, station_name.upper()[:3])

    def get_station_name(self, code: str) -> str:
        """站 code → 站名（反查）。用于把 12306 返回里的真实站点 code 还原成站名，
        例如查询"杭州"时区分车次实际到"杭州东"还是"杭州南"。查不到则回退 None。"""
        if not code:
            return None
        return self._code_to_name.get(code)

    def _rebuild_code_index(self) -> None:
        """由 name→code 字典构建 code→name 反查索引"""
        self._code_to_name = {v: k for k, v in self.station_codes.items()}

    def _load_station_codes_background(self) -> None:
        """后台线程加载站点列表，不阻塞主流程"""
        import threading
        if self._stations_loading or self._stations_loaded:
            return
        self._stations_loading = True

        def _worker():
            try:
                self._load_station_codes()
            except Exception as e:
                logger.warning(f"Background station load failed: {e}")
            finally:
                self._stations_loading = False

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def _load_station_codes(self) -> None:
        """从12306下载完整站点编码列表

        注意：必须用 HTTPS + Referer，否则 12306 CDN 会把该静态资源降速到分钟级。
        """
        try:
            # 用 HTTPS + Referer 直连，绕过 SessionManager 的限速与降速问题
            response = requests.get(
                self.STATION_LIST_URL,
                timeout=15,
                headers={
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                  'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                    'Referer': 'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc',
                },
            )
            if response.status_code == 200:
                match = re.search(r"var station_names\s*=\s*'(.+?)';", response.text)
                if match:
                    data = match.group(1)
                    for item in data.split('@'):
                        if not item:
                            continue
                        parts = item.split('|')
                        if len(parts) >= 3:
                            self.station_codes[parts[1]] = parts[2]
                    self._rebuild_code_index()  # 重建 code→name 反查索引
                    logger.info(f"Loaded {len(self.station_codes)} station codes from 12306")
                else:
                    logger.warning("Station list format unexpected, using fallback codes")
            else:
                logger.warning("Failed to download station list, using fallback codes")
        except Exception as exc:
            logger.warning(f"Failed to load station codes: {str(exc)}")
        finally:
            self._stations_loaded = True

    async def query_tickets(self, from_station: str, to_station: str,
                            date: str) -> List[TicketResponse]:
        return await asyncio.to_thread(self._query_tickets_sync, from_station, to_station, date)

    async def query_train_stations(self, train_no: str, from_telecode: str,
                                   to_telecode: str, date: str) -> List[TrainStationInfo]:
        """查询车次经停站（全部站点）"""
        return await asyncio.to_thread(
            self._query_train_stations_sync, train_no, from_telecode, to_telecode, date)

    def _query_train_stations_sync(self, train_no: str, from_telecode: str,
                                   to_telecode: str, date: str) -> List[TrainStationInfo]:
        try:
            logger.info(f"Querying train stations: {train_no} on {date}")
            params = {
                'train_no': train_no,
                'from_station_telecode': from_telecode,
                'to_station_telecode': to_telecode,
                'depart_date': date,
            }
            sess = self.session_manager.session

            for attempt in range(2):
                self._ensure_cookies()
                response = sess.get(
                    self.TRAIN_ROUTE_URL, params=params, timeout=15,
                    headers={
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                      'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                        'Referer': 'https://kyfw.12306.cn/otn/czxx/init',
                        'Accept': 'application/json, text/javascript, */*; q=0.01',
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                )
                if not response or response.status_code != 200:
                    logger.error(f"Route query failed (attempt {attempt+1}): "
                                 f"status {response.status_code if response else 'No response'}")
                    return []
                # 缺 cookie 时会返回非 JSON（HTML），清 cookie 重试一次
                ct = response.headers.get('Content-Type', '')
                if 'json' not in ct:
                    logger.warning(f"Non-JSON response (attempt {attempt+1}), refreshing cookies and retrying")
                    self.session_manager.session.cookies.clear()
                    continue
                break

            return self._parse_train_stations(response.json())
        except Exception as e:
            logger.error(f"Route query error: {str(e)}")
            return []

    def _parse_train_stations(self, response_data: dict) -> List[TrainStationInfo]:
        stations = []
        try:
            if (response_data.get('status') or response_data.get('success')) and response_data.get('data'):
                for item in response_data['data'].get('data', []):
                    try:
                        stations.append(TrainStationInfo(
                            station_no=int(item.get('station_no', '0')),
                            station_name=item.get('station_name', ''),
                            arrive_time=item.get('arrive_time', '----'),
                            start_time=item.get('start_time', '----'),
                            stopover_time=item.get('stopover_time', '----'),
                        ))
                    except (ValueError, TypeError) as e:
                        logger.warning(f"Failed to parse station: {str(e)}")
                        continue
        except Exception as e:
            logger.error(f"Error parsing train stations: {str(e)}")
        logger.info(f"Returning {len(stations)} stations")
        return stations

    def _ensure_cookies(self) -> bool:
        """确保 session 已持有 12306 cookie。

        首次访问 12306 域名会因 TLS/CDN 握手慢（实测约 60s），但拿到 cookie 后
        后续请求都是 0.1s 级。所以 cookie 只在为空时获取一次，永久复用。
        """
        sess = self.session_manager.session
        need = {'JSESSIONID', 'BIGipServerotn'}
        if need & {c.name for c in sess.cookies}:
            return True
        logger.info("Fetching 12306 cookies (first request, may take ~60s)...")
        resp = sess.get(
            f"{self.BASE_URL}/otn/leftTicket/init?linktypeid=dc",
            timeout=90,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Referer': 'https://kyfw.12306.cn/',
            },
        )
        ok = bool(need & {c.name for c in sess.cookies})
        logger.info(f"Cookies ready: {ok}, names={[c.name for c in sess.cookies]}")
        return ok

    def _query_tickets_sync(self, from_station: str, to_station: str, date: str) -> List[TicketResponse]:
        import time as _time
        t0 = _time.time()
        try:
            logger.info(f"Querying tickets: {from_station} -> {to_station} on {date}")
            from_code = self.get_station_code(from_station)
            to_code = self.get_station_code(to_station)

            params = {
                'leftTicketDTO.train_date': date,
                'leftTicketDTO.from_station': from_code,
                'leftTicketDTO.to_station': to_code,
                'purpose_codes': 'ADULT'
            }
            url = f"{self.BASE_URL}/otn/leftTicket/queryA"
            sess = self.session_manager.session

            for attempt in range(2):
                # cookie 为空时先获取一次（仅首次，约 60s）
                self._ensure_cookies()
                response = sess.get(
                    url, params=params, timeout=15,
                    headers={
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                      'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                        'Referer': 'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc',
                        'Accept': 'application/json, text/javascript, */*; q=0.01',
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                )
                if not response or response.status_code != 200:
                    logger.error(f"Query failed (attempt {attempt+1}): status {response.status_code if response else 'No response'}")
                    return []
                # queryA 缺 cookie 时会返回非 JSON（HTML），此时清 cookie 重试一次
                ct = response.headers.get('Content-Type', '')
                if 'json' not in ct:
                    logger.warning(f"Non-JSON response (attempt {attempt+1}), refreshing cookies and retrying")
                    self.session_manager.session.cookies.clear()
                    continue
                break

            try:
                data = response.json()
                tickets = self._parse_tickets(data, from_station, to_station, date)
                logger.info(f"Found {len(tickets)} tickets in {_time.time()-t0:.2f}s")
                return tickets
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse JSON response: {str(e)}")
                return []
        except Exception as e:
            logger.error(f"Query error: {str(e)}")
            return []

    def _extract_prices_from_field39(self, parts: List[str]) -> Dict[str, float]:
        """从12306 queryA响应的field[39]提取票价（每个座位类型固定10字符）"""
        prices = {}
        if len(parts) <= 39:
            return prices
        field39 = parts[39]
        if not field39 or len(field39) < 10:
            return prices

        for i in range(0, len(field39), 10):
            entry = field39[i:i + 10]
            if len(entry) < 10:
                continue
            seat_code = entry[0]
            price_str = entry[1:6]
            if not price_str.isdigit():
                continue
            price_yuan = int(price_str) / 10.0
            if price_yuan <= 0 or price_yuan > 99999:
                continue
            name = self.SEAT_CODE_MAP.get(seat_code)
            if not name:
                continue
            prices[name] = price_yuan

        if "无座" not in prices and "二等座" in prices:
            prices["无座"] = prices["二等座"]
        return prices

    def _parse_ticket_info(self, ticket_str: str, from_station: str,
                           to_station: str, date: str = None) -> Optional[TicketResponse]:
        try:
            parts = ticket_str.split('|')
            if len(parts) < 13:
                return None

            secret_str = parts[0] if len(parts) > 0 else ""
            train_no = parts[2]
            train_code = parts[3] if len(parts) > 3 else parts[2]
            departure_time = parts[8] if len(parts) > 8 else ""
            arrival_time = parts[9] if len(parts) > 9 else ""
            duration = parts[10] if len(parts) > 10 else ""
            from_station_code = parts[6] if len(parts) > 6 else ""
            to_station_code = parts[7] if len(parts) > 7 else ""
            train_location = parts[15] if len(parts) > 15 else ""

            # 用 12306 返回的真实站点 code 反查站名，替代用户传入的模糊站名
            # 例如查询"杭州"时，区分车次实际到"杭州东"(HGH) 还是"杭州南"(XHH)
            real_from = self.get_station_name(from_station_code) or from_station
            real_to = self.get_station_name(to_station_code) or to_station

            train = TrainInfo(
                train_no=train_no, train_code=train_code,
                departure_time=departure_time, arrival_time=arrival_time,
                duration=duration, from_station=real_from, to_station=real_to,
            )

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

            if not seats:
                seats = self._generate_default_seats(train_code, duration)

            # 填充票价
            price_map = self._extract_prices_from_field39(parts)
            for seat in seats:
                if seat.seat_type in price_map:
                    seat.price = price_map[seat.seat_type]

            return TicketResponse(
                train=train, seats=seats, last_update=datetime.now(),
                secret_str=secret_str, left_ticket=ticket_str,
                from_station_code=from_station_code, to_station_code=to_station_code,
                train_location=train_location,
            )
        except Exception as e:
            logger.warning(f"Parse error: {str(e)}")
            return None

    def _generate_default_seats(self, train_code: str, duration: str) -> List[SeatInfo]:
        prefix = train_code[:1].upper() if train_code else ''
        if prefix in {'G', 'D', 'C'}:
            seat_types = ["一等座", "二等座", "无座"]
        else:
            seat_types = ["硬座", "软座", "硬卧", "软卧"]
        return [
            SeatInfo(seat_type=st,
                     available_count=30 if st in {"一等座", "软卧", "硬座"} else 15,
                     price=0.0)
            for st in seat_types
        ]

    def _parse_tickets(self, response_data: dict, from_station: str,
                       to_station: str, date: str = None) -> List[TicketResponse]:
        tickets = []
        try:
            if (response_data.get('status') or response_data.get('success')) and response_data.get('data'):
                ticket_list = response_data['data'].get('result', [])
                logger.info(f"Found {len(ticket_list)} tickets in response")
                for ticket_str in ticket_list:
                    try:
                        info = self._parse_ticket_info(ticket_str, from_station, to_station, date)
                        if info:
                            tickets.append(info)
                    except Exception as e:
                        logger.warning(f"Failed to parse ticket: {str(e)}")
                        continue
        except Exception as e:
            logger.error(f"Error parsing tickets: {str(e)}")
        logger.info(f"Returning {len(tickets)} parsed tickets")
        return tickets

    def close(self):
        self.session_manager.close()


# 全局实例
_crawler_instance: Optional[Crawler12306] = None


def get_crawler() -> Crawler12306:
    global _crawler_instance
    if _crawler_instance is None:
        _crawler_instance = Crawler12306()
    return _crawler_instance


def close_crawler():
    global _crawler_instance
    if _crawler_instance:
        _crawler_instance.close()
        _crawler_instance = None
