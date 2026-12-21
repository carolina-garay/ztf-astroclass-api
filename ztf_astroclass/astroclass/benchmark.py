"""One closed-loop scenario: concurrent clients inside the Kubernetes cluster."""
import argparse
import concurrent.futures
import json
import statistics
import time
import urllib.request
import urllib.error
from collections import Counter
from datetime import datetime,timezone

def run(url,concurrency,seconds,replicas):
    payload=json.dumps({"log_Per":0.15,"gAmp":0.30,"rAmp":0.25,"g_r":0.5,"rmag":16.1,"Ng":80,"Nr":75}).encode()
    def one():
        begin=time.perf_counter()
        try:
            r=urllib.request.Request(url,data=payload,headers={"Content-Type":"application/json","Connection":"close"},method="POST")
            with urllib.request.urlopen(r,timeout=15) as response:
                data=json.load(response)
                code=response.status
                if data.get("classification") not in ("ROT","ECL"):code=502
                label=data.get("model_version")
        except urllib.error.HTTPError as e:code=e.code;label=None
        except Exception:code=0;label=None
        return ((time.perf_counter()-begin)*1000,code,label)
    one() # excluded warmup
    start=time.perf_counter();deadline=start+seconds
    def worker():
        results=[]
        while time.perf_counter()<deadline:results.append(one())
        return results
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        results=[r for batch in ex.map(lambda _:worker(),range(concurrency)) for r in batch]
    elapsed=time.perf_counter()-start
    if not results:raise RuntimeError("No measurements")
    successes=sorted(r[0] for r in results if r[1]==200)
    def percentile(p):
        if not successes:return None
        q=(len(successes)-1)*p;i=int(q);j=min(i+1,len(successes)-1)
        return successes[i]+(q-i)*(successes[j]-successes[i])
    return {"timestamp_utc":datetime.now(timezone.utc).isoformat(),"replicas":replicas,"concurrency":concurrency,"duration_s":elapsed,"requests":len(results),"successes":len(successes),"errors":len(results)-len(successes),"error_rate":1-len(successes)/len(results),"throughput_rps":len(results)/elapsed,"successful_rps":len(successes)/elapsed,"mean_ms":statistics.mean(successes) if successes else None,"p50_ms":percentile(.5),"p95_ms":percentile(.95),"p99_ms":percentile(.99),"status_codes":dict(Counter(r[1] for r in results)),"versions":sorted(set(r[2] for r in results if r[2]))}


def main():
    """Interfaz de ejecución para evaluar el rendimiento de la API."""

    parser = argparse.ArgumentParser(
        description="Benchmark ZTF AstroClass API"
    )

    parser.add_argument("--url", required=True)
    parser.add_argument("--concurrency", type=int, required=True)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--replicas", type=int, required=True)

    args = parser.parse_args()

    if min(args.concurrency, args.seconds, args.replicas) < 1:
        parser.error("Concurrency, seconds and replicas must be positive")

    results = run(
        url=args.url,
        concurrency=args.concurrency,
        seconds=args.seconds,
        replicas=args.replicas
    )

    print(json.dumps(results))
