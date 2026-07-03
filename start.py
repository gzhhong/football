#!/usr/bin/env python3
"""
机器人点球大赛管理系统 — 启动脚本
Usage: python start.py
"""
import subprocess, sys, os

os.chdir(os.path.dirname(os.path.abspath(__file__)))

print("=" * 55)
print("  🤖 机器人点球大赛管理系统")
print("=" * 55)
print()
print("  页面地址：")
print("  ┌─ 记分操作台  http://localhost:5000/")
print("  ├─ 大屏展示    http://localhost:5000/display")
print("  └─ 技术统计    http://localhost:5000/awards")
print()
print("  使用方法：")
print("  1. 记分员在操作台页面选择比赛，点击开始")
print("  2. 每次点球后录入结果，系统自动计算积分")
print("  3. 大屏展示页面投屏到现场LED屏")
print("  4. 比赛结束后在技术统计页面查看奖项")
print()
print("  按 Ctrl+C 停止服务")
print("=" * 55)
print()

subprocess.run([sys.executable, "app.py"])
