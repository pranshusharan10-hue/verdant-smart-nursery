"""Host orchestrator for Phase 5 isolated benchmarks (tiers, dashboard, soak, irrigation)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from uuid import uuid4

PROJECT = os.getenv("BENCH_PROJECT", "verdant-bench")
ENV_FILE = os.getenv("BENCH_ENV_FILE", "bench/bench.env")
COMPOSE_FILE = os.getenv("BENCH_COMPOSE_FILE", "compose.yaml")
API_URL = os.getenv("BENCH_API_URL", "http://127.0.0.1:38000")
WEB_URL = os.getenv("BENCH_WEB_URL", "http://127.0.0.1:35173")
ARTIFACTS = Path("bench/artifacts")
MEM_LIMIT_MIB = 5200.0  # Safety ceiling (~70% of 7.46 GiB VM RAM)
MAX_DRAIN_S = 30.0
MAX_LOSS_PCT = 5.0


def assert_isolated() -> None:
    if PROJECT == "smart-nursery":
        raise RuntimeError("Refusing to benchmark against user's smart-nursery project")


def run_cmd(cmd: list[str], *, check: bool = True) -> str:
    proc = subprocess.run(cmd, check=check, capture_output=True, text=True)
    return proc.stdout.strip()


def compose_cmd(*args: str, check: bool = True) -> str:
    assert_isolated()
    return run_cmd(["docker", "compose", "-p", PROJECT, "--env-file", ENV_FILE, "-f", COMPOSE_FILE, *args], check=check)


def psql(sql: str) -> str:
    return compose_cmd("exec", "-T", "db", "psql", "-U", "nursery", "-d", "nursery", "-t", "-A", "-c", sql)


def get_json(url: str, timeout: float = 10.0) -> tuple[int, dict, float]:
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return resp.status, data, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            data = {"raw": body[:200]}
        return exc.code, data, (time.perf_counter() - t0) * 1000.0


def parse_mem_mib(text: str) -> float:
    part = text.split("/")[0].strip()
    for suffix, mult in (("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1.0 / 1024.0), ("B", 1.0 / (1024.0 * 1024.0))):
        if part.endswith(suffix):
            try:
                return float(part[:-len(suffix)].strip()) * mult
            except ValueError:
                return 0.0
    return 0.0


def sample_docker_stats() -> dict[str, dict[str, float]]:
    out = run_cmd(["docker", "stats", "--no-stream", "--format", "{{json .}}"], check=False)
    stats: dict[str, dict[str, float]] = {}
    prefix = f"{PROJECT}-"
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = str(row.get("Name", ""))
        if not name.startswith(prefix):
            continue
        svc = name[len(prefix):].rsplit("-", 1)[0]
        cpu_str = str(row.get("CPUPerc", "0%")).replace("%", "").strip()
        try:
            cpu = float(cpu_str)
        except ValueError:
            cpu = 0.0
        mem_mib = parse_mem_mib(str(row.get("MemUsage", "0MiB")))
        stats[svc] = {"cpu_pct": round(cpu, 2), "mem_mib": round(mem_mib, 2)}
    return stats


def percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def run_load_tier(devices: int, duration_s: float, connections: int, *, label: str) -> dict[str, object]:
    boot_id = str(uuid4())
    _, h_before, _ = get_json(f"{API_URL}/health")
    c_before = h_before.get("counters", {})

    samples: list[dict[str, object]] = []
    stop_sample = threading.Event()
    max_queue = 0
    max_total_mem = 0.0

    def sampler():
        nonlocal max_queue, max_total_mem
        while not stop_sample.is_set():
            dstats = sample_docker_stats()
            tot_mem = sum(v["mem_mib"] for v in dstats.values())
            max_total_mem = max(max_total_mem, tot_mem)
            try:
                _, h_now, h_ms = get_json(f"{API_URL}/health", timeout=5.0)
                q = int(h_now.get("queue_depth", 0))
                max_queue = max(max_queue, q)
                api_ok = True
            except Exception:
                h_now = {}
                h_ms = -1.0
                q = -1
                api_ok = False
            try:
                db_conns = int(psql("SELECT COUNT(*) FROM pg_stat_activity WHERE datname='nursery';"))
                db_bytes = int(psql("SELECT pg_total_relation_size('telemetry');"))
            except Exception:
                db_conns = -1
                db_bytes = -1
            samples.append({
                "t": datetime.now(timezone.utc).isoformat(),
                "api_ok": api_ok,
                "health_ms": round(h_ms, 2),
                "queue_depth": q,
                "total_mem_mib": round(tot_mem, 2),
                "db_conns": db_conns,
                "db_bytes": db_bytes,
                "services": dstats,
            })
            stop_sample.wait(2.0 if duration_s <= 120 else 15.0)

    st_thread = threading.Thread(target=sampler, daemon=True)
    st_thread.start()

    gen_raw = ""
    try:
        gen_raw = run_cmd([
            "docker", "run", "--rm",
            "--network", f"{PROJECT}_default",
            "-v", f"{Path('bench').resolve()}:/bench:ro",
            f"{PROJECT}-simulator",
            "python", "/bench/load_gen.py",
            "--host", "broker",
            "--devices", str(devices),
            "--connections", str(connections),
            "--duration", str(duration_s),
            "--interval", "2.0",
            "--boot-id", boot_id,
        ])
    finally:
        # Measure drain time: wait until queue_depth==0 and committed stable for 2s.
        drain_start = time.monotonic()
        last_cnt = -1
        stable_since: float | None = None
        while time.monotonic() - drain_start < 60.0:
            try:
                cnt = int(psql(f"SELECT COUNT(*) FROM telemetry WHERE boot_id='{boot_id}';"))
                _, h_now, _ = get_json(f"{API_URL}/health", timeout=5.0)
                q = int(h_now.get("queue_depth", 0))
            except Exception:
                cnt, q = -1, -1
            if q == 0 and cnt >= 0 and cnt == last_cnt:
                if stable_since is None:
                    stable_since = time.monotonic()
                elif time.monotonic() - stable_since >= 2.0:
                    break
            else:
                stable_since = None
                last_cnt = cnt
            time.sleep(0.5)
        drain_time_s = round(max(0.0, time.monotonic() - drain_start - (2.0 if stable_since else 0.0)), 2)
        stop_sample.set()
        st_thread.join(timeout=5.0)

    gen = json.loads(gen_raw.splitlines()[-1]) if gen_raw else {}
    _, h_after, _ = get_json(f"{API_URL}/health")
    c_after = h_after.get("counters", {})

    sql_stats = psql(
        f"""
        SELECT json_build_object(
            'committed', COUNT(*),
            'unique_events', COUNT(DISTINCT (device_id, boot_id, seq)),
            'ingest_p50', ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (received_at - recorded_at)) * 1000)::numeric, 2),
            'ingest_p95', ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (received_at - recorded_at)) * 1000)::numeric, 2),
            'ingest_p99', ROUND(PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (received_at - recorded_at)) * 1000)::numeric, 2),
            'ingest_max', ROUND(MAX(EXTRACT(EPOCH FROM (received_at - recorded_at)) * 1000)::numeric, 2),
            'e2e_p50', ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (COALESCE(persisted_at, received_at) - recorded_at)) * 1000)::numeric, 2),
            'e2e_p95', ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (COALESCE(persisted_at, received_at) - recorded_at)) * 1000)::numeric, 2),
            'e2e_p99', ROUND(PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (COALESCE(persisted_at, received_at) - recorded_at)) * 1000)::numeric, 2),
            'e2e_max', ROUND(MAX(EXTRACT(EPOCH FROM (COALESCE(persisted_at, received_at) - recorded_at)) * 1000)::numeric, 2),
            'db_bytes', pg_total_relation_size('telemetry')
        )
        FROM telemetry
        WHERE boot_id='{boot_id}';
        """
    )
    dbm = json.loads(sql_stats)
    expected = int(gen.get("expected_messages", devices * int(round(duration_s / 2.0))))
    committed = int(dbm.get("committed") or 0)
    unique_events = int(dbm.get("unique_events") or 0)
    missing = max(0, expected - unique_events)
    loss_pct = round((missing / expected) * 100.0, 2) if expected > 0 else 0.0
    total_time = max(0.1, float(gen.get("publish_elapsed_s", duration_s)) + drain_time_s)

    deltas = {
        k: int(c_after.get(k, 0)) - int(c_before.get(k, 0))
        for k in (
            "received",
            "inserted",
            "duplicates",
            "rejected",
            "dropped_full",
            "dropped_full_bench",
            "dropped_full_normal",
            "db_errors",
            "batches_committed",
        )
    }
    post_commit_lat = h_after.get("commit_latency_ms")

    peak_cpu = {}
    peak_mem = {}
    for svc in ("api", "db", "broker", "simulator", "web"):
        cpus = [s["services"][svc]["cpu_pct"] for s in samples if svc in s["services"]]
        mems = [s["services"][svc]["mem_mib"] for s in samples if svc in s["services"]]
        if cpus:
            peak_cpu[svc] = round(max(cpus), 2)
            peak_mem[svc] = round(max(mems), 2)

    degraded_reasons = []
    if deltas["dropped_full"] > 0:
        degraded_reasons.append(f"dropped_full={deltas['dropped_full']}")
    if deltas["db_errors"] > 0:
        degraded_reasons.append(f"db_errors={deltas['db_errors']}")
    if loss_pct > MAX_LOSS_PCT:
        degraded_reasons.append(f"loss_pct={loss_pct}%")
    if drain_time_s > MAX_DRAIN_S:
        degraded_reasons.append(f"drain_time_s={drain_time_s}s")
    if max_total_mem > MEM_LIMIT_MIB:
        degraded_reasons.append(f"total_mem_mib={round(max_total_mem, 1)}")
    if not h_after.get("status") == "ok":
        degraded_reasons.append("api_unhealthy_after")

    result = {
        "label": label,
        "boot_id": boot_id,
        "logical_devices": devices,
        "mqtt_connections": gen.get("mqtt_connections_connected", connections),
        "duration_s": duration_s,
        "publish_elapsed_s": gen.get("publish_elapsed_s"),
        "offered_rate_mps": gen.get("offered_rate_mps"),
        "achieved_rate_mps": round(unique_events / total_time, 2),
        "expected_messages": expected,
        "sent_messages": gen.get("sent_messages"),
        "acked_messages": gen.get("acked_messages"),
        "queue_errors": gen.get("queue_errors"),
        "committed_messages": committed,
        "unique_event_ids": unique_events,
        "missing_messages": missing,
        "loss_pct": loss_pct,
        "duplicate_messages": committed - unique_events,
        "counter_deltas": deltas,
        "drain_time_s": drain_time_s,
        "max_queue_depth": max_queue,
        "end_queue_depth": h_after.get("queue_depth"),
        "ingest_latency_ms": {
            "p50": dbm.get("ingest_p50"),
            "p95": dbm.get("ingest_p95"),
            "p99": dbm.get("ingest_p99"),
            "max": dbm.get("ingest_max"),
        },
        "e2e_latency_ms": {
            "p50": dbm.get("e2e_p50"),
            "p95": dbm.get("e2e_p95"),
            "p99": dbm.get("e2e_p99"),
            "max": dbm.get("e2e_max"),
        },
        "post_commit_latency_ms": post_commit_lat,
        "reconciliation": {
            "missing_bench_messages": missing,
            "dropped_full_bench": deltas.get("dropped_full_bench", 0),
            "dropped_full_normal": deltas.get("dropped_full_normal", 0),
            "dropped_full_global": deltas.get("dropped_full", 0),
            "unexplained_bench_loss": missing - deltas.get("dropped_full_bench", 0),
        },
        "peak_cpu_pct": peak_cpu,
        "peak_mem_mib": peak_mem,
        "max_total_mem_mib": round(max_total_mem, 2),
        "db_table_bytes": dbm.get("db_bytes"),
        "sustainable": len(degraded_reasons) == 0,
        "degraded_reasons": degraded_reasons,
        "samples": samples if duration_s > 120 else samples[::3],
    }
    return result


def run_tiers() -> dict[str, object]:
    tiers = [10, 100, 250, 500, 1000]
    results = []
    last_sustainable = None
    first_degraded = None
    for n in tiers:
        conns = min(n, 10)
        print(f"[BENCH] Running tier: {n} logical devices ({conns} MQTT conns), 60s...")
        res = run_load_tier(n, 60.0, conns, label=f"tier-{n}")
        results.append(res)
        print(
            f"  -> expected={res['expected_messages']} unique={res['unique_event_ids']} "
            f"missing={res['missing_messages']} drain={res['drain_time_s']}s "
            f"e2e_p95={res['e2e_latency_ms']['p95']}ms maxQ={res['max_queue_depth']} "
            f"sustainable={res['sustainable']} reasons={res['degraded_reasons']}"
        )
        if res["sustainable"]:
            last_sustainable = n
        else:
            first_degraded = n
            print(f"[BENCH] Stopping escalation at degraded tier {n}: {res['degraded_reasons']}")
            break
    out = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "last_sustainable_tier": last_sustainable,
        "first_degraded_tier": first_degraded,
        "tiers": results,
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    prefix = os.getenv("BENCH_PREFIX", "")
    (ARTIFACTS / f"{prefix}tiers.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def run_dashboard() -> dict[str, object]:
    endpoints = [
        "/health",
        "/api/zones",
        "/api/zones/tomato/history?limit=120",
        "/api/alerts?limit=100",
        "/api/analytics/irrigation?ticks=288",
    ]

    def probe_once(base: str) -> list[dict[str, object]]:
        rows = []
        for ep in endpoints:
            code, _, ms = get_json(base + ep, timeout=15.0)
            rows.append({"endpoint": ep, "status": code, "ms": round(ms, 2)})
        return rows

    baseline_api = probe_once(API_URL)
    concurrency_results = []
    for base_label, base in (("api_direct", API_URL), ("web_proxy", WEB_URL)):
        for c in (1, 5, 10, 20):
            latencies: dict[str, list[float]] = {ep: [] for ep in endpoints}
            errors = 0
            total = 0
            t0 = time.perf_counter()

            def worker(idx: int) -> None:
                nonlocal errors, total
                for round_i in range(4):
                    ep = endpoints[(idx + round_i) % len(endpoints)]
                    try:
                        code, _, ms = get_json(base + ep, timeout=20.0)
                        total += 1
                        if code >= 400:
                            errors += 1
                        else:
                            latencies[ep].append(ms)
                    except Exception:
                        total += 1
                        errors += 1

            with ThreadPoolExecutor(max_workers=c) as ex:
                list(ex.map(worker, range(c)))
            elapsed = time.perf_counter() - t0
            all_ms = [v for vals in latencies.values() for v in vals]
            concurrency_results.append({
                "target": base_label,
                "concurrency": c,
                "requests": total,
                "errors": errors,
                "rps": round(total / elapsed, 2),
                "p50_ms": percentile(all_ms, 50),
                "p95_ms": percentile(all_ms, 95),
                "p99_ms": percentile(all_ms, 99),
                "by_endpoint_p95": {ep: percentile(vals, 95) for ep, vals in latencies.items()},
            })

    # QA-A-005 WebSocket reconnect storm & leak investigation (runs inside api container)
    ws_script = (
        "import asyncio, json, websockets\n"
        "async def one(i):\n"
        "  for r in range(5):\n"
        "    async with websockets.connect('ws://127.0.0.1:8000/ws') as ws:\n"
        "      m = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))\n"
        "      assert m['type'] == 'snapshot'\n"
        "      await ws.close()\n"
        "async def main():\n"
        "  await asyncio.gather(*(one(i) for i in range(10)))\n"
        "asyncio.run(main())\n"
    )
    _, h_pre_ws, _ = get_json(f"{API_URL}/health")
    t_ws0 = time.perf_counter()
    compose_cmd("exec", "-T", "api", "python", "-c", ws_script)
    ws_storm_s = round(time.perf_counter() - t_ws0, 2)
    ws_after = {}
    for wait_s in (0, 1, 3, 5, 10):
        if wait_s > 0:
            time.sleep(wait_s if wait_s == 1 else (wait_s - prev_w))
        prev_w = wait_s
        _, h_w, _ = get_json(f"{API_URL}/health")
        ws_after[f"+{wait_s}s"] = h_w.get("ws_clients")

    recovery_api = probe_once(API_URL)
    out = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "baseline_api": baseline_api,
        "concurrency": concurrency_results,
        "ws_reconnect_storm": {
            "clients": 10,
            "reconnects_per_client": 5,
            "total_sessions": 50,
            "duration_s": ws_storm_s,
            "ws_clients_before": h_pre_ws.get("ws_clients"),
            "ws_clients_after": ws_after,
            "persistent_leak_detected": (ws_after.get("+10s", 0) or 0) > (h_pre_ws.get("ws_clients", 0) or 0),
        },
        "recovery_api": recovery_api,
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    prefix = os.getenv("BENCH_PREFIX", "")
    (ARTIFACTS / f"{prefix}dashboard.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def run_soak(devices: int, duration_s: float) -> dict[str, object]:
    conns = min(devices, 10)
    print(f"[BENCH] Running {duration_s}s soak at {devices} logical devices ({conns} MQTT conns)...")
    res = run_load_tier(devices, duration_s, conns, label=f"soak-{devices}")
    # Compute early vs late resource growth cleanly from samples
    samples = res.get("samples", [])
    if len(samples) >= 4:
        mid = len(samples) // 2
        early = samples[:max(2, len(samples) // 4)]
        late = samples[-max(2, len(samples) // 4):]
        res["growth"] = {
            "early_avg_mem_mib": round(sum(s["total_mem_mib"] for s in early) / len(early), 2),
            "late_avg_mem_mib": round(sum(s["total_mem_mib"] for s in late) / len(late), 2),
            "mem_delta_mib": round(
                sum(s["total_mem_mib"] for s in late) / len(late)
                - sum(s["total_mem_mib"] for s in early) / len(early),
                2,
            ),
            "early_avg_db_conns": round(sum(s["db_conns"] for s in early if s["db_conns"] >= 0) / max(1, len(early)), 2),
            "late_avg_db_conns": round(sum(s["db_conns"] for s in late if s["db_conns"] >= 0) / max(1, len(late)), 2),
            "early_max_queue": max(s["queue_depth"] for s in early),
            "late_max_queue": max(s["queue_depth"] for s in late),
            "db_size_start_bytes": samples[0]["db_bytes"],
            "db_size_end_bytes": samples[-1]["db_bytes"],
            "samples_count": len(samples),
            "midpoint_mem_mib": samples[mid]["total_mem_mib"],
        }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    prefix = os.getenv("BENCH_PREFIX", "")
    (ARTIFACTS / f"{prefix}soak.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


def run_irrigation() -> dict[str, object]:
    scenarios = [
        ("dry_2d_12x2", "ticks=288&flow_l_per_tick=0.25&rain_probability=0.0&schedule_period_ticks=12&schedule_run_ticks=2"),
        ("rain10_2d_12x2", "ticks=288&flow_l_per_tick=0.25&rain_probability=0.1&schedule_period_ticks=12&schedule_run_ticks=2"),
        ("dry_2d_24x3", "ticks=288&flow_l_per_tick=0.25&rain_probability=0.0&schedule_period_ticks=24&schedule_run_ticks=3"),
    ]
    out = {"captured_at": datetime.now(timezone.utc).isoformat(), "scenarios": {}}
    for name, qs in scenarios:
        code, body, _ = get_json(f"{API_URL}/api/analytics/irrigation?{qs}")
        assert code == 200, (name, code, body)
        out["scenarios"][name] = body
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "irrigation.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("all", "tiers", "dashboard", "soak", "irrigation"), default="all")
    ap.add_argument("--soak-seconds", type=float, default=600.0)
    ap.add_argument("--soak-devices", type=int, default=0)
    args = ap.parse_args()

    soak_dev = args.soak_devices
    if args.mode in ("all", "tiers"):
        tiers_res = run_tiers()
        if soak_dev <= 0:
            last_s = tiers_res.get("last_sustainable_tier")
            soak_dev = int(last_s) if last_s else 10
    if args.mode in ("all", "dashboard"):
        print("[BENCH] Running dashboard concurrency & WS storm tests...")
        run_dashboard()
    if args.mode in ("all", "irrigation"):
        print("[BENCH] Running irrigation baseline comparisons...")
        run_irrigation()
    if args.mode in ("all", "soak"):
        run_soak(soak_dev if soak_dev > 0 else 100, args.soak_seconds)
    print("[BENCH] Complete. Results written to bench/artifacts/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
