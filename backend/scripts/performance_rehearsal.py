"""Run the WP-11 synthetic rehearsal against its dedicated local database."""

import argparse
import json
import math
import os
import re
import socket
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from time import perf_counter, sleep
from uuid import uuid4

import httpx

WORKSPACES = [f"0192f5c0-0000-7000-8000-00000000000{n}" for n in (2, 3)]
BACKEND = Path(__file__).resolve().parents[1]


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def workspace_headers(base):
    return {"X-Workspace-Id": base.rsplit("/", 1)[-1]}


def batch(client, base, label, count, key=None):
    return client.post(
        f"{base}/batch-mutations",
        headers={**workspace_headers(base), "Idempotency-Key": key or str(uuid4())},
        json={
            "operations": [
                {
                    "op": "create",
                    "collection": "projects",
                    "data": {
                        "title": f"{label}-{i}",
                        "startDate": "2026-01-01",
                        "targetDate": "2026-12-31",
                    },
                }
                for i in range(count)
            ]
        },
    )


def wait_for(client, path, status, timeout=30):
    started = perf_counter()
    while perf_counter() - started < timeout:
        try:
            if client.get(path, timeout=6).status_code == status:
                return round(perf_counter() - started, 3)
        except httpx.TransportError:
            pass
        sleep(0.25)
    raise RuntimeError(f"{path} did not return {status} within {timeout}s")


