# 启动脚本设计

## 概述

为 EEE 抢票系统编写 Windows 批处理启动脚本，一键启动前后端服务。

## 项目结构

```
eee/
├── backend/          # Python FastAPI 后端 (uvicorn, port 8000)
│   ├── app/main.py   # 应用入口
│   ├── requirements.txt
│   └── .env
├── train-ticket/     # Vue 3 + Vite 前端 (port 5173)
│   ├── package.json
│   └── .env
└── start.bat         # 启动脚本（新增）
```

## 设计

### 文件

- `start.bat` — 放在项目根目录，双击即可启动

### 行为

1. 打印标题文字
2. 在新窗口启动 Backend（`uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`）
3. 在新窗口启动 Frontend（`npm run dev`）
4. 等待 3 秒后自动打开浏览器访问 `http://localhost:5173`
5. 打印完成提示

### 设计要点

- 使用 `start "title" cmd /c` 为前后端各开独立窗口，便于查看日志
- 窗口标题区分为 `EEE-Backend` 和 `EEE-Frontend`
- 后端使用 `--reload` 支持开发热重载
- 使用 `uvicorn` 命令直接启动（配合 cd 到 backend 目录读取 .env）
- 前端端口默认为 Vite 默认的 5173

### 前置条件

- Python 环境已安装依赖（`pip install -r requirements.txt`）
- Node.js 环境已安装依赖（`npm install`）
