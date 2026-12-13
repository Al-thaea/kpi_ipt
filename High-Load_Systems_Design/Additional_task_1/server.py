"""
Web-counter з кешуванням (Advanced Task 1).

HTTP API:
  POST /inc            тіло: {"user_id": 1}  -> інкремент лічильника користувача
  GET  /count?user_id=1                      -> поточне значення
  GET  /stats                                -> кількість повторів оптимістичного блокування

Режими (--mode):
  pg : запис у PostgreSQL напряму, UPDATE ... SET counter = counter + 1
  hz : робота через IMap "counters" кластера Hazelcast з оптимістичним блокуванням
       (get -> replace_if_same). Читання/запис у PostgreSQL робить сам Hazelcast
       через GenericMapStore (read-through, write-through або write-behind —
       залежить лише від конфігурації кластера).
"""
import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import hazelcast
import psycopg2

from counter_types import Counter, CounterSerializer


class PgCounter:
    """Прямий запис у БД: окрема транзакція на кожен інкремент."""

    def __init__(self, dsn):
        self.dsn = dsn
        self._local = threading.local()          # окреме з'єднання на кожен потік

    def _conn(self):
        if not hasattr(self._local, "conn"):
            self._local.conn = psycopg2.connect(self.dsn)
        return self._local.conn

    def inc(self, user_id):
        conn = self._conn()
        with conn.cursor() as cur:
            cur.execute("UPDATE user_counter SET counter = counter + 1 WHERE user_id = %s",
                        (user_id,))
        conn.commit()

    def get(self, user_id):
        conn = self._conn()
        with conn.cursor() as cur:
            cur.execute("SELECT counter FROM user_counter WHERE user_id = %s", (user_id,))
            row = cur.fetchone()
        conn.commit()
        return row[0] if row else 0

    def retries(self):
        return 0


class HzCounter:
    """IMap з оптимістичним блокуванням; БД за ним — через GenericMapStore."""

    def __init__(self, members):
        self.client = hazelcast.HazelcastClient(
            cluster_name="dev", cluster_members=members, smart_routing=False,
            compact_serializers=[CounterSerializer()])
        self.map = self.client.get_map("counters").blocking()
        self._retries = 0
        self._lock = threading.Lock()

    def inc(self, user_id):
        while True:
            old = self.map.get(user_id)              # read-through: промах -> завантаження з БД
            if old is None:                          # рядка в БД немає
                if self.map.put_if_absent(user_id, Counter(1)) is None:
                    return
            elif self.map.replace_if_same(user_id, old, Counter(old.counter + 1)):
                return                               # write-through / write-behind у БД
            with self._lock:
                self._retries += 1                   # значення змінив інший потік — повтор

    def get(self, user_id):
        v = self.map.get(user_id)
        return v.counter if v else 0

    def retries(self):
        return self._retries


def reset_user(dsn, user_id, counter):
    """Обнулити лічильник у БД; для режиму hz — ще й прибрати ключ з кешу."""
    conn = psycopg2.connect(dsn)
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO user_counter (user_id, counter) VALUES (%s, 0) "
                    "ON CONFLICT (user_id) DO UPDATE SET counter = 0", (user_id,))
    conn.close()
    if isinstance(counter, HzCounter):
        counter.map.evict(user_id)                   # наступний get знову прочитає 0 з БД


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    counter = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        if urlparse(self.path).path != "/inc":
            return self._send(b"not found", 404)
        try:
            user_id = int(json.loads(body)["user_id"])
        except (ValueError, KeyError, TypeError):
            return self._send(b"bad request: expected {\"user_id\": <int>}", 400)
        self.counter.inc(user_id)
        self._send(b"ok")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/count":
            user_id = int(parse_qs(url.query).get("user_id", ["1"])[0])
            self._send(str(self.counter.get(user_id)).encode())
        elif url.path == "/stats":
            self._send(json.dumps({"retries": self.counter.retries()}).encode())
        else:
            self._send(b"not found", 404)

    def _send(self, body, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        if not self.close_connection:
            self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CounterServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


def main():
    ap = argparse.ArgumentParser(description="Web-counter with Hazelcast caching")
    ap.add_argument("--mode", choices=["pg", "hz"], required=True)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--dsn", default="dbname=countersdb user=postgres password=postgres "
                                     "host=127.0.0.1 port=5433")
    ap.add_argument("--hz-members", default="127.0.0.1:5701,127.0.0.1:5702,127.0.0.1:5703")
    ap.add_argument("--reset-user", type=int, help="обнулити лічильник цього користувача при старті")
    args = ap.parse_args()

    counter = PgCounter(args.dsn) if args.mode == "pg" else HzCounter(args.hz_members.split(","))
    if args.reset_user is not None:
        reset_user(args.dsn, args.reset_user, counter)
    Handler.counter = counter
    server = CounterServer(("127.0.0.1", args.port), Handler)
    print(f"[server] mode={args.mode} port={args.port} pid={os.getpid()}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print(f"[server] optimistic-lock retries: {counter.retries()}", flush=True)


if __name__ == "__main__":
    main()
