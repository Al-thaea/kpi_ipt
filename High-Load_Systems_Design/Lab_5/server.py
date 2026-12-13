"""
Web-counter server (Task 1, high-load systems).

HTTP API:
  GET /inc    -> increments the counter, returns "ok"
  GET /count  -> returns the current counter value

Storage modes (--mode):
  memory : counter in a process variable                       (Part I)
  disk   : counter in a file, durably written on every /inc    (Part II)

Multithreading : ThreadingHTTPServer, one thread per connection.
Thread safety  : threading.Lock around read-modify-write (no lost update).
--no-lock and --race-window exist only to demonstrate lost update.
"""
import argparse
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import hazelcast
import psycopg2
from pymongo import MongoClient
from cassandra import ConsistencyLevel
from cassandra.cluster import Cluster
from pymongo.write_concern import WriteConcern


class MemoryCounter:
    """Counter in process memory (Part I)."""

    def __init__(self, use_lock=True, race_window=0.0):
        self._value = 0
        self._lock = threading.Lock() if use_lock else None
        self._race_window = race_window

    def inc(self):
        if self._lock is not None:
            with self._lock:              # read-modify-write is atomic
                self._value += 1
        else:
            # Unsafe on purpose (demo): explicit read -> write. The optional
            # sleep only widens a race window that already exists.
            tmp = self._value
            if self._race_window:
                time.sleep(self._race_window)
            self._value = tmp + 1

    def get(self):
        if self._lock is not None:
            with self._lock:
                return self._value
        return self._value


class DiskCounter:
    """Counter in a file on disk (Part II).

    Every /inc reads the value from the file and writes the new value back
    durably and atomically:
      1. write the new value to a temporary file and fsync it
         (data really on disk, not only in the OS page cache);
      2. os.replace() it over the counter file - an atomic rename, so after a
         crash the file holds either the old or the new value, never a torn one;
      3. fsync the directory, so the rename itself survives a crash.
    The value survives server restarts; --reset starts again from 0.
    """

    def __init__(self, path, use_lock=True, reset=False):
        self.path = os.path.abspath(path)
        self.dir_path = os.path.dirname(self.path)
        self._lock = threading.Lock() if use_lock else None
        if reset or not os.path.exists(self.path):
            self._write(0)

    def _read(self):
        with open(self.path, "rb") as f:
            return int(f.read() or b"0")

    def _write(self, value):
        # unique temp name per process+thread: concurrent writers never share it
        tmp_path = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            os.write(fd, str(value).encode())
            os.fsync(fd)                          # 1. temp file on disk
        finally:
            os.close(fd)
        os.replace(tmp_path, self.path)      # 2. atomic rename
        dfd = os.open(self.dir_path, os.O_RDONLY)
        try:
            os.fsync(dfd)                         # 3. rename on disk
        finally:
            os.close(dfd)

    def inc(self):
        if self._lock is not None:
            with self._lock:
                self._write(self._read() + 1)
        else:
            self._write(self._read() + 1)

    def get(self):
        if self._lock is not None:
            with self._lock:
                return self._read()
        return self._read()


