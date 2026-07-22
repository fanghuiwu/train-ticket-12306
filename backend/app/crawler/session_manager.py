"""Session管理器 - 维护与12306的HTTP会话"""
import requests
from typing import Optional
import time
from app.utils import get_logger
from app.config import settings
import app.utils.net  # noqa: F401  启动时 patch urllib3 强制 IPv4，规避 IPv6 超时

logger = get_logger(__name__)


class SessionManager:
    def __init__(self):
        self.session = requests.Session()
        self.session.trust_env = False
        self.last_request_time = 0
        self._setup_headers()

    def _setup_headers(self):
        headers = {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
            'Accept': 'application/json, text/javascript, */*; q=0.01',
            'Accept-Encoding': 'gzip, deflate, br',
            'X-Requested-With': 'XMLHttpRequest',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Cache-Control': 'no-cache',
            'Pragma': 'no-cache',
            'Connection': 'keep-alive',
        }
        self.session.headers.update(headers)
        logger.info("Session headers initialized")

    def get(self, url, params=None, timeout=30, **kwargs) -> Optional[requests.Response]:
        try:
            self._rate_limit()
            request_headers = {
                'Referer': 'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc',
                'Origin': 'https://kyfw.12306.cn',
            }
            if 'headers' in kwargs:
                request_headers.update(kwargs.pop('headers'))
            response = self.session.get(url, params=params, timeout=timeout,
                                        headers=request_headers, **kwargs)
            response.raise_for_status()
            logger.debug(f"GET {url} - Status: {response.status_code}")
            return response
        except requests.RequestException as e:
            logger.error(f"GET request failed: {url} - {str(e)}")
            return None

    def post(self, url, data=None, json=None, timeout=30, **kwargs) -> Optional[requests.Response]:
        try:
            self._rate_limit()
            request_headers = {
                'Referer': 'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc',
                'Origin': 'https://kyfw.12306.cn',
            }
            if 'headers' in kwargs:
                request_headers.update(kwargs.pop('headers'))
            response = self.session.post(url, data=data, json=json, timeout=timeout,
                                         headers=request_headers, **kwargs)
            response.raise_for_status()
            logger.debug(f"POST {url} - Status: {response.status_code}")
            return response
        except requests.RequestException as e:
            logger.error(f"POST request failed: {url} - {str(e)}")
            return None

    def _rate_limit(self, delay=None):
        if delay is None:
            delay = settings.crawler_request_delay
        elapsed = time.time() - self.last_request_time
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self.last_request_time = time.time()

    def close(self):
        self.session.close()
        logger.info("Session closed")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
