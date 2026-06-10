import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.collector import (
    get_eval_history,
    get_cost_metrics,
    get_latency_metrics,
    get_slo_metrics,
    get_prompt_versions,
    get_alerts,
    get_dashboard_data,
)
from src.alerts import (
    Alert,
    check_slo_alerts,
    check_latency_alerts,
    check_cost_alerts,
    check_eval_alerts,
    detect_all_anomalies,
)


class TestCollector:
    def test_eval_history_returns_list(self):
        history = get_eval_history()
        assert isinstance(history, list)
        assert len(history) > 0

    def test_eval_history_has_required_fields(self):
        history = get_eval_history()
        for r in history:
            assert "run_id" in r
            assert "avg_composite" in r
            assert "pass_rate" in r
            assert 0 <= r["avg_composite"] <= 10

    def test_cost_metrics_structure(self):
        cost = get_cost_metrics()
        assert "total_7d" in cost
        assert "avg_daily" in cost
        assert "daily" in cost
        assert "by_model" in cost
        assert len(cost["daily"]) == 7

    def test_cost_daily_has_total(self):
        cost = get_cost_metrics()
        for day in cost["daily"]:
            assert "date" in day
            assert "total" in day
            assert day["total"] >= 0

    def test_latency_metrics_structure(self):
        lat = get_latency_metrics()
        assert len(lat) > 0
        for svc, m in lat.items():
            assert "p50_ms" in m
            assert "p95_ms" in m
            assert "p99_ms" in m
            assert "slo_ms" in m
            assert "slo_ok" in m
            assert m["p50_ms"] <= m["p95_ms"] <= m["p99_ms"]

    def test_slo_metrics_structure(self):
        slo = get_slo_metrics()
        assert len(slo) > 0
        for svc, m in slo.items():
            assert "status" in m
            assert m["status"] in ("OK", "ELEVATED", "WARNING", "CRITICAL")
            assert "burn_rate" in m
            assert m["burn_rate"] >= 0

    def test_prompt_versions_sorted_by_date(self):
        versions = get_prompt_versions()
        assert len(versions) > 0
        dates = [v["date"] for v in versions]
        assert dates == sorted(dates, reverse=True)

    def test_dashboard_data_has_all_panels(self):
        data = get_dashboard_data()
        required = ["eval_history", "cost_metrics", "latency", "slo",
                    "prompt_versions", "alerts", "timestamp"]
        for key in required:
            assert key in data, f"Missing panel: {key}"


class TestAlerts:
    def test_critical_slo_triggers_alert(self):
        slo_data = {
            "auth-service": {
                "burn_rate": 20.0,
                "status": "CRITICAL",
                "slo_pct": 99.9,
                "error_rate_pct": 0.45,
                "budget_remaining_pct": 10.0,
            }
        }
        alerts = check_slo_alerts(slo_data)
        assert len(alerts) == 1
        assert alerts[0].severity == "critical"

    def test_ok_slo_no_alert(self):
        slo_data = {
            "payment-service": {
                "burn_rate": 0.5,
                "status": "OK",
                "slo_pct": 99.95,
                "error_rate_pct": 0.01,
                "budget_remaining_pct": 95.0,
            }
        }
        alerts = check_slo_alerts(slo_data)
        assert len(alerts) == 0

    def test_latency_breach_triggers_alert(self):
        lat_data = {
            "api-gateway": {
                "p50_ms": 100,
                "p95_ms": 500,
                "p99_ms": 28000,
                "slo_ms": 30000,
                "slo_ok": True,
                "trend": "degrading",
            }
        }
        alerts = check_latency_alerts(lat_data)
        assert len(alerts) == 1
        assert alerts[0].category == "latency"

    def test_cost_spike_triggers_alert(self):
        cost_data = {
            "avg_daily": 0.01,
            "daily": [
                {"total": 0.01, "date": "2026-05-29"},
                {"total": 0.02, "date": "2026-05-30"},
            ],
        }
        alerts = check_cost_alerts(cost_data)
        assert len(alerts) == 1
        assert alerts[0].category == "cost"

    def test_eval_regression_triggers_alert(self):
        history = [
            {"run_id": "r1", "avg_composite": 8.0, "pass_rate": 90.0,
             "timestamp": "2026-05-29", "model_name": "m1"},
            {"run_id": "r2", "avg_composite": 5.0, "pass_rate": 60.0,
             "timestamp": "2026-05-30", "model_name": "m1"},
        ]
        alerts = check_eval_alerts(history)
        assert len(alerts) == 1
        assert alerts[0].severity == "critical"
        assert alerts[0].category == "eval"

    def test_stable_eval_no_alert(self):
        history = [
            {"run_id": "r1", "avg_composite": 7.5, "pass_rate": 85.0,
             "timestamp": "2026-05-29", "model_name": "m1"},
            {"run_id": "r2", "avg_composite": 7.4, "pass_rate": 84.0,
             "timestamp": "2026-05-30", "model_name": "m1"},
        ]
        alerts = check_eval_alerts(history)
        assert len(alerts) == 0

    def test_detect_all_returns_sorted_by_severity(self):
        data = get_dashboard_data()
        alerts = detect_all_anomalies(data)
        if len(alerts) >= 2:
            priority = {"critical": 0, "warning": 1, "info": 2}
            for i in range(len(alerts) - 1):
                assert priority[alerts[i].severity] <= priority[alerts[i + 1].severity]

    def test_alert_to_dict(self):
        a = Alert(
            id="test-001",
            severity="warning",
            category="slo",
            service="test-svc",
            message="Test alert",
            value=5.0,
            threshold=3.0,
            recommendation="Do something",
        )
        d = a.to_dict()
        assert d["id"] == "test-001"
        assert d["severity"] == "warning"
        assert d["value"] == 5.0
