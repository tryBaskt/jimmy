CREATE TABLE plugins (
    id               text PRIMARY KEY,
    name             text NOT NULL,
    description      text NOT NULL,
    logo_file        text NOT NULL,
    background_color text NOT NULL,
    key_url          text NOT NULL,
    enabled          boolean NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE user_plugins (
    user_id       text NOT NULL,
    plugin_id     text NOT NULL REFERENCES plugins (id),
    encrypted_key bytea,
    key_last4     text,
    status        text NOT NULL CHECK (status IN ('ACTIVE', 'INACTIVE')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, plugin_id),
    -- An active plug-in always has a key, and a removed one never does
    CHECK ((status = 'ACTIVE') = (encrypted_key IS NOT NULL AND key_last4 IS NOT NULL))
);

INSERT INTO plugins (id, name, description, logo_file, background_color, key_url) VALUES
    ('anthropic', 'Anthropic', 'Claude models', 'anthropic.svg', '#d97757', 'https://platform.claude.com/settings/keys'),
    ('openai', 'OpenAI', 'GPT models', 'openai.svg', '#000000', 'https://platform.openai.com/api-keys'),
    ('bigdata', 'Bigdata.com', 'News, filings, and earnings', 'bigdata.svg', '#4ca7f9', 'https://platform.bigdata.com/api-keys');
