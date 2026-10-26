"""
Automated k6 Load Test Runner and Benchmark Analyzer for AnalyticsGuard gRPC Service.
Executes discrete concurrency tiers (1, 3, 5, 10, 15, 25 VUs) and aggregates performance metrics.
"""

import os
import sys
import json
import subprocess
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
K6_SCRIPT = BASE_DIR / "k6_guard_load_test.js"
REPORT_OUTPUT = BASE_DIR / "benchmark_report_data.json"

TIERS = [
    {"vus": 1, "duration": "20s", "desc": "Baseline Single-VU"},
    {"vus": 3, "duration": "20s", "desc": "Light Concurrency (3 VUs)"},
    {"vus": 5, "duration": "20s", "desc": "Normal Workload (5 VUs)"},
    {"vus": 10, "duration": "25s", "desc": "Peak Operational Load (10 VUs)"},
    {"vus": 15, "duration": "25s", "desc": "High Saturation (15 VUs)"},
    {"vus": 25, "duration": "30s", "desc": "Extreme Stress (25 VUs)"},
]

def run_tier(vus: int, duration: str, summary_file: Path) -> bool:
    grpc_host = os.environ.get("GRPC_HOST", "localhost:50050")
    cmd = [
        "k6", "run",
        "--insecure-skip-tls-verify",
        "--env", "PROFILE=fixed",
        "--env", f"GRPC_HOST={grpc_host}",
        "--env", f"VUS={vus}",
        "--env", f"DURATION={duration}",
        f"--summary-export={summary_file}",
        str(K6_SCRIPT)
    ]
    print(f"\n[RUNNING] Concurrency Tier: {vus} VUs for {duration} ...")
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False
        )
        if summary_file.exists():
            print(f"[COMPLETED] Tier {vus} VUs finished. Summary saved to {summary_file.name}")
            return True
        else:
            print(f"[WARNING] Summary file not found for Tier {vus}. Return code: {proc.returncode}")
            print(proc.stderr[:500])
            return False
    except Exception as e:
        print(f"[ERROR] Failed to run k6 for tier {vus}: {e}")
        return False

def parse_summary(summary_file: Path, tier_info: dict) -> dict:
    with open(summary_file, "r") as f:
        data = json.load(f)
    
    metrics = data.get("metrics", {})
    
    def get_trend(name):
        t = metrics.get(name, {})
        return {
            "avg": round(t.get("avg", 0), 2),
            "min": round(t.get("min", 0), 2),
            "med": round(t.get("med", 0), 2),
            "p90": round(t.get("p(90)", 0), 2),
            "p95": round(t.get("p(95)", 0), 2),
            "p99": round(t.get("p(99)", 0), 2),
            "max": round(t.get("max", 0), 2),
        }
    
    iterations = metrics.get("iterations", {})
    success_rate = metrics.get("scan_success_rate", {})
    threat_blocked = metrics.get("threats_blocked_rate", {})
    errors = metrics.get("grpc_error_count", {})
    
    return {
        "vus": tier_info["vus"],
        "duration": tier_info["duration"],
        "label": tier_info["desc"],
        "total_requests": iterations.get("count", 0),
        "throughput_rps": round(iterations.get("rate", 0), 2),
        "success_rate_pct": round(success_rate.get("value", 0) * 100, 2),
        "error_count": errors.get("count", 0),
        "threat_blocked_rate_pct": round(threat_blocked.get("value", 0) * 100, 2),
        "grpc_req_duration": get_trend("grpc_req_duration"),
        "scan_input_duration": get_trend("scan_input_duration"),
        "scan_output_duration": get_trend("scan_output_duration"),
        "health_duration": get_trend("health_duration"),
    }

def main():
    print("=================================================================")
    print("      AnalyticsGuard gRPC Security Layer - Load Test Suite        ")
    print("=================================================================")
    
    results = []
    for tier in TIERS:
        summary_path = BASE_DIR / f"summary_vu_{tier['vus']}.json"
        ok = run_tier(tier["vus"], tier["duration"], summary_path)
        if ok and summary_path.exists():
            parsed = parse_summary(summary_path, tier)
            results.append(parsed)
        # Settle pause between tiers
        time.sleep(3)
        
    with open(REPORT_OUTPUT, "w") as f:
        json.dump(results, f, indent=2)
    
    print("\n\n" + "=" * 90)
    print("                          BENCHMARK SUMMARY MATRIX                        ")
    print("=" * 90)
    header = f"{'VUs':<5} | {'RPS':<8} | {'Total Req':<10} | {'Success%':<9} | {'p50 (ms)':<9} | {'p90 (ms)':<9} | {'p95 (ms)':<9} | {'p99 (ms)':<9} | {'Input Avg':<10}"
    print(header)
    print("-" * 90)
    for r in results:
        g = r["grpc_req_duration"]
        inp = r["scan_input_duration"]["avg"]
        row = (
            f"{r['vus']:<5} | {r['throughput_rps']:<8} | {r['total_requests']:<10} | "
            f"{r['success_rate_pct']:<9}% | {g['med']:<9} | {g['p90']:<9} | "
            f"{g['p95']:<9} | {g['p99']:<9} | {inp:<10} ms"
        )
        print(row)
    print("=" * 90)
    print(f"\nReport raw data exported to: {REPORT_OUTPUT}")

if __name__ == "__main__":
    main()
