"""视觉模块的本地开发服务器。

比 python -m http.server 多做三件事，都是这次联调踩出来的：
  1. 正确的 MIME：.wasm → application/wasm（否则 instantiateStreaming 回退，加载变慢）
  2. 禁用缓存：调试期改了 js 却拿到旧文件，排查会被误导
  3. 多线程：14 MB wasm 传输时不阻塞其他请求

用法：
    .\\.venv\\python.exe vision/tools/serve.py            # 默认 127.0.0.1:8421，根目录=仓库根
    .\\.venv\\python.exe vision/tools/serve.py --port 9000
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import socketserver
import sys
from pathlib import Path

EXTRA_TYPES = {
    ".wasm": "application/wasm",
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".json": "application/json",
    ".task": "application/octet-stream",
    ".html": "text/html",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **(http.server.SimpleHTTPRequestHandler.extensions_map or {}),
        **EXTRA_TYPES,
    }

    def end_headers(self):
        # 调试期不缓存：避免改完文件还加载旧版本
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):  # noqa: A002 - 保持父类签名
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8421)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--root", default=None, help="服务根目录，默认仓库根")
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    if not root.is_dir():
        print(f"根目录不存在: {root}", file=sys.stderr)
        return 1

    handler = functools.partial(Handler, directory=str(root))
    os.chdir(root)
    with ThreadingServer((args.bind, args.port), handler) as httpd:
        print(f"serving {root}", flush=True)
        print(f"  demo   http://{args.bind}:{args.port}/vision/runtime/demo.html", flush=True)
        print(f"  replay http://{args.bind}:{args.port}/vision/runtime/replay.html", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())