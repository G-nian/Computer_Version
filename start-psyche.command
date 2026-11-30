#!/bin/zsh
# 普绪喀本机一键启动（macOS）：找到项目与 Python 后，交给跨平台入口。
# 凭据只在 Python 进程里读一次，不打印、不写进仓库；关闭终端窗口即停止服务。
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
APP_DIR=""
if [[ -f "$HERE/start-psyche.py" ]]; then
  APP_DIR="$HERE"
else
  # 桌面上的副本：优先稳定的主检出，其次才是本次联调工作区。
  for candidate in \
    "$HOME/Desktop/Computer_Version" \
    "$HOME/Desktop/Computer_Version/.claude/worktrees/cv-division-discussion-41814d"
  do
    if [[ -f "$candidate/start-psyche.py" ]]; then
      APP_DIR="$candidate"
      break
    fi
  done
fi

pause_and_exit() {
  printf '\n%s\n' "$1"
  read -r "?按回车关闭窗口..."
  exit 1
}

[[ -n "$APP_DIR" ]] || pause_and_exit "找不到项目目录。请把本文件放回项目根目录，或保留当前的 Computer_Version 工作区。"
cd "$APP_DIR" 2>/dev/null || pause_and_exit "无法进入项目目录：$APP_DIR"

PYTHON="${PSYCHE_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in \
    "$APP_DIR/.venv-asr/bin/python" \
    "$APP_DIR/.venv/bin/python" \
    "$APP_DIR/.venv-demo/bin/python" \
    "$(command -v python3)"
  do
    [[ -n "$candidate" && -x "$candidate" ]] || continue
    if "$candidate" -c "import flask, flask_sock, simple_websocket" >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  done
fi
[[ -n "$PYTHON" ]] || pause_and_exit "没有找到带 Flask 依赖的 Python。请在项目根目录运行：python3 -m pip install -r requirements-live.txt"

if [[ "${PSYCHE_NO_OPEN:-0}" == "1" ]]; then
  set -- --no-open "$@"
fi
exec "$PYTHON" "$APP_DIR/start-psyche.py" "$@"
