from datetime import datetime

import boto3
import psycopg
import pytest
from moto import mock_aws

from api import migrate
from jimmy_common import db, idle


def test_migrations_run_once(client):
    folder = migrate.FOLDER
    db.migrate("api", folder)  # would fail on CREATE TABLE if run again
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] == len(
            list(folder.glob("*.sql"))
        )


def test_a_deploy_makes_the_same_tables_through_the_data_api(client, data_api, monkeypatch):
    def tables():
        with psycopg.connect() as conn:
            return (
                conn.execute(
                    "SELECT table_name, column_name, data_type, column_default, is_nullable FROM information_schema.columns"
                    " WHERE table_schema = 'public' ORDER BY 1, 2"
                ).fetchall()
                + conn.execute(
                    "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint"
                    " WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2"
                ).fetchall()
                + conn.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1").fetchall()
                + conn.execute("SELECT * FROM plugins ORDER BY id").fetchall()
            )

    def without_times(rows):
        return [tuple(value for value in row if not isinstance(value, datetime)) for row in rows]

    made_by_the_service = without_times(tables())
    with psycopg.connect() as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    monkeypatch.setenv("DB_CLUSTER_ARN", "arn:cluster")
    monkeypatch.setenv("DB_SECRET_ARN", "arn:secret")
    migrate.handler({}, None)
    migrate.handler({}, None)  # the next deploy, with nothing new
    assert without_times(tables()) == made_by_the_service


def test_a_migration_that_fails_changes_nothing(client, data_api, monkeypatch, tmp_path):
    (tmp_path / "900_works.sql").write_text("CREATE TABLE made_up (id text);")
    (tmp_path / "901_fails.sql").write_text("CREATE TABLE made_up_2 (id text); SELECT * FROM missing;")
    monkeypatch.setattr(migrate, "FOLDER", tmp_path)
    with monkeypatch.context() as patch:
        patch.setenv("DB_CLUSTER_ARN", "arn:cluster")
        patch.setenv("DB_SECRET_ARN", "arn:secret")
        with pytest.raises(psycopg.errors.UndefinedTable):
            migrate.handler({}, None)
    with db.connect() as conn:
        assert conn.execute("SELECT to_regclass('made_up')::text AS name").fetchone()["name"] is None


def test_migrations_split_only_between_statements():
    sql = "-- It's a note; still one\nINSERT INTO t VALUES ('a;b', 'it''s'); -- after\nDROP TABLE t;\n-- the end\n"
    assert [part.strip() for part in db._split(sql)] == [
        "-- It's a note; still one\nINSERT INTO t VALUES ('a;b', 'it''s')",
        "-- after\nDROP TABLE t",
    ]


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
