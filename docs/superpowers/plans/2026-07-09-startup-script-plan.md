# 启动脚本 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 编写 `start.bat` 一键启动 EEE 抢票系统的前后端服务

**Architecture:** 单个 Windows 批处理文件，使用 `start` 命令在新窗口中并行启动 Backend (uvicorn) 和 Frontend (Vite)，最后自动打开浏览器

**Tech Stack:** Windows Batch (.bat)

---

### Task 1: 编写 start.bat

**Files:**
- Create: `E:\ai\eee\start.bat`

- [ ] **Step 1: 编写启动脚本**

```batch
@echo off
chcp 65001 >nul
title EEE 抢票系统

echo ========================================
echo   EEE 12306 抢票系统 - 启动中...
echo ========================================
echo.

echo [1/2] 启动后端服务 (FastAPI :8000)...
cd /d "%~dp0backend"
start "EEE-Backend" cmd /c "python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"

echo [2/2] 启动前端服务 (Vite :5173)...
cd /d "%~dp0train-ticket"
start "EEE-Frontend" cmd /c "npm run dev"

echo.
echo ========================================
echo   启动完成！正在打开浏览器...
echo   后端: http://localhost:8000
echo   前端: http://localhost:5173
echo   API文档: http://localhost:8000/docs
echo ========================================

timeout /t 3 /nobreak >nul
start "" http://localhost:5173

echo 浏览器已打开，按任意键关闭此窗口...
pause >nul
```

- [ ] **Step 2: 测试脚本**

运行: 双击 `E:\ai\eee\start.bat`
预期:
- 打开两个新命令行窗口（EEE-Backend / EEE-Frontend）
- Backend 窗口显示 uvicorn 启动日志
- Frontend 窗口显示 Vite 启动日志
- 3 秒后自动打开浏览器访问 localhost:5173
