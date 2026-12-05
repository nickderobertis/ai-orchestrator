"""A logging HTTP(S) proxy for the detector-comparison spike (throwaway; standard library only).

    python3 -I netlog.py --log FILE        # prints the port it listens on, then serves

Every client connection is one JSON line in FILE when it closes: the method (``CONNECT`` for
HTTPS tunnels), the host and port asked for, and the bytes sent up and down through it, TLS
included. Installs and model downloads run with ``HTTP(S)_PROXY`` pointing here, so the
hosts each one contacts and the bytes it moves are measured rather than read from docs.
"""

from __future__ import annotations

import argparse
import json
import select
import socket
import socketserver
import sys
import threading
import time

LOCK = threading.Lock()


class Handler(socketserver.BaseRequestHandler):
    log_path = ""

    def handle(self) -> None:
        c = self.request
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = c.recv(65536)
            if not chunk:
                return
            head += chunk
        line = head.split(b"\r\n", 1)[0].decode("latin1")
        method, target, _ = line.split(" ", 2)
        rec = {"t": time.time(), "method": method, "up": 0, "down": 0}
        try:
            if method == "CONNECT":
                host, port = target.rsplit(":", 1)
                upstream = socket.create_connection((host, int(port)), timeout=60)
                c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                rest = head.split(b"\r\n\r\n", 1)[1]
            else:  # an absolute-URI request: forward it as it came
                hostpart = target.split("://", 1)[1].split("/", 1)[0]
                host, port = (hostpart.rsplit(":", 1) + ["80"])[:2] if ":" in hostpart else (hostpart, "80")
                upstream = socket.create_connection((host, int(port)), timeout=60)
                rest = head
            rec.update(host=host, port=int(port))
            if rest:
                upstream.sendall(rest)
                rec["up"] += len(rest)
            socks = [c, upstream]
            while True:
                r, _, _ = select.select(socks, [], [], 120)
                if not r:
                    break
                done = False
                for s in r:
                    data = s.recv(262144)
                    if not data:
                        done = True
                        break
                    if s is c:
                        upstream.sendall(data)
                        rec["up"] += len(data)
                    else:
                        c.sendall(data)
                        rec["down"] += len(data)
                if done:
                    break
            upstream.close()
        except Exception as e:  # noqa: BLE001 — recorded, the client sees the connection drop
            rec["error"] = repr(e)
        with LOCK, open(self.log_path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    Handler.log_path = args.log
    srv = Server(("127.0.0.1", 0), Handler)
    print(srv.server_address[1], flush=True)
    sys.stdout.close()
    srv.serve_forever()


if __name__ == "__main__":
    main()
