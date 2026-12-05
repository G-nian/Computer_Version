@echo off
setlocal
rem 采集台入口：只服务于 vision/training/collector/index.html，不需要 PyTorch。
rem 训练与复验命令另用 vision/training/v2/requirements.txt 的独立环境。
cd /d "%~dp0..\..\.."

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

"%PY%" -c "import sys;print('collector interpreter:',sys.executable,sys.version.split()[0])"
"%PY%" -m vision.training.v2.serve
if errorlevel 1 (
  echo.
  echo 采集台启动失败。请先在仓库根目录按 docs/development-environment.md 建好 .venv，
  echo 并运行 python -m pip install -r requirements.txt；采集台本身不依赖 numpy/torch。
  pause
)