def exercise(url, scenario, seconds, run_id):
    finished = Event()
    pool = []

    def sample_pool():
        with httpx.Client(base_url=url, timeout=5, trust_env=False) as client:
            while not finished.is_set():
                try:
                    response = client.get("/operations/status")
                    response.raise_for_status()
                    metrics = response.json()["metrics"]
                    pool.append({k: v for k, v in metrics.items() if "database_pool" in k})
                except httpx.HTTPError as exc:
                    pool.append({"error": str(exc)})
                finished.wait(1)

    def worker(index):
        data = []
        workspace = f"/workspaces/{WORKSPACES[index % 2]}"
        with httpx.Client(base_url=url, timeout=5, trust_env=False) as client:
            sequence = 0
            while perf_counter() < deadline:
                started = perf_counter()
                write = scenario == "write" or (scenario == "mixed" and (index + sequence) % 5 == 0)
                try:
                    if write:
                        response = batch(
                            client, workspace, f"{run_id}-{scenario}-{index}-{sequence}", 5
                        )
                        valid = response.status_code == 200 and len(response.json()["results"]) == 5
                    else:
                        page = sequence % 4 + 1
                        response = client.get(
                            f"{workspace}/projects?page={page}&pageSize=25",
                            headers=workspace_headers(workspace),
                        )
                        valid = response.status_code == 200 and len(response.json()["items"]) == 25
                    result = "ok" if valid else str(response.status_code)
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    result = type(exc).__name__
                data.append(("batch" if write else "page", perf_counter() - started, result))
                sequence += 1
                if scenario == "mixed":
                    sleep(max(0, 0.25 - (perf_counter() - started)))
        return data

    monitor = Thread(target=sample_pool)
    started = perf_counter()
    deadline = started + seconds
    monitor.start()
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            rows = [row for worker_rows in executor.map(worker, range(8)) for row in worker_rows]
    finally:
        finished.set()
        monitor.join()
    elapsed = perf_counter() - started
    latency = sorted(row[1] for row in rows)
    errors = Counter(row[2] for row in rows if row[2] != "ok")
    return {
        "seconds": round(elapsed, 2),
        "requests": len(rows),
        "successful_requests_per_second": round((len(rows) - sum(errors.values())) / elapsed, 2),
        "successful_project_creates": 5 * sum(row[0] == "batch" and row[2] == "ok" for row in rows),
        "workload": Counter(row[0] for row in rows),
        "errors": errors,
        "error_rate_pct": round(100 * sum(errors.values()) / len(rows), 4),
        "latency_ms": {
            f"p{p}": round(1000 * latency[math.ceil(len(rows) * p / 100) - 1], 2)
            for p in (50, 95, 99)
        },
        "pool_samples": len(pool),
        "pool_sample_errors": sum("error" in sample for sample in pool),
        "pool_max": {
            key: max(sample.get(key, 0) for sample in pool)
            for key in sorted({key for sample in pool for key in sample if key != "error"})
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("output", type=Path)
    parser.add_argument("--soak-seconds", type=int, default=300)
    parser.add_argument("--recovery-only", action="store_true")
    args = parser.parse_args()
    if args.soak_seconds < 1:
        parser.error("soak duration must be positive")
    if not re.fullmatch(r"researchos-wp11-db-[a-z0-9-]+", args.container):
        parser.error("dedicated WP-11 container required")
    if (
        docker("inspect", "--format", '{{index .Config.Labels "researchos.test"}}', args.container)
        != "wp11"
    ):
        parser.error("dedicated WP-11 test label required")
    bindings = docker("inspect", "--format", "{{json .HostConfig.PortBindings}}", args.container)
    published_ports = json.loads(bindings).get("5432/tcp", [])
    if len(published_ports) != 1 or published_ports[0]["HostPort"] in ("", "0"):
        parser.error("publish PostgreSQL on a fixed loopback host port for restart recovery")
    db_endpoint = docker("port", args.container, "5432/tcp")
    if not re.fullmatch(r"127\.0\.0\.1:\d+", db_endpoint):
        parser.error("dedicated loopback database binding required")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        api_port = probe.getsockname()[1]

    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RESEARCHOS_")}
    settings = {
        "DATABASE_URL": f"postgresql+psycopg://wp11_runtime:wp11_runtime_fixture@{db_endpoint}/researchos_wp11_test",
        "DATABASE_REQUIRE_RUNTIME_ROLE": "true",
        "ENVIRONMENT": "development",
        "DEV_PRINCIPAL_ENABLED": "true",
        "DEV_IDENTITY_AUTOPROVISION": "false",
        "DEV_WORKSPACE_ID": WORKSPACES[0],
        "DEV_WORKSPACE_IDS": json.dumps(WORKSPACES),
        "OPERATIONS_ENABLED": "true",
        "RATE_LIMIT_ENABLED": "false",
        "DATABASE_POOL_SIZE": "4",
        "DATABASE_POOL_OVERFLOW": "4",
    }
    env.update({f"RESEARCHOS_{k}": v for k, v in settings.items()})
    url = f"http://127.0.0.1:{api_port}/api/v1"
    run_id = f"wp11-{uuid4().hex[:10]}"
    evidence = {"run_id": run_id, "phases": {}, "recovery": {}}
    started = perf_counter()

    def persist():
        args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    with args.output.with_suffix(".api.log").open("w", encoding="utf-8") as log:

        def start_api():
            return subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                    "--no-proxy-headers",
                    "--no-access-log",
                ],
                cwd=BACKEND,
                env=env,
                stdout=log,
                stderr=log,
            )

        def stop_api():
            process.terminate()
            process.wait(timeout=15)

        process = start_api()
        try:
            with httpx.Client(base_url=url, timeout=10, trust_env=False) as client:
                wait_for(client, "/readiness", 200)
                if not args.recovery_only:
                    for workspace in WORKSPACES:
                        for i in range(4):
                            response = batch(
                                client, f"/workspaces/{workspace}", f"{run_id}-seed-{i}", 25
                            )
                            response.raise_for_status()
                    evidence["seed_projects_per_workspace"] = 100
                    for scenario, seconds in (
                        ("read", 20),
                        ("write", 20),
                        ("mixed", args.soak_seconds),
                    ):
                        print(f"Starting {scenario} for {seconds}s", flush=True)
                        evidence["phases"][scenario] = exercise(url, scenario, seconds, run_id)
                        persist()
                recovery = evidence["recovery"]
                base = f"/workspaces/{WORKSPACES[0]}"
                key = str(uuid4())
                first = batch(client, base, f"{run_id}-recovery", 1, key)
                first.raise_for_status()
                # Model a caller losing the acknowledgement by retrieving it only on retry.
                stop_api()
                try:
                    client.get("/health", timeout=2).raise_for_status()
                except httpx.TransportError:
                    recovery["api_unreachable_after_stop"] = True
                else:
                    raise RuntimeError("API still responded after its process was stopped")
                process = start_api()
                recovery["api_ready_seconds_after_launch"] = wait_for(client, "/readiness", 200)
                replay = batch(client, base, f"{run_id}-recovery", 1, key)
                replay.raise_for_status()
                recovery["identical_replay_after_api_restart"] = first.json() == replay.json()
                docker("stop", "-t", "2", args.container)
                try:
                    recovery["db_outage_readiness_503_seconds"] = wait_for(
                        client, "/readiness", 503
                    )
                    recovery["liveness_during_db_outage"] = client.get("/health").status_code
                finally:
                    docker("start", args.container)
                recovery["db_ready_seconds_after_start"] = wait_for(client, "/readiness", 200)
                replay = batch(client, base, f"{run_id}-recovery", 1, key)
                replay.raise_for_status()
                recovery["identical_replay_after_db_restart"] = first.json() == replay.json()
                read = client.get(
                    f"{base}/projects",
                    params={"search": f"{run_id}-recovery"},
                    headers=workspace_headers(base),
                )
                read.raise_for_status()
                recovery["persisted_matching_projects"] = len(read.json()["items"])
                recovery["fresh_write_after_db_restart"] = batch(
                    client, base, f"{run_id}-fresh", 1
                ).status_code
                assert recovery["identical_replay_after_api_restart"]
                assert recovery["identical_replay_after_db_restart"]
                assert recovery["persisted_matching_projects"] == 1
                assert (
                    recovery["fresh_write_after_db_restart"]
                    == recovery["liveness_during_db_outage"]
                    == 200
                )
        finally:
            evidence["total_seconds"] = round(perf_counter() - started, 2)
            persist()
            if process.poll() is None:
                stop_api()


if __name__ == "__main__":
    main()
