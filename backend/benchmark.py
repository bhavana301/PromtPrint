"""Compare always-largest with PromptPrint on the checked-in workload.

Scoring uses text/JSON checks and, in live mode, a comparative judge for
open-ended items. Code samples and mock judge items are reported as unscored.
"""
import json
import os
import re
import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import gateway
import impact
import llm
from config import DB_PATH, MOCK, MODELS, JUDGE_MODEL_TIER

HERE = os.path.dirname(__file__)
RESULTS = os.path.abspath(DB_PATH) + ".benchmark-v2.json"
STATE = {"running": False, "done": 0, "total": 0, "error": None, "started": None}
_lock = threading.Lock()


# ---------------------------------------------------------------- scoring
def _judge(prompt, reference, candidate):
    msg = [
        {"role": "system", "content": "You are a strict evaluator. Compare CANDIDATE to REFERENCE for the PROMPT. "
                                      "Score 1.0 if CANDIDATE is as correct and useful as REFERENCE (length alone does not matter), "
                                      "0.5 if somewhat worse, 0.0 if clearly worse or wrong. Reply only JSON: {\"score\": <number>}"},
        {"role": "user", "content": f"PROMPT:\n{prompt}\n\nREFERENCE:\n{reference}\n\nCANDIDATE:\n{candidate}"},
    ]
    r = llm.chat(JUDGE_MODEL_TIER, msg, effort="low")
    c = impact.tier_cost(JUDGE_MODEL_TIER, r["prompt_tokens"], r["completion_tokens"])
    try:
        value = json.loads(r["text"])["score"]
    except (ValueError, TypeError, KeyError):
        return None, c
    return (value if type(value) in (int, float) and value in (0, 0.5, 1) else None), c


def score(item, text):
    chk = item["check"]
    t = chk["type"]
    if t == "contains":
        norm = re.sub(r"[*_`]+", "", text).replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').lower()
        return 1.0 if any(a.lower() in norm for a in chk["any"]) else 0.0
    if t == "json":
        from quality import _extract_json
        try:
            blob = json.dumps(_extract_json(text))
        except Exception:
            return 0.0
        return 1.0 if all(s.lower() in blob.lower() for s in chk["contains"]) else 0.5
    return None


# ---------------------------------------------------------------- run
def _one(item, run_org):
    msgs = [{"role": "user", "content": item["prompt"]}]
    base = gateway.baseline(msgs)
    pp = gateway.handle(msgs, org=run_org, log=False)
    res = {
        "id": item["id"], "category": item["category"], "prompt": item["prompt"],
        "route": "cache" if pp["source"].startswith("cache") else pp["tier"],
        "escalated": bool(pp["escalated"]),
        "base_cost": base["cost"], "pp_cost": pp["total_cost"],
        "base_latency_ms": base["latency_ms"], "pp_latency_ms": pp["latency_ms"],
        "base_energy_wh": base["energy_wh"], "pp_energy_wh": pp["energy_wh"],
        "base_generations": 1, "pp_generations": pp["generations"],
        "base_answer": base["text"], "pp_answer": pp["answer"],
    }
    sb, sp = score(item, base["text"]), score(item, pp["answer"])
    judge_cost = 0.0
    if item["check"]["type"] == "judge" and not MOCK:
        sp, judge_cost = _judge(item["prompt"], base["text"], pp["answer"])
        sb = 1.0 if sp is not None else None
    res.update({"base_score": sb, "pp_score": sp, "judge_cost": judge_cost,
                "scoring": item["check"]["type"]})
    with _lock:
        STATE["done"] += 1
    return res


# A smaller, still-representative set for rate-limited free tiers (BENCH_SET=quick).
QUICK_IDS = ["z1", "z2", "z3", "sp1", "sp2", "f1", "f3", "f5", "m1", "m4", "m5", "x1", "x4", "w1", "w2", "s1",
             "c1", "c4", "r1", "r4", "p1", "p2", "p3", "p6", "p7"]


def _one_safe(item, run_org, delay):
    """One prompt; a failure (e.g. persistent 429) skips that prompt instead of killing the run."""
    try:
        return _one(item, run_org)
    except Exception as e:
        with _lock:
            STATE["done"] += 1
            STATE["skipped"] = STATE.get("skipped", 0) + 1
            STATE["last_skip"] = f"{item['id']}: {type(e).__name__}"
        return None
    finally:
        if delay:
            time.sleep(delay)


def status():
    with _lock:
        return dict(STATE)


_run_lock = threading.Lock()


def start():
    if not _run_lock.acquire(blocking=False):
        return False

    def worker():
        try:
            _run()
        except Exception:
            pass  # The status endpoint reports the failure without provider details.
        finally:
            _run_lock.release()

    with _lock:
        STATE.update(running=True, done=0, total=0, error=None)
    try:
        threading.Thread(target=worker, daemon=True).start()
    except Exception:
        with _lock:
            STATE.update(running=False, error="Could not start benchmark")
        _run_lock.release()
        raise
    return True


def run(workers: int = int(os.getenv("BENCH_WORKERS", "2"))) -> dict:
    with _run_lock:
        return _run(workers)


def _run(workers: int = int(os.getenv("BENCH_WORKERS", "2"))) -> dict:
    try:
        return _run_workload(workers)
    except Exception:
        with _lock:
            STATE["error"] = "Benchmark failed. Check provider and workload configuration."
        raise
    finally:
        with _lock:
            STATE["running"] = False


def _run_workload(workers: int) -> dict:
    with open(os.path.join(HERE, "prompts.json")) as file:
        items = json.load(file)
    if os.getenv("BENCH_SET", "full").lower() == "quick":
        items = [i for i in items if i["id"] in QUICK_IDS]
    delay = float(os.getenv("BENCH_DELAY", "0"))
    run_org = f"bench-{uuid.uuid4().hex}"
    with _lock:
        STATE.update(running=True, done=0, total=len(items), error=None, started=time.time(),
                     skipped=0, last_skip=None)
    results = []
    for phase in (1, 2):  # phase 2 = repeats, so the cache has something to reuse
        batch = [i for i in items if i.get("phase", 1) == phase]
        with ThreadPoolExecutor(workers) as ex:
            results += [r for r in ex.map(lambda it: _one_safe(it, run_org, delay), batch) if r]
    if not results:
        raise RuntimeError("every prompt failed (rate limit?). Free tiers have per-minute and per-day caps: "
                           "wait a minute, set BENCH_SET=quick and BENCH_DELAY=5, or use a paid key.")
    summary = summarize(results)
    summary["skipped"] = STATE.get("skipped", 0)
    out = {"run_id": run_org, "mock": MOCK, "models": MODELS, "finished": time.time(),
           "summary": summary, "results": results}
    temp = RESULTS + ".tmp"
    with open(temp, "w") as file:
        json.dump(out, file, indent=1)
    os.replace(temp, RESULTS)
    return out


def quality_summary(rows):
    scored = [r for r in rows if r["base_score"] is not None and r["pp_score"] is not None]
    n = len(scored)
    bq = sum(r["base_score"] for r in scored)
    pq = sum(r["pp_score"] for r in scored)
    vb = sum(r["base_score"] == 1.0 for r in scored)
    vp = sum(r["pp_score"] == 1.0 for r in scored)
    be = sum(r["base_energy_wh"] for r in scored)
    pe = sum(r["pp_energy_wh"] for r in scored)
    return {
        "scored": n, "unscored": len(rows) - n,
        "quality_baseline_pct": bq / n * 100 if n else None,
        "quality_promptprint_pct": pq / n * 100 if n else None,
        "quality_retained_pct": pq / bq * 100 if bq else None,
        "validated_baseline": vb, "validated_promptprint": vp,
        "eva_baseline_wh": be / vb if vb else None,
        "eva_promptprint_wh": pe / vp if vp else None,
        "eva_reduction_pct": (1 - (pe / vp) / (be / vb)) * 100 if vb and vp and be else None,
    }