class PostgresCounter:
    """Лічильник у PostgreSQL (лаба 2, частина II): in-place update."""

    def __init__(self, dsn, reset=False):
        self.dsn = dsn
        self._local = threading.local()          # окреме з'єднання на кожен потік
        conn = psycopg2.connect(dsn)
        cur = conn.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS user_counter (
            user_id INTEGER PRIMARY KEY,
            counter INTEGER NOT NULL,
            version INTEGER NOT NULL)""")
        cur.execute("INSERT INTO user_counter VALUES (1, 0, 0) ON CONFLICT DO NOTHING")
        if reset:
            cur.execute("UPDATE user_counter SET counter = 0, version = 0 WHERE user_id = 1")
        conn.commit()
        conn.close()

    def _conn(self):
        if not hasattr(self._local, "conn"):
            self._local.conn = psycopg2.connect(self.dsn)
        return self._local.conn

    def inc(self):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute("UPDATE user_counter SET counter = counter + 1 WHERE user_id = %s", (1,))
        conn.commit()                            # окрема транзакція на кожен /inc

    def get(self):
        conn = self._conn()
        cur = conn.cursor()
        cur.execute("SELECT counter FROM user_counter WHERE user_id = 1")
        value = cur.fetchone()[0]
        conn.commit()
        return value


class HazelcastCounter:
    """Лічильник у кластері Hazelcast: IAtomicLong (CP Subsystem)."""

    def __init__(self, members, reset=False):
        self.client = hazelcast.HazelcastClient(cluster_name="dev", cluster_members=members,
                                                smart_routing=False)
        self.counter = self.client.cp_subsystem.get_atomic_long("counter").blocking()
        if reset:
            self.counter.set(0)

    def inc(self):
        self.counter.increment_and_get()

    def get(self):
        return self.counter.get()


class MongoCounter:
    """Лічильник у replica set MongoDB: findOneAndUpdate з writeConcern=majority."""

    def __init__(self, uri, reset=False):
        self.client = MongoClient(uri)
        self.coll = self.client.lab4.get_collection(
            "web_counter", write_concern=WriteConcern(w="majority"))
        if reset:
            self.coll.update_one({"_id": 1}, {"$set": {"count": 0}}, upsert=True)
        else:
            self.coll.update_one({"_id": 1}, {"$setOnInsert": {"count": 0}}, upsert=True)

    def inc(self):
        self.coll.find_one_and_update({"_id": 1}, {"$inc": {"count": 1}})

    def get(self):
        return self.coll.find_one({"_id": 1})["count"]


class CassandraCounter:
    """Лічильник у кластері Cassandra: колонка типу counter у keyspace з RF=3."""

    def __init__(self, hosts, cl, reset=False):
        self.cluster = Cluster(hosts)
        self.session = self.cluster.connect()
        self.session.execute("CREATE KEYSPACE IF NOT EXISTS ks_rf3 WITH replication = "
                             "{'class': 'SimpleStrategy', 'replication_factor': 3}")
        self.session.execute("CREATE TABLE IF NOT EXISTS ks_rf3.likes (id int PRIMARY KEY, count counter)")
        # counter не можна обнулити, тому для --reset беремо новий рядок
        self.id = int(time.time()) if reset else 1
        level = getattr(ConsistencyLevel, cl)
        self.inc_stmt = self.session.prepare("UPDATE ks_rf3.likes SET count = count + 1 WHERE id = ?")
        self.inc_stmt.consistency_level = level
        self.get_stmt = self.session.prepare("SELECT count FROM ks_rf3.likes WHERE id = ?")
        self.get_stmt.consistency_level = ConsistencyLevel.QUORUM
        print(f"[cassandra] consistency={cl} counter id={self.id}", flush=True)

    def inc(self):
        self.session.execute(self.inc_stmt, (self.id,))

    def get(self):
        row = self.session.execute(self.get_stmt, (self.id,)).one()
        return row.count if row else 0


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   # keep-alive: one TCP connection for many requests
    disable_nagle_algorithm = True  # TCP_NODELAY: no ~40 ms Nagle/delayed-ACK stall
    counter = None                  # set in main(); shared by all handler threads

    def do_GET(self):
        if self.path == "/inc":
            self.counter.inc()
            self._send(b"ok")
        elif self.path == "/count":
            self._send(str(self.counter.get()).encode())
        else:
            self._send(b"not found", code=404)

    def _send(self, body, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))   # required for keep-alive
        if not self.close_connection:
            self.send_header("Connection", "keep-alive")     # for HTTP/1.0 clients (ab)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):   # no console line per request
        pass


class CounterServer(ThreadingHTTPServer):
    daemon_threads = True        # handler threads do not block shutdown
    request_queue_size = 128     # backlog for not-yet-accepted connections


def build_counter(args):
    use_lock = not args.no_lock
    if args.mode == "memory":
        return MemoryCounter(use_lock, race_window=args.race_window)
    if args.mode == "postgres":
        return PostgresCounter(args.dsn, reset=args.reset)
    if args.mode == "cassandra":
        return CassandraCounter(args.cass_hosts.split(","), args.cass_cl, reset=args.reset)
    if args.mode == "mongo":
        return MongoCounter(args.mongo_uri, reset=args.reset)
    if args.mode == "hazelcast":
        return HazelcastCounter(args.hz_members.split(","), reset=args.reset)
    return DiskCounter(args.file, use_lock, reset=args.reset)


def main():
    ap = argparse.ArgumentParser(description="Web-counter server")
    ap.add_argument("--mode", choices=["memory", "disk", "postgres", "hazelcast", "mongo", "cassandra"], default="memory")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--cass-hosts", default="172.30.0.2,172.30.0.3,172.30.0.4")
    ap.add_argument("--cass-cl", choices=["ONE", "QUORUM"], default="ONE")
    ap.add_argument("--mongo-uri", default="mongodb://127.0.0.1:27017,127.0.0.1:27018,"
                                           "127.0.0.1:27019/?replicaSet=rs0")
    ap.add_argument("--hz-members", default="127.0.0.1:5701,127.0.0.1:5702,127.0.0.1:5703")
    ap.add_argument("--dsn", default="dbname=counterdb user=postgres password=postgres host=127.0.0.1")
    ap.add_argument("--file", default="counter.dat", help="counter file (disk mode)")
    ap.add_argument("--reset", action="store_true", help="disk mode: start from 0")
    ap.add_argument("--no-lock", action="store_true", help="demo: remove the lock")
    ap.add_argument("--race-window", type=float, default=0.0,
                    help="demo: seconds between read and write when unlocked")
    args = ap.parse_args()

    Handler.counter = build_counter(args)
    server = CounterServer(("127.0.0.1", args.port), Handler)
    print(f"[server] mode={args.mode} lock={not args.no_lock} "
          f"port={args.port} pid={os.getpid()}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
