"""
P10 · Observability Dashboard — Data Collector
Pulls metrics from:
- P09 SQLite eval DB (real)
- Mock LLM cost tracker
- Mock latency metrics
- Mock SLO burn rates (reuses P08 pattern)
- Prompt version store (local JSON)
- Mock alert feed
"""

import json
import os
import random
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any


# ── Helpers ───────────────────────────────────────────────────────────────────
def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def past(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def past_days(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


# ── P09 Eval scores (real SQLite) ─────────────────────────────────────────────
P09_DB_PATH = os.environ.get(
    "P09_DB_PATH",
    os.path.join(os.path.dirname(__file__), "..", "data", "processed", "eval_history.db"),
)

MOCK_EVAL_HISTORY = [
    {"run_id": f"run_{i:03d}", "timestamp": past_days(30 - i * 2),
     "avg_composite": round(5.5 + i * 0.18 + random.uniform(-0.2, 0.2), 2),
     "pass_rate": round(60 + i * 2.5 + random.uniform(-3, 3), 1),
     "model_name": "qwen2.5-0.5b"}
    for i in range(15)
]


def get_eval_history(n: int = 15) -> list[dict]:
    """Get eval score history from P09 SQLite DB. Falls back to mock."""
    db_path = os.path.abspath(P09_DB_PATH)
    try:
        if os.path.exists(db_path):
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT run_id, timestamp, avg_composite, pass_rate, model_name
                FROM eval_runs ORDER BY timestamp DESC LIMIT ?
            """, (n,)).fetchall()
            conn.close()
            if rows:
                return [dict(r) for r in reversed(rows)]
    except Exception:
        pass
    return MOCK_EVAL_HISTORY[-n:]


def get_latest_eval() -> dict:
    history = get_eval_history(1)
    return history[-1] if history else {"avg_composite": 0, "pass_rate": 0}


# ── LLM Cost tracker (mock) ───────────────────────────────────────────────────
MODELS = ["qwen2.5-0.5b", "phi-3-mini", "mistral-7b"]
MODEL_COSTS = {
    "qwen2.5-0.5b":  {"input_per_1k": 0.00,  "output_per_1k": 0.00},
    "phi-3-mini":    {"input_per_1k": 0.001, "output_per_1k": 0.002},
    "mistral-7b":    {"input_per_1k": 0.002, "output_per_1k": 0.004},
}


def get_cost_metrics(days: int = 7) -> dict:
    """Mock LLM cost breakdown by model and day."""
    daily = []
    for d in range(days):
        date = past_days(days - d - 1)
        day_cost = {}
        for model in MODELS:
            requests = random.randint(20, 150)
            avg_input = random.randint(200, 800)
            avg_output = random.randint(50, 300)
            costs = MODEL_COSTS[model]
            cost = (
                requests * avg_input / 1000 * costs["input_per_1k"]
                + requests * avg_output / 1000 * costs["output_per_1k"]
            )
            day_cost[model] = round(cost, 4)
        daily.append({"date": date, **day_cost,
                      "total": round(sum(day_cost.values()), 4)})

    total_7d = round(sum(d["total"] for d in daily), 4)
    return {
        "daily": daily,
        "total_7d": total_7d,
        "avg_daily": round(total_7d / days, 4),
        "by_model": {
            m: round(sum(d[m] for d in daily), 4) for m in MODELS
        },
    }


# ── Latency metrics (mock p50/p95/p99) ───────────────────────────────────────
SERVICES_LATENCY = {
    "p06-code-review": {"p50": 1200, "p95": 3400, "p99": 5800, "slo_ms": 30000},
    "p08-sre-agent":   {"p50": 800,  "p95": 2100, "p99": 4200, "slo_ms": 10000},
    "p09-eval":        {"p50": 45,   "p95": 120,  "p99": 280,  "slo_ms": 5000},
}


def get_latency_metrics() -> dict:
    services = {}
    for svc, base in SERVICES_LATENCY.items():
        jitter = lambda x: int(x * random.uniform(0.85, 1.15))
        p50 = jitter(base["p50"])
        p95 = jitter(base["p95"])
        p99 = jitter(base["p99"])
        services[svc] = {
            "p50_ms": p50,
            "p95_ms": p95,
            "p99_ms": p99,
            "slo_ms": base["slo_ms"],
            "slo_ok": p99 < base["slo_ms"],
            "trend": random.choice(["stable", "stable", "improving", "degrading"]),
        }
    return services


# ── SLO burn rates (reuses P08 mock pattern) ──────────────────────────────────
SLO_SERVICES = {
    "api-gateway":          {"slo": 99.9,  "error_rate": 0.08},
    "payment-service":      {"slo": 99.95, "error_rate": 0.02},
    "auth-service":         {"slo": 99.9,  "error_rate": 0.45},
    "notification-service": {"slo": 99.5,  "error_rate": 0.03},
}


def get_slo_metrics() -> dict:
    services = {}
    for svc, cfg in SLO_SERVICES.items():
        budget_pct = 1 - (cfg["slo"] / 100)
        burn_rate = cfg["error_rate"] / (budget_pct * 100)
        jitter = random.uniform(0.9, 1.1)
        burn_rate = round(burn_rate * jitter, 2)

        if burn_rate > 14.4:
            status = "CRITICAL"
        elif burn_rate > 6:
            status = "WARNING"
        elif burn_rate > 1:
            status = "ELEVATED"
        else:
            status = "OK"

        services[svc] = {
            "slo_pct": cfg["slo"],
            "error_rate_pct": round(cfg["error_rate"] * jitter, 3),
            "burn_rate": burn_rate,
            "status": status,
            "budget_remaining_pct": round(max(0, 100 - burn_rate * 2), 1),
        }
    return services


# ── Prompt version history ────────────────────────────────────────────────────
PROMPT_VERSIONS = [
    {"version": "v1.0", "date": past_days(30), "project": "p06-code-review",
     "description": "Initial prompt — basic severity classification",
     "avg_score": 5.2, "requests": 120},
    {"version": "v1.1", "date": past_days(22), "project": "p06-code-review",
     "description": "Added JSON output format requirement",
     "avg_score": 6.4, "requests": 340},
    {"version": "v1.2", "date": past_days(14), "project": "p06-code-review",
     "description": "Added category field and severity guide",
     "avg_score": 7.1, "requests": 520},
    {"version": "v1.0", "date": past_days(20), "project": "p08-sre-agent",
     "description": "Initial ReAct prompt with 5 tools",
     "avg_score": 4.8, "requests": 85},
    {"version": "v1.1", "date": past_days(10), "project": "p08-sre-agent",
     "description": "Added tool output format examples",
     "avg_score": 6.2, "requests": 210},
    {"version": "v1.0", "date": past_days(7), "project": "p09-eval",
     "description": "LLM judge prompt with 0-10 scale",
     "avg_score": 6.8, "requests": 450},
]


def get_prompt_versions() -> list[dict]:
    return sorted(PROMPT_VERSIONS, key=lambda x: x["date"], reverse=True)


# ── Alert feed ────────────────────────────────────────────────────────────────
MOCK_ALERTS = [
    {"id": "ALT-001", "severity": "critical", "service": "auth-service",
     "message": "SLO burn rate 4.5x — error budget at risk",
     "fired_at": past(2), "status": "firing"},
    {"id": "ALT-002", "severity": "warning", "service": "api-gateway",
     "message": "p99 latency 3400ms approaching 30s SLO",
     "fired_at": past(1), "status": "firing"},
    {"id": "ALT-003", "severity": "warning", "service": "p09-eval",
     "message": "Eval pass rate dropped from 90% to 80%",
     "fired_at": past(4), "status": "resolved"},
    {"id": "ALT-004", "severity": "info", "service": "payment-service",
     "message": "Certificate expiring in 7 days",
     "fired_at": past(18), "status": "firing"},
]


def get_alerts() -> list[dict]:
    return MOCK_ALERTS


# ── Full dashboard snapshot ───────────────────────────────────────────────────
def get_dashboard_data() -> dict[str, Any]:
    """Single call that returns all dashboard panels."""
    return {
        "timestamp": now_utc(),
        "eval_history": get_eval_history(),
        "latest_eval": get_latest_eval(),
        "cost_metrics": get_cost_metrics(),
        "latency": get_latency_metrics(),
        "slo": get_slo_metrics(),
        "prompt_versions": get_prompt_versions(),
        "alerts": get_alerts(),
    }
