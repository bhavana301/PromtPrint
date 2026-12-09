"""Closed-loop HTTP load benchmark against a fresh local mock gateway only."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import httpx


def percentile(values, q):
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(q*len(values))-1)]


def summarize(rows, elapsed):
    status = Counter(str(r["status"]) for r in rows)
    accepted = [r for r in rows if r["status"]==200 and r["valid"]]
    rejected = [r for r in rows if r["status"]==503 and r["valid"]]
    def latency(rs):
        return {f"p{q}":percentile([r["ms"] for r in rs],q/100) for q in (50,95,99)}
    return {"requests":len(rows),"elapsed_s":elapsed,"status_counts":dict(status),
            "successes":len(accepted),"overload_rejections":len(rejected),
            "unexpected":len(rows)-len(accepted)-len(rejected),
            "attempts_per_s":len(rows)/elapsed,"successful_per_s":len(accepted)/elapsed,
            "success_latency_ms":latency(accepted),"rejection_latency_ms":latency(rejected)}


def call(client, prompt, org, expected):
    t=time.perf_counter()
    try:
        r=client.post("/v1/chat/completions",json={"model":"promptprint-auto",
             "messages":[{"role":"user","content":prompt}],"user":org})
        if r.status_code==503:
            valid=r.headers.get("Retry-After")=="2" and r.json().get("detail")=="Inference capacity reached"
        elif r.status_code==200:
            p=r.json()
            answer=p["choices"][0]["message"]["content"]
            meta=p["promptprint"]
            valid=meta["mock"] is True and isinstance(answer,str) and bool(answer)
            if expected=="zero":
                valid=valid and answer=="441" and p["usage"]["total_tokens"]==0
            elif expected=="cache":
                valid=valid and "Jane Austen" in answer and meta["route"]=="cache" and p["usage"]["total_tokens"]==0
            else:
                valid=valid and meta["route"] in ("nano","mini","full") and p["usage"]["total_tokens"]>0
        else:
            valid=False
        status=r.status_code
    except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
        status,valid="client_error",False
    return {"status":status,"valid":valid,"ms":(time.perf_counter()-t)*1000}


def batch(client, kind, concurrency, count, org):
    if not 1<=concurrency<=count:
        raise ValueError("Require 1 <= concurrency <= count")
    barrier=threading.Barrier(concurrency)
    def work(i):
        if i<concurrency:
            barrier.wait(timeout=10)
        prompt={"zero":"18% of 2450","cache":"Who wrote Pride and Prejudice?",
                "model":f"Explain a data workflow example {i}."}[kind]
        return call(client,prompt,org,kind)
    t=time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows=list(pool.map(work,range(count)))
    return summarize(rows,time.perf_counter()-t)


def run(capacity=4, count=48, levels=(1,4,16)):
    if not 1<=capacity<=32 or not levels or not all(1<=n<=min(count,64) for n in levels) or count>10000:
        raise ValueError("Invalid benchmark capacity, request count or concurrency")
    # Never target an existing server. Fresh DB, random token, explicit mock mode.
    with tempfile.TemporaryDirectory(prefix="promptprint-load-") as directory:
        db=Path(directory)/"load.db"
        token=secrets.token_urlsafe(32)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        env={**os.environ,"PROMPTPRINT_MOCK":"1","OPENAI_API_KEY":"",
             "PROMPTPRINT_ACCESS_TOKEN":token,"PROMPTPRINT_MAX_IN_FLIGHT":str(capacity),
             "PROMPTPRINT_SHADOW_POLICY":"","DB_PATH":str(db),"USE_LLM_CLASSIFIER":"false"}
        with open(Path(directory)/"server.log","w+") as log:
            proc=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1",
                 "--port",str(port),"--no-access-log","--no-proxy-headers"],cwd=Path(__file__).resolve().parent,
                 env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}",headers={"Authorization":f"Bearer {token}"},
                                  timeout=15.,trust_env=False,limits=httpx.Limits(max_connections=64,max_keepalive_connections=64)) as client:
                    for _ in range(100):
                        if proc.poll() is not None:
                            raise RuntimeError("Local server exited")
                        try:
                            r=client.get("/readyz",timeout=.2)
                            if r.status_code==200 and r.json()=={"status":"ready","mode":"mock"}:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(.1)
                    else:
                        raise RuntimeError("Local mock gateway not ready")
                    warm=call(client,"Who wrote Pride and Prejudice?","load-cache","model")
                    if warm["status"]!=200 or not warm["valid"]:
                        raise RuntimeError("Cache warm-up failed")
                    profiles=[]
                    for kind in ("zero","cache","model"):
                        for n in levels:
                            org="load-cache" if kind=="cache" else f"load-{kind}-{n}"
                            result=batch(client,kind,n,count,org)
                            profiles.append({"workload":kind,"concurrency":n,**result})
                    recovery=call(client,"18% of 2450","load-recovery","zero")
                    with sqlite3.connect(str(db)) as conn:
                        logged=conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
                    expected=2+sum(p["successes"] for p in profiles)
                    checks={"all_responses_valid":all(p["unexpected"]==0 for p in profiles),
                            "no_rejection_at_or_below_capacity":all(p["overload_rejections"]==0 for p in profiles if p["concurrency"]<=capacity),
                            "model_overload_observed":any(p["overload_rejections"]>0 for p in profiles if p["workload"]=="model" and p["concurrency"]>capacity) if any(n>capacity for n in levels) else None,
                            "recovered":recovery["status"]==200 and recovery["valid"],
                            "accounting_exact":logged==expected}
                    return {"mode":"mock","capacity":capacity,"requests_per_profile":count,"profiles":profiles,
                            "logged_requests":logged,"expected_logged_requests":expected,"checks":checks,
                            "passed":all(v is not False for v in checks.values())}
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capacity",type=int,default=4)
    p.add_argument("--requests",type=int,default=48)
    p.add_argument("--concurrency",type=int,nargs="+",default=[1,4,16])
    p.add_argument("--output",type=Path,default=Path("data/load-report.json"))
    a=p.parse_args()
    report=run(a.capacity,a.requests,a.concurrency)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
