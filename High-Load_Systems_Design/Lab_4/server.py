import argparse
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import hazelcast
import psycopg2
from pymongo import MongoClient
from pymongo.write_concern import WriteConcern


class MemoryCounter:

    def __init__(self, use_lock=True, race_window=0.0):
        self._value = 0
        self._lock = threading.Lock() if use_lock else None
        self._race_window = race_window

    def inc(self):
        if self._lock is not None:
            with self._lock:              
                self._value += 1
        else:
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
            os.fsync(fd)                          
        finally:
            os.close(fd)
        os.replace(tmp_path, self.path)      
        dfd = os.open(self.dir_path, os.O_RDONLY)
        try:
            os.fsync(dfd)                        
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
        self._local = threading.local()         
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
        conn.commit()                            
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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   
    disable_nagle_algorithm = True  
    counter = None                  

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


def build_counter(args):
    use_lock = not args.no_lock
    if args.mode == "memory":
        return MemoryCounter(use_lock, race_window=args.race_window)
    if args.mode == "postgres":
        return PostgresCounter(args.dsn, reset=args.reset)
    if args.mode == "mongo":
        return MongoCounter(args.mongo_uri, reset=args.reset)
    if args.mode == "hazelcast":
        return HazelcastCounter(args.hz_members.split(","), reset=args.reset)
    return DiskCounter(args.file, use_lock, reset=args.reset)


def main():
    ap = argparse.ArgumentParser(description="Web-counter server")
    ap.add_argument("--mode", choices=["memory", "disk", "postgres", "hazelcast", "mongo"], default="memory")
    ap.add_argument("--port", type=int, default=8080)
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