-- Which model each workflow uses. A row can be changed at any time, and the next call uses it (see workflow_models.py).

CREATE TABLE workflow_models (
    workflow   text NOT NULL,
    provider   text NOT NULL CHECK (provider IN ('anthropic', 'openai', 'bedrock')),
    model      text NOT NULL,
    priority   integer NOT NULL,  -- the user's key for the lowest one is used
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workflow, provider)
);

INSERT INTO workflow_models (workflow, provider, model, priority) VALUES
    ('JIMMY', 'anthropic', 'claude-opus-5-6', 1),
    ('JIMMY', 'openai', 'gpt-6.2-sol', 2),
    ('NOTES', 'anthropic', 'claude-haiku-5-5', 1),
    ('NOTES', 'openai', 'gpt-6-luna', 2),
    ('EMAIL_SCANS', 'anthropic', 'claude-opus-5-5', 1),
    ('EMAIL_SCANS', 'openai', 'gpt-6.2-sol', 2),
    ('PAPER_DUPLICATES', 'anthropic', 'claude-opus-5-5', 1),
    ('PAPER_DUPLICATES', 'openai', 'gpt-6.2-sol', 2),
    ('PORTFOLIO_PROFILES', 'anthropic', 'claude-opus-5-5', 1),
    ('PORTFOLIO_PROFILES', 'openai', 'gpt-6.2-sol', 2),
    ('PORTFOLIO_CHECKS', 'anthropic', 'claude-opus-5-5', 1),
    ('PORTFOLIO_CHECKS', 'openai', 'gpt-6.2-sol', 2),
    ('IDEA_CHECK', 'bedrock', 'us.moonshotai.kimi-k3', 1),
    ('PAPER_CHECK', 'bedrock', 'us.moonshotai.kimi-k3', 1);
