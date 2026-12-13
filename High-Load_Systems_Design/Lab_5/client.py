"""
HTTP load client for the web-counter (Task 1).

Runs N clients in parallel. Each client is a separate process (real
parallelism, not limited by the GIL), opens one keep-alive connection and makes
`per_client` sequential GET /inc calls. All clients wait on a shared barrier and
start sending at the same moment.

time = wall time from the simultaneous start until the last client finishes.
RPS  = successful requests / time.

Prints one JSON line with the result, so a runner script can parse it.
"""
import argparse
import http.client
import json
import socket
import time
from multiprocessing import Barrier, Process, Queue


def worker(host, port, n, barrier, results):
    conn = http.client.HTTPConnection(host, port)
    conn.connect()
    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # no Nagle delay
    conn.request("GET", "/count")          # warm-up: connection set up before timing
    conn.getresponse().read()

    barrier.wait()                         # all clients start together
    ok = 0
    for _ in range(n):
        conn.request("GET", "/inc")
        resp = conn.getresponse()
        resp.read()                        # drain the body to reuse the connection
        if resp.status == 200:
            ok += 1
    conn.close()
    results.put(ok)


def main():
    ap = argparse.ArgumentParser(description="Web-counter load client")
    ap.add_argument("--clients", type=int, required=True, help="parallel clients")
    ap.add_argument("--per-client", type=int, default=10_000, help="calls per client")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()

    barrier = Barrier(args.clients + 1)    # +1: the parent releases everyone
    results = Queue()
    procs = [Process(target=worker,
                     args=(args.host, args.port, args.per_client, barrier, results))
             for _ in range(args.clients)]
    for p in procs:
        p.start()

    barrier.wait()                         # start!
    t0 = time.perf_counter()
    ok = sum(results.get() for _ in procs) # each client reports when it is done
    elapsed = time.perf_counter() - t0
    for p in procs:
        p.join()

    requests = args.clients * args.per_client
    print(json.dumps({
        "clients": args.clients,
        "per_client": args.per_client,
        "requests": requests,
        "ok": ok,
        "time_s": round(elapsed, 3),
        "rps": round(ok / elapsed, 1),
    }))


if __name__ == "__main__":
    main()
