"""日志：控制台 + 文件（按大小轮转），方便查看历史。

文件路径：backend/logs/eee.log，单文件 2MB，保留 5 个备份。

说明：uvicorn 启动时会预置 root logger 的控制台 handler，因此控制台输出交给
uvicorn 管理（避免重复打印）；本模块只负责追加"文件 handler"，保证历史可查。
app.* 各 logger 默认 propagate=True，记录会向上冒泡到 root，被文件 handler 捕获。
"""
import logging
import logging.handlers
import os
import sys

_configured = False

# logs 目录放在 backend/ 下（logger.py 在 app/utils/，上三级即 backend/）
_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "logs")
_LOG_FILE = os.path.join(_LOG_DIR, "eee.log")

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


def _configure():
    global _configured
    if _configured:
        return
    # 立即置位，防止多模块并发导入时重复配置（同一进程内）
    _configured = True

    # 确保日志目录存在（RotatingFileHandler 不会自动建目录）
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
    except Exception:
        pass

    fmt = logging.Formatter(_FORMAT, datefmt=_DATEFMT)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    # 控制台：仅当 root 还没有任何 handler 时才添加。
    # uvicorn 启动时已为 root 预置控制台 handler，此时不再重复添加，避免双打印；
    # 直接 python 脚本运行（无 uvicorn）时 root 为空，补一个控制台 handler。
    if not root.handlers:
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        root.addHandler(console)

    # 文件：无论 root 是否已有 handler 都追加，确保历史可查。
    try:
        file_handler = logging.handlers.RotatingFileHandler(
            _LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except Exception as e:
        # 文件 handler 失败不影响控制台输出
        print(f"[logger] 文件日志初始化失败: {e}", file=sys.stderr)


def get_logger(name: str) -> logging.Logger:
    _configure()
    return logging.getLogger(name)


def log_file_path() -> str:
    """返回当前日志文件绝对路径，供需要时展示给用户。"""
    return _LOG_FILE
