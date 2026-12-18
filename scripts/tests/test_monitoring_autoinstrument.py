import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2] / "scripts" / "monitoring"
SERVICES = {
    "saiflow-be-api",
    "saiflow-be-query-1",
    "saiflow-be-query-2",
    "saiflow-be-ocr",
    "saiflow-be-sync",
    "saiflow-be-reminders",
}


class AutomaticInstrumentationConfigTests(unittest.TestCase):
    def test_official_packages_do_not_copy_business_source(self):
        self.assertTrue((ROOT / "Dockerfile.autoinstrument").is_file(), "Official SDK image configuration is missing")
        dockerfile = (ROOT / "Dockerfile.autoinstrument").read_text()
        requirements = (ROOT / "requirements-autoinstrument.txt").read_text()
        self.assertIn("FROM ${BUSINESS_IMAGE}", dockerfile)
        self.assertNotIn("COPY app", dockerfile)
        self.assertIn("opentelemetry-distro==0.67b2", requirements)
        self.assertIn("opentelemetry-exporter-otlp-proto-http==1.46.2", requirements)
        for name in ("fastapi", "sqlalchemy", "httpx", "psycopg"):
            self.assertIn(f"opentelemetry-instrumentation-{name}==0.67b2", requirements)

    def test_six_commands_and_bounded_sdk_export(self):
        config = yaml.safe_load((ROOT / "business-telemetry.yaml").read_text())
        self.assertEqual(set(config["services"]), SERVICES)
        for name, service in config["services"].items():
            self.assertIn("command", service, "Official automatic instrumentation command is missing")
            self.assertEqual(service["command"][0], "opentelemetry-instrument")
            env = service["environment"]
            self.assertEqual(env["OTEL_SERVICE_NAME"], name)
            self.assertEqual(env["MONITOR_OTLP_ENDPOINT"], "")
            self.assertEqual(env["OTEL_LOGS_EXPORTER"], "none")
            self.assertEqual(env["OTEL_BSP_MAX_QUEUE_SIZE"], "256")
            self.assertEqual(env["OTEL_EXPORTER_OTLP_TIMEOUT"], "1")
            self.assertEqual(env["OTEL_TRACES_SAMPLER"], "parentbased_traceidratio")
            self.assertEqual(env["OTEL_PYTHON_INSTRUMENTATION_DBAPI_CAPTURE_PARAMETERS"], "false")
            self.assertNotIn("volumes", service)
        self.assertIn("app.main:app", config["services"]["saiflow-be-api"]["command"])
        self.assertIn("app.query_main:app", config["services"]["saiflow-be-query-1"]["command"])
        self.assertIn("ocr-worker-loop", config["services"]["saiflow-be-ocr"]["command"])

    def test_source_and_central_filter_official_spans_and_sensitive_data(self):
        for name in ("collector-node.yaml", "collector-central.yaml"):
            config = yaml.safe_load((ROOT / name).read_text())
            processors = config["processors"]
            filtering = processors["filter/traces"]["traces"]
            self.assertEqual(filtering.get("spanevent"), ["true"])
            scopes = " ".join(filtering["span"])
            self.assertIn('^opentelemetry[.]instrumentation[.](fastapi|asgi|sqlalchemy|httpx|psycopg)$', scopes)
            self.assertNotIn("saiflow.runtime", scopes)
            privacy = processors["transform/privacy"]
            trace = " ".join(privacy["trace_statements"])
            self.assertIn('set(span.name, "Instrumented operation")', trace)
            self.assertIn('set(span.status.message, "")', trace)
            self.assertNotIn('"db.statement"', trace)
            self.assertNotIn('"url.full"', trace)
            metrics = " ".join(privacy["metric_statements"])
            self.assertIn("keep_keys(datapoint.attributes", metrics)
            self.assertNotIn('"http.target"', metrics)
            self.assertIn("transform/privacy", config["service"]["pipelines"]["metrics"]["processors"])

    def test_native_cpu_normalization_and_latest_stat_values(self):
        for file in (ROOT / "grafana-dashboards").glob("*.json"):
            dashboard = json.loads(file.read_text(encoding="utf-8"))
            for panel in dashboard["panels"]:
                if panel["type"] == "stat":
                    self.assertFalse(panel["options"]["reduceOptions"]["values"], file.name)
                for target in panel.get("targets", []):
                    expr = target.get("expr", "")
                    if "system_cpu_time" in expr:
                        self.assertIn(" / sum by(host_ip)(rate(system_cpu_time{", expr)
        rules = yaml.safe_load((ROOT / "grafana-provisioning/alerting/saiflow.yaml").read_text(encoding="utf-8"))
        cpu = next(r for g in rules["groups"] for r in g["rules"] if r["uid"] == "sf-cpu-high")
        self.assertIn(" / sum by(host_ip)(rate(system_cpu_time{", cpu["data"][0]["model"]["expr"])

    def test_service_graph_uses_existing_prometheus_datasource(self):
        config = yaml.safe_load((ROOT / "grafana-provisioning/datasources/saiflow.yaml").read_text())
        sources = {source["uid"]: source for source in config["datasources"]}
        tempo = sources["saiflow-tempo"]
        self.assertIn("serviceMap", tempo.get("jsonData", {}), "Tempo has no service graph datasource")
        uid = tempo["jsonData"]["serviceMap"]["datasourceUid"]
        self.assertIn(uid, sources)
        self.assertEqual(sources[uid]["type"], "prometheus")
        self.assertEqual(sources[uid]["url"], "http://prometheus:9090")

    def test_service_graph_generation_is_bounded_and_persistent(self):
        tempo = yaml.safe_load((ROOT / "tempo.yaml").read_text())
        compose = yaml.safe_load((ROOT / "compose-central.yaml").read_text())
        self.assertIn("metrics_generator", tempo, "Tempo service graph generation is disabled")
        generator = tempo["metrics_generator"]
        graph = generator["processor"]["service_graphs"]
        for key, limit in (("workers", 2), ("max_items", 1000)):
            self.assertGreater(graph[key], 0)
            self.assertLessEqual(graph[key], limit)
        self.assertEqual(graph.get("dimensions", []), [])
        self.assertEqual(set(graph["database_name_attributes"]), {"db.system", "db.system.name"})
        self.assertEqual(set(graph["peer_attributes"]), {"db.system", "db.system.name"})
        defaults = tempo["overrides"]["defaults"]["metrics_generator"]
        self.assertEqual(defaults["processors"], ["service-graphs"])
        self.assertGreater(defaults["max_active_series"], 0)
        self.assertLessEqual(defaults["max_active_series"], 10000)
        storage = generator["storage"]
        self.assertTrue(storage["path"].startswith("/var/tempo/"))
        self.assertIn("tempo-data:/var/tempo", compose["services"]["tempo"]["volumes"])
        self.assertEqual([item["url"] for item in storage["remote_write"]], ["http://prometheus:9090/api/v1/write"])

    def test_service_graph_remote_write_has_no_public_listener(self):
        compose = yaml.safe_load((ROOT / "compose-central.yaml").read_text())
        prometheus = compose["services"]["prometheus"]
        self.assertIn("--web.enable-remote-write-receiver", prometheus["command"])
        self.assertFalse(prometheus.get("ports"))
        self.assertFalse(compose["services"]["tempo"].get("ports"))
        self.assertNotEqual(prometheus.get("network_mode"), "host")
        self.assertIn("prometheus-data:/prometheus", prometheus["volumes"])
        self.assertIn("--storage.tsdb.retention.time=14d", prometheus["command"])
        self.assertIn("--storage.tsdb.retention.size=2GB", prometheus["command"])

    def test_real_entry_targets_and_no_fabricated_dashboards(self):
        targets = json.loads((ROOT / "targets.json").read_text())
        self.assertEqual(len(targets[0]["targets"]), 3)
        for file in (ROOT / "grafana-dashboards").glob("*.json"):
            dashboard = json.loads(file.read_text(encoding="utf-8"))
            for panel in dashboard["panels"]:
                for target in panel.get("targets", []):
                    self.assertNotIn("or vector(0)", target.get("expr", ""))


if __name__ == "__main__":
    unittest.main()
