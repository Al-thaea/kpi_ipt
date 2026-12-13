"""Порівнює значення лічильника в IMap (Hazelcast) і в таблиці PostgreSQL."""
import argparse
import time

import hazelcast
import psycopg2

from counter_types import CounterSerializer

ap = argparse.ArgumentParser()
ap.add_argument("--user-id", type=int, default=1)
ap.add_argument("--dsn", default="dbname=countersdb user=postgres password=postgres host=127.0.0.1 port=5433")
ap.add_argument("--hz-members", default="127.0.0.1:5701,127.0.0.1:5702,127.0.0.1:5703")
ap.add_argument("--watch", type=int, default=0, help="повторювати N разів з інтервалом 1 с")
a = ap.parse_args()

client = hazelcast.HazelcastClient(cluster_name="dev", cluster_members=a.hz_members.split(","),
                                   smart_routing=False, compact_serializers=[CounterSerializer()])
m = client.get_map("counters").blocking()
conn = psycopg2.connect(a.dsn)
conn.autocommit = True
for i in range(max(a.watch, 1)):
    v = m.get(a.user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT counter FROM user_counter WHERE user_id = %s", (a.user_id,))
        row = cur.fetchone()
    imap, db = (v.counter if v else None), (row[0] if row else None)
    print(f"{time.strftime('%H:%M:%S')}  IMap={imap}  PostgreSQL={db}  "
          f"{'OK, збігаються' if imap == db else 'ще не збігаються'}", flush=True)
    if i + 1 < a.watch:
        time.sleep(1)
client.shutdown()
