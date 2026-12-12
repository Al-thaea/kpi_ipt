import argparse, json, threading, time
import psycopg2, psycopg2.errors

DSN = "dbname=counterdb user=postgres password=postgres host=127.0.0.1"

SELECT = "SELECT counter FROM user_counter WHERE user_id = 1"
SELECT_FOR_UPDATE = "SELECT counter FROM user_counter WHERE user_id = 1 FOR UPDATE"
SELECT_VERSION = "SELECT counter, version FROM user_counter WHERE user_id = 1"
UPDATE_SET = "UPDATE user_counter SET counter = %s WHERE user_id = %s"
UPDATE_INPLACE = "UPDATE user_counter SET counter = counter + 1 WHERE user_id = %s"
UPDATE_OPTIMISTIC = ("UPDATE user_counter SET counter = %s, version = %s "
                     "WHERE user_id = %s AND version = %s")


def setup_and_reset():
    conn = psycopg2.connect(DSN)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS user_counter (
        user_id INTEGER PRIMARY KEY,
        counter INTEGER NOT NULL,
        version INTEGER NOT NULL)""")
    cur.execute("""INSERT INTO user_counter (user_id, counter, version)
        VALUES (1, 0, 0)
        ON CONFLICT (user_id) DO UPDATE SET counter = 0, version = 0""")
    conn.commit()
    conn.close()


def read_final():
    conn = psycopg2.connect(DSN)
    cur = conn.cursor()
    cur.execute(SELECT_VERSION)
    row = cur.fetchone()
    conn.close()
    return row


def w_lost_update(conn, n, st):
    cur = conn.cursor()
    for _ in range(n):
        cur.execute(SELECT)
        counter = cur.fetchone()[0]
        counter = counter + 1
        cur.execute(UPDATE_SET, (counter, 1))
        conn.commit()


def w_serializable(conn, n, st):
    conn.set_session(isolation_level="SERIALIZABLE")
    cur = conn.cursor()
    for _ in range(n):
        try:
            cur.execute(SELECT)
            counter = cur.fetchone()[0]
            counter = counter + 1
            cur.execute(UPDATE_SET, (counter, 1))
            conn.commit()
        except psycopg2.errors.SerializationFailure:
            conn.rollback()
            st["errors"] += 1


def w_serializable_retry(conn, n, st):
    conn.set_session(isolation_level="SERIALIZABLE")
    cur = conn.cursor()
    for _ in range(n):
        while True:
            try:
                cur.execute(SELECT)
                counter = cur.fetchone()[0]
                counter = counter + 1
                cur.execute(UPDATE_SET, (counter, 1))
                conn.commit()
                break
            except psycopg2.errors.SerializationFailure:
                conn.rollback()
                st["retries"] += 1


def w_inplace(conn, n, st):
    cur = conn.cursor()
    for _ in range(n):
        cur.execute(UPDATE_INPLACE, (1,))
        conn.commit()


def w_for_update(conn, n, st):
    cur = conn.cursor()
    for _ in range(n):
        cur.execute(SELECT_FOR_UPDATE)
        counter = cur.fetchone()[0]
        counter = counter + 1
        cur.execute(UPDATE_SET, (counter, 1))
        conn.commit()


def w_optimistic(conn, n, st):
    cur = conn.cursor()
    for _ in range(n):
        while True:
            cur.execute(SELECT_VERSION)
            counter, version = cur.fetchone()
            counter = counter + 1
            cur.execute(UPDATE_OPTIMISTIC, (counter, version + 1, 1, version))
            conn.commit()
            count = cur.rowcount
            if count > 0:
                break
            st["retries"] += 1


VARIANTS = {
    "lost_update": w_lost_update,
    "serializable": w_serializable,
    "serializable_retry": w_serializable_retry,
    "inplace": w_inplace,
    "for_update": w_for_update,
    "optimistic": w_optimistic,
}


def run(variant, threads, n):
    setup_and_reset()
    worker = VARIANTS[variant]
    barrier = threading.Barrier(threads + 1)
    stats = [{"errors": 0, "retries": 0} for _ in range(threads)]

    def thread_main(i):
        conn = psycopg2.connect(DSN)      
        barrier.wait()
        worker(conn, n, stats[i])
        conn.close()

    ts = [threading.Thread(target=thread_main, args=(i,)) for i in range(threads)]
    for t in ts:
        t.start()
    barrier.wait()
    t0 = time.perf_counter()
    for t in ts:
        t.join()
    elapsed = time.perf_counter() - t0

    final, _ = read_final()
    expected = threads * n
    return {
        "variant": variant, "expected": expected, "final": final,
        "lost": expected - final,
        "errors": sum(s["errors"] for s in stats),
        "retries": sum(s["retries"] for s in stats),
        "time_s": round(elapsed, 3),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=list(VARIANTS), required=True)
    ap.add_argument("--threads", type=int, default=10)
    ap.add_argument("--n", type=int, default=10_000)
    a = ap.parse_args()
    print(json.dumps(run(a.variant, a.threads, a.n)))