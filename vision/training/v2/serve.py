"""Local-only collector server. No upload endpoint or camera data storage."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
import webbrowser
from ...tools.serve import Handler


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8432)
    p.add_argument('--no-browser',action='store_true')
    args=p.parse_args()
    root=Path(__file__).resolve().parents[3]
    for port in range(args.port,args.port+20):
        try:
            server=ThreadingHTTPServer(('127.0.0.1',port),partial(Handler,directory=str(root)))
            break
        except OSError:
            if port==args.port+19:raise
    url=f'http://127.0.0.1:{port}/vision/training/collector/index.html'
    print(f'Collector: {url}\nCtrl+C to stop. Only local downloads save features.',flush=True)
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()


if __name__=='__main__':main()
