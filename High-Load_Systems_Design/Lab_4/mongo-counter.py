import argparse, json, threading, time
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

URI = "mongodb://127.0.0.1:27017,127.0.0.1:27018,127.0.0.1:27019/?replicaSet=rs0"


def likes(client, w):
    wc = WriteConcern(w=int(w) if w.isdigit() else w)
    return client.lab4.get_collection("likes", write_concern=wc,
                                      read_concern=ReadConcern("majority"))


def run(w, clients, n):
    admin = MongoClient(URI)
    coll = likes(admin, "majority")
    coll.delete_many({})
    coll.insert_one({"_id": 1, "likes": 0})

    barrier = threading.Barrier(clients + 1)
    stats = [{"ok": 0, "errors": 0} for _ in range(clients)]

    def client_main(i):
        cl = MongoClient(URI)                
        col = likes(cl, w)
        barrier.wait()
        for _ in range(n):
            try:
                col.find_one_and_update({"_id": 1}, {"$inc": {"likes": 1}})
                stats[i]["ok"] += 1
            except PyMongoError:
                stats[i]["errors"] += 1
        cl.close()

    ts = [threading.Thread(target=client_main, args=(i,)) for i in range(clients)]
    for t in ts:
        t.start()
    barrier.wait()
    t0 = time.perf_counter()
    for t in ts:
        t.join()
    elapsed = time.perf_counter() - t0

    final_local = admin.lab4.get_collection("likes", read_concern=ReadConcern("local")) \
                       .find_one({"_id": 1})["likes"]
    time.sleep(3)                                   
    final = coll.find_one({"_id": 1})["likes"]      
    admin.close()
    ok = sum(s["ok"] for s in stats)
    return {
        "w": w, "expected": clients * n, "acknowledged": ok,
        "errors": sum(s["errors"] for s in stats),
        "final_local": final_local, "final": final, "lost_acknowledged": ok - final,
        "time_s": round(elapsed, 3),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--w", default="1", help="writeConcern: 1 або majority")
    ap.add_argument("--clients", type=int, default=10)
    ap.add_argument("--n", type=int, default=10_000)
    a = ap.parse_args()
    print(json.dumps(run(a.w, a.clients, a.n)))