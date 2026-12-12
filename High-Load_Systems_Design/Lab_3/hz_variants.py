import argparse, json, threading, time
import hazelcast

MEMBERS = ["127.0.0.1:5701", "127.0.0.1:5702", "127.0.0.1:5703"]
KEY = "counter"


def w_no_lock(m, n, st):
    for _ in range(n):
        counter = m.get(KEY)
        counter = counter + 1
        m.put(KEY, counter)


def w_pessimistic(m, n, st):
    for _ in range(n):
        m.lock(KEY)
        try:
            counter = m.get(KEY)
            counter = counter + 1
            m.put(KEY, counter)
        finally:
            m.unlock(KEY)


def w_optimistic(m, n, st):
    for _ in range(n):
        while True:
            old = m.get(KEY)
            new = old + 1
            if m.replace_if_same(KEY, old, new):
                break
            st["retries"] += 1


def w_atomic(a, n, st):
    for _ in range(n):
        a.increment_and_get()


VARIANTS = {
    "no_lock": w_no_lock,
    "pessimistic": w_pessimistic,
    "optimistic": w_optimistic,
    "atomic_long": w_atomic,
}


def run(variant, threads, n):
    client = hazelcast.HazelcastClient(cluster_name="dev", cluster_members=MEMBERS, smart_routing=False)
    if variant == "atomic_long":
        obj = client.cp_subsystem.get_atomic_long("counter").blocking()
        obj.set(0)
        read_final = obj.get
    else:
        obj = client.get_map("counter_map").blocking()
        obj.put(KEY, 0)
        read_final = lambda: obj.get(KEY)

    worker = VARIANTS[variant]
    barrier = threading.Barrier(threads + 1)
    stats = [{"retries": 0} for _ in range(threads)]

    def thread_main(i):
        barrier.wait()
        worker(obj, n, stats[i])

    ts = [threading.Thread(target=thread_main, args=(i,)) for i in range(threads)]
    for t in ts:
        t.start()
    barrier.wait()
    t0 = time.perf_counter()
    for t in ts:
        t.join()
    elapsed = time.perf_counter() - t0

    final = read_final()
    client.shutdown()
    expected = threads * n
    return {
        "variant": variant, "expected": expected, "final": final,
        "lost": expected - final,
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