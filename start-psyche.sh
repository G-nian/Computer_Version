#!/usr/bin/env bash
# 普绪喀本机一键启动（Linux）：找到项目与 Python 后，交给跨平台入口。
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE" || { echo "无法进入项目目录：$HERE"; exit 1; }

PYTHON="${PSYCHE_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in \
    "$HERE/.venv-asr/bin/python" \
    "$HERE/.venv/bin/python" \
    "$HERE/.venv-demo/bin/python" \
    "$(command -v python3)"
  do
    [[ -n "$candidate" && -x "$candidate" ]] || continue
    if "$candidate" -c "import flask, flask_sock, simple_websocket" >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  done
fi
if [[ -z "$PYTHON" ]]; then
  echo "没有找到带 Flask 依赖的 Python。请在项目根目录运行：python3 -m pip install -r requirements-live.txt"
  exit 1
fi

if [[ "${PSYCHE_NO_OPEN:-0}" == "1" ]]; then
  set -- --no-open "$@"
fi
exec "$PYTHON" "$HERE/start-psyche.py" "$@"
