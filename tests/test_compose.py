from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))


def test_the_store_the_broker_and_the_database_are_pinned_and_not_published() -> None:
    services = COMPOSE["services"]
    assert {"minio", "broker", "db"} <= set(services)
    assert services["minio"]["image"].startswith("cgr.dev/chainguard/minio@sha256:")
    assert services["broker"]["image"] == "eclipse-mosquitto:2.0.22"
    assert services["db"]["image"].startswith("postgres:16.15-alpine@sha256:")
    for name in ("minio", "broker", "db"):
        assert not services[name].get("ports"), name
