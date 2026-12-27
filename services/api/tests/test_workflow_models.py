"""Which model each workflow uses, and switching it."""

import sys
from typing import get_args

import boto3
import pytest

from api import workflow_models
from api.plugins import llm_access
from api.workflow_models import NotSwitched, Workflow, switch


@pytest.fixture
def both_keys(client, provider):
    for plugin in ("anthropic", "openai"):
        response = client.put(f"/plugins/{plugin}/key", json={"api_key": f"sk-{plugin[:3]}-made-up-key-0000"})
        assert response.status_code < 300
    return client


def test_every_workflow_has_a_model(client):
    rows = workflow_models.list_all()
    assert {row["workflow"] for row in rows} == set(get_args(Workflow))
    on_users_keys = {row["workflow"] for row in rows if row["provider"] != "bedrock"}
    for provider in ("anthropic", "openai"):
        assert {row["workflow"] for row in rows if row["provider"] == provider} == on_users_keys


def test_a_switch_only_changes_that_workflow(both_keys):
    switch("PORTFOLIO_CHECKS", "anthropic", "claude-opus-5-6")
    assert llm_access.model_name_for("ana", "PORTFOLIO_CHECKS") == "claude-opus-5-6"
    assert llm_access.model_name_for("ana", "PORTFOLIO_PROFILES") == "claude-opus-5-5"


def test_another_provider_can_go_first(both_keys):
    switch("JIMMY", "openai", "gpt-6.2-sol", first=True)
    model = llm_access.model_for("ana", "JIMMY")
    assert (model.plugin_id, model.model) == ("openai", "gpt-6.2-sol")
    switch("JIMMY", "anthropic", "claude-opus-5-6", first=True)
    assert llm_access.model_name_for("ana", "JIMMY") == "claude-opus-5-6"


@pytest.mark.parametrize(
    "workflow, provider, model",
    [("JIMMY", "anthropic", "gpt-6.2-sol"), ("JIMMY", "bedrock", "us.x"), ("IDEA_CHECK", "openai", "gpt-6-luna")],
)
def test_a_switch_that_cannot_work_is_refused(client, workflow, provider, model):
    before = workflow_models.list_all()
    with pytest.raises(NotSwitched):
        switch(workflow, provider, model)
    assert workflow_models.list_all() == before


def test_ideas_are_checked_with_the_bedrock_model_in_the_table(add_idea, kimi):
    switch("IDEA_CHECK", "bedrock", "us.another-model")
    add_idea()
    assert kimi.calls[-1]["modelId"] == "us.another-model"


def test_the_script_switches_and_shows_the_models(client, data_api, monkeypatch, capsys):
    cluster = {"DBClusterArn": "arn", "MasterUserSecret": {"SecretArn": "arn"}, "DatabaseName": "postgres"}

    class Rds:
        def describe_db_clusters(self, DBClusterIdentifier):
            assert DBClusterIdentifier == "jimmy-dev2"
            return {"DBClusters": [cluster]}

    real = boto3.client
    monkeypatch.setattr(boto3, "client", lambda name, **options: Rds() if name == "rds" else real(name, **options))
    monkeypatch.setattr("os.environ", dict(workflow_models.os.environ))
    monkeypatch.setattr(sys, "argv", ["workflow_models", "dev2", "NOTES", "openai", "gpt-6.2-sol"])
    workflow_models.main()
    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert ["NOTES", "openai", "gpt-6.2-sol"] in lines and len(lines) == len(workflow_models.list_all())
