# 12306 抢票系统

一个基于 FastAPI + Vue 3 的 12306 余票查询与自动抢票系统，支持余票实时查询、抢票任务调度、候补下单、12306 扫码/密码登录及订单管理。

## 功能特性

- **余票查询**：实时查询 12306 车次余票、票价、席别可用性，支持车站联想与多席别展示
- **自动抢票**：创建抢票任务后台轮询，有票自动下单；支持开售倒计时、截止时间、多车次/多席别/多乘客
- **候补下单**：无票时自动提交候补单并轮询候补状态（待兑现/待付款/成功/失败）
- **12306 登录**：支持扫码登录、账号密码 + 短信验证码登录、Cookie 导入，会话自动续期
- **订单管理**：查看订单详情、模拟支付、取消订单
- **安全鉴权**：系统账号 JWT 鉴权 + token 黑名单登出，密钥与环境隔离

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | FastAPI、SQLAlchemy、SQLite、python-jose(JWT)、passlib、requests、gmssl(SM4) |
| 前端 | Vue 3 (`<script setup>`)、Vite、Axios |
| 爬虫 | 基于 requests 的 12306 接口封装（查询/订票/候补/登录） |

## 项目结构

```
eee/
├── backend/                  # FastAPI 后端
│   ├── app/
│   │   ├── api/              # 路由层：auth / tickets / orders / grab
│   │   ├── auto_grab/        # 抢票任务调度（manager / task / schemas）
│   │   ├── crawler/          # 12306 爬虫（查询 / 订票 / 候补 / 会话管理）
│   │   ├── db/               # SQLAlchemy 模型与会话
│   │   ├── schemas/          # Pydantic 数据模型
│   │   ├── utils/            # 安全(JWT/密码) / 日志 / 网络
│   │   ├── config.py         # 配置（读取 .env）
│   │   └── main.py           # 应用入口
│   ├── requirements.txt
│   └── .env                  # 环境变量（不入库，需自行创建）
├── train-ticket/             # Vue 3 前端
│   ├── src/
│   │   ├── api/              # Axios 接口封装
│   │   ├── components/       # 组件（车次卡片/筛选栏/倒计时等）
│   │   ├── stores/           # 状态（系统认证 / 12306 登录态）
│   │   ├── views/            # 页面（登录/首页抢票/12306登录/订单）
│   │   ├── utils/            # 格式化工具
│   │   └── App.vue
│   └── package.json
├── docs/                     # 设计文档
└── start.bat                 # Windows 一键启动脚本
```

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- npm

### 1. 配置后端

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

创建 `backend/.env`（参考下方配置说明）：

```ini
DEBUG=true
SERVER_HOST=0.0.0.0
SERVER_PORT=8000
SECRET_KEY=<请替换为强随机字符串>
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=10080
CRAWLER_TIMEOUT=10
CRAWLER_MAX_RETRIES=2
CRAWLER_REQUEST_DELAY=0.5
```

启动后端：

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 2. 配置前端

```bash
cd train-ticket
npm install
```

创建 `train-ticket/.env`：

```ini
VITE_API_URL=http://localhost:8000
```

启动前端：

```bash
npm run dev
```

### 3. 一键启动（Windows）

直接运行根目录的 `start.bat`，会同时拉起后端 (:8000) 与前端 (:5173) 并打开浏览器。

启动后访问：

- 前端：http://localhost:5173
- 后端 API 文档：http://localhost:8000/docs

## 使用说明

1. 打开前端页面，注册/登录系统账号
2. 进入「12306 登录」页，扫码或密码登录你的 12306 账号
3. 在首页设置出发地、目的地、日期、车次、席别、乘客，创建抢票任务
4. 任务自动后台轮询：有票则下单，无票则候补；可在任务列表查看进度
5. 抢票成功后到「订单」页查看并支付

> 开售时刻按 12306 规则计算（预售期 14 天，每日 10:00 开售），任务会在开售前等待、开售后高频查询。

## 配置说明

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `SECRET_KEY` | JWT 签名密钥，**必须**设置为强随机值 | 空（未设置则启动时随机生成并告警） |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | token 有效期（分钟） | 10080（7 天） |
| `DEBUG` | 调试日志开关 | false |
| `CRAWLER_TIMEOUT` | 爬虫请求超时（秒） | 10 |
| `CRAWLER_REQUEST_DELAY` | 爬虫请求间隔（秒） | 0.5 |
| `VITE_API_URL` | 前端请求的后端地址 | http://localhost:8000 |

## 安全说明

- 系统账号密码使用 pbkdf2_sha256 哈希存储，登录颁发 JWT
- 登出时 token 加入内存黑名单立即失效（重启后黑名单清空，token 有效至自然过期）
- `SECRET_KEY` 等敏感配置通过 `.env` 注入，`.env` 已在 `.gitignore` 中排除，不会入库
- 订单与抢票任务均校验用户归属，防止越权访问

## 免责声明

本项目仅供学习交流与个人使用。使用本工具需遵守 12306 相关服务条款，因使用本工具产生的一切后果由使用者自行承担。请勿用于商业用途或批量抢票倒卖。
