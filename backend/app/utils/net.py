"""网络工具：强制 IPv4，规避 IPv6 不通导致的首次握手超时

12306 解析出 IPv6 地址（240e:...）但很多家庭/办公网络 IPv6 路由不通，
Python requests 默认按 DNS 顺序优先尝试 IPv6，会等 ~60s 超时才回退 IPv4。
浏览器用 Happy Eyeballs 算法快速回退，所以秒开；Python 需手动强制 IPv4。
"""
import socket
import urllib3.util.connection as urllib3_cn
from requests.adapters import HTTPAdapter
from urllib3.poolmanager import PoolManager


class IPv4HTTPAdapter(HTTPAdapter):
    """强制只走 IPv4 的 HTTPAdapter"""

    def init_poolmanager(self, connections, maxsize, block=False, **kwargs):
        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            source_address=kwargs.get("source_address"),
            **kwargs,
        )


def force_ipv4(session) -> None:
    """给 requests.Session 装上 IPv4-only 适配器"""
    session.mount("https://", IPv4HTTPAdapter())
    session.mount("http://", IPv4HTTPAdapter())


# 全局 monkey-patch：让 urllib3 底层 socket 只用 AF_INET
# 这样连裸 requests.get()（非 session）也走 IPv4
_orig_allowed_gai_family = urllib3_cn.allowed_gai_family


def _allowed_gai_family_ipv4():
    return socket.AF_INET


def patch_ipv4_globally() -> None:
    if urllib3_cn.allowed_gai_family is not _allowed_gai_family_ipv4:
        urllib3_cn.allowed_gai_family = _allowed_gai_family_ipv4


patch_ipv4_globally()
