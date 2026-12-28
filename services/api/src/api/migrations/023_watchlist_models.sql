-- Users no longer pick a model for each idea

INSERT INTO workflow_models (workflow, provider, model, priority) VALUES
    ('WATCHLIST_CHECKS', 'anthropic', 'claude-sonnet-5-6', 1),
    ('WATCHLIST_CHECKS', 'openai', 'gpt-6.2-sol', 2);

-- Not filled in anymore
ALTER TABLE research_watchlist ALTER COLUMN llm_model DROP NOT NULL;

-- Filled in when the check is done, with the model it used
ALTER TABLE watchlist_check ALTER COLUMN llm_model DROP NOT NULL;
