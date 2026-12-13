"""
Навантажувальний клієнт: N процесів, кожен робить per_client запитів
POST /inc {"user_id": ...} по одному keep-alive з'єднанню. Старт одночасний (Barrier).
Виводить один рядок JSON: час, кількість успішних запитів, RPS.
"""
import argparse
import http.client
import json
import socket
import time
from multiprocessing import Barrier, Process, Queue


def worker(host, port, n, user_id, barrier, results):
    conn = http.client.HTTPConnection(host, port)
    conn.connect()
    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    conn.request("GET", f"/count?user_id={user_id}")     # прогрів з'єднання
    conn.getresponse().read()
    body = json.dumps({"user_id": user_id})
    headers = {"Content-Type": "application/json"}

    barrier.wait()
    ok = 0
    for _ in range(n):
        conn.request("POST", "/inc", body=body, headers=headers)
        resp = conn.getresponse()
        resp.read()
        if resp.status == 200:
            ok += 1
    conn.close()
    results.put(ok)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clients", type=int, default=10)
    ap.add_argument("--per-client", type=int, default=10_000)
    ap.add_argument("--user-id", type=int, default=1)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()

    barrier = Barrier(a.clients + 1)
    results = Queue()
    procs = [Process(target=worker, args=(a.host, a.port, a.per_client, a.user_id, barrier, results))
             for _ in range(a.clients)]
    for p in procs:
        p.start()
    barrier.wait()
    t0 = time.perf_counter()
    ok = sum(results.get() for _ in procs)
    elapsed = time.perf_counter() - t0
    for p in procs:
        p.join()
    print(json.dumps({"clients": a.clients, "per_client": a.per_client, "user_id": a.user_id,
                      "ok": ok, "time_s": round(elapsed, 3), "rps": round(ok / elapsed, 1)}))


if __name__ == "__main__":
    main()
