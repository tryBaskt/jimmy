from pathlib import Path

import boto3
import pytest
from moto import mock_aws

import api.main
from jimmy_common import db, idle


def test_migrations_run_once(client):
    folder = Path(api.main.__file__).parent / "migrations"
    db.migrate("api", folder)  # would fail on CREATE TABLE if run again
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] == len(
            list(folder.glob("*.sql"))
        )


def test_idle_only_after_the_wait_and_never_during_a_job(monkeypatch):
    now = 1000.0
    monkeypatch.setattr(idle.time, "monotonic", lambda: now)
    with idle.busy():
        now += idle.IDLE_SECONDS * 2
        assert not idle.is_idle()
    assert not idle.is_idle()
    now += idle.IDLE_SECONDS - 1
    assert not idle.is_idle()
    now += 1
    assert idle.is_idle()


def test_health_checks_do_not_count_as_use(client, monkeypatch):
    monkeypatch.setattr(idle, "_last_used", -1e9)
    client.get("/health")
    assert idle.is_idle()
    client.get("/plugins")
    assert not idle.is_idle()


@pytest.fixture
def ecs(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("ECS_CLUSTER", "c")
    monkeypatch.setenv("ECS_SERVICE", "s")
    with mock_aws():
        client = boto3.client("ecs")
        client.create_cluster(clusterName="c")
        client.register_task_definition(family="t", containerDefinitions=[{"name": "t", "image": "t", "memory": 128}])
        client.create_service(cluster="c", serviceName="s", taskDefinition="t", desiredCount=1)
        yield client


def test_stopping_sets_the_service_to_zero(ecs):
    idle._stop_service()
    assert ecs.describe_services(cluster="c", services=["s"])["services"][0]["desiredCount"] == 0
