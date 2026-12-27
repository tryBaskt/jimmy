-- Once a day, Jimmy reviews what's new about each user, and updates what it knows about them

CREATE TABLE user_reviews (
    user_id        text PRIMARY KEY,
    reviewed_until timestamptz NOT NULL  -- everything saved up to here has been looked at
);

-- A passage that didn't change keeps its row, so this is when its text was first saved
ALTER TABLE passages ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();

INSERT INTO workflow_models (workflow, provider, model, priority) VALUES
    ('LEARNING', 'anthropic', 'claude-opus-5-6', 1),
    ('LEARNING', 'openai', 'gpt-6.2-sol', 2);
