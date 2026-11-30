@echo off
rem 普绪喀本机一键启动（Windows）：找到项目与 Python 后，交给跨平台入口。
rem 凭据只在 Python 进程里读一次，不打印、不写进仓库；关闭窗口即停止服务。
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHON_EXE="
set "PYTHON_ARGS="
if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%~dp0.venv-asr\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv-asr\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%~dp0.venv-demo\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv-demo\Scripts\python.exe"

if not defined PYTHON_EXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=py"
        set "PYTHON_ARGS=-3"
    )
)
if not defined PYTHON_EXE (
    where python >nul 2>nul
    if not errorlevel 1 set "PYTHON_EXE=python"
)

if not defined PYTHON_EXE (
    echo 没有找到 Python。请安装 Python 3.11 或更新版本，再双击本文件。
    pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
    echo 当前 Python 低于 3.11。请安装 Python 3.11 或更新版本。
    pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import flask, flask_sock, simple_websocket" >nul 2>nul
if errorlevel 1 (
    echo 当前 Python 缺少 Flask 依赖。请在项目根目录运行：
    echo   "%PYTHON_EXE%" %PYTHON_ARGS% -m pip install -r requirements-live.txt
    pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% "%~dp0start-psyche.py" %*
set "STATUS=%ERRORLEVEL%"
if not "%STATUS%"=="0" pause
exit /b %STATUS%
