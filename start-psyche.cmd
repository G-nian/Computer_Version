@echo off
chcp 65001 >nul
rem Psyche one-click launcher for Windows. Delegates to start-psyche.py.
rem Credentials are read once inside Python; never printed or written to the repo.
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="
set "PYTHON_ARGS="

rem Only accept a virtualenv whose interpreter can actually import the web deps.
for %%D in (".venv" ".venv-asr" ".venv-demo") do (
    if not defined PYTHON_EXE if exist "%~dp0%%~D\Scripts\python.exe" (
        "%~dp0%%~D\Scripts\python.exe" -c "import sys, flask, flask_sock, simple_websocket; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
        if not errorlevel 1 set "PYTHON_EXE=%~dp0%%~D\Scripts\python.exe"
    )
)

rem Prefer the py launcher; it never resolves to the Microsoft Store placeholder.
if not defined PYTHON_EXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
        if not errorlevel 1 (
            set "PYTHON_EXE=py"
            set "PYTHON_ARGS=-3"
        )
    )
)

rem Fall back to python.exe, skipping the WindowsApps store alias.
if not defined PYTHON_EXE (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PYTHON_EXE (
            echo %%P | findstr /i "\\WindowsApps\\" >nul
            if errorlevel 1 set "PYTHON_EXE=%%P"
        )
    )
)

if not defined PYTHON_EXE (
    echo 没有找到可用的 Python 3.11+。请安装 Python 3.11 或更新版本，再双击本文件。
    pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo 找到的 Python 无法运行：%PYTHON_EXE%
    echo 请重新安装 Python 3.11 或更新版本，或删除损坏的 .venv 后重试。
    pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
    echo 当前 Python 低于 3.11：%PYTHON_EXE%
    echo 请安装 Python 3.11 或更新版本。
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