def summarize(results):
    n = len(results)
    bc = sum(r["base_cost"] for r in results)
    pc = sum(r["pp_cost"] for r in results)
    be = sum(r["base_energy_wh"] for r in results)
    pe = sum(r["pp_energy_wh"] for r in results)
    quality_metrics = quality_summary(results)
    bg = sum(r["base_generations"] for r in results)
    pg = sum(r["pp_generations"] for r in results)
    mix = {}
    for r in results:
        mix[r["route"]] = mix.get(r["route"], 0) + 1
    cats = {}
    for r in results:
        c = cats.setdefault(r["category"], {"n": 0, "base_cost": 0, "pp_cost": 0, "routes": {}})
        c["n"] += 1; c["base_cost"] += r["base_cost"]; c["pp_cost"] += r["pp_cost"]
        c["routes"][r["route"]] = c["routes"].get(r["route"], 0) + 1
    s = {
        "n": n,
        "cost_baseline": bc, "cost_promptprint": pc,
        "cost_reduction_pct": (1 - pc / bc) * 100 if bc else 0,
        "energy_reduction_pct": (1 - pe / be) * 100 if be else 0,
        "energy_saved_wh": be - pe,
        "generations_baseline": bg, "generations_promptprint": pg,
        "generations_avoided": bg - pg,
        **quality_metrics,
        "median_latency_baseline_ms": statistics.median(r["base_latency_ms"] for r in results),
        "median_latency_promptprint_ms": statistics.median(r["pp_latency_ms"] for r in results),
        "escalations": sum(r["escalated"] for r in results),
        "zero_llm": sum(1 for r in results if r["route"] == "local"),
        "judge_cost": sum(r["judge_cost"] for r in results),
        "mix": mix, "by_category": cats,
    }
    s["split"] = split(results)
    s["headline"] = (f"Completed {n} benchmark requests. "
                     f"Estimated energy change: {-s['energy_reduction_pct']:+.1f}%. "
                     f"Paired quality scores available for {s['scored']} requests.")
    return s


HARD_CATEGORIES = {"complex"}  # fixed before any run: the design/reasoning set that SHOULD use the large model


def split(results):
    """Routine vs hard, by the dataset's own category labels (decided up front, not by outcome)."""
    out = {}
    for name, rows in (("routine", [r for r in results if r["category"] not in HARD_CATEGORIES]),
                       ("hard", [r for r in results if r["category"] in HARD_CATEGORIES])):
        if not rows:
            continue
        bc, pc = sum(r["base_cost"] for r in rows), sum(r["pp_cost"] for r in rows)
        be, pe = sum(r["base_energy_wh"] for r in rows), sum(r["pp_energy_wh"] for r in rows)
        out[name] = {
            "n": len(rows), "cost_baseline": bc, "cost_promptprint": pc,
            "cost_reduction_pct": (1 - pc / bc) * 100 if bc else 0,
            "energy_reduction_pct": (1 - pe / be) * 100 if be else 0,
            **quality_summary(rows),
            "share_of_baseline_cost_pct": 0.0,
            "generations_avoided": sum(r["base_generations"] - r["pp_generations"] for r in rows),
        }
    total = sum(v["cost_baseline"] for v in out.values()) or 1
    for v in out.values():
        v["share_of_baseline_cost_pct"] = v["cost_baseline"] / total * 100
    return out


def latest():
    if not os.path.exists(RESULTS):
        return None
    with open(RESULTS) as file:
        return json.load(file)


if __name__ == "__main__":
    out = run()
    s = out["summary"]
    print(s["headline"])
    print(json.dumps({k: v for k, v in s.items() if k not in ("by_category",)}, indent=1))
