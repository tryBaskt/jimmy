CREATE TABLE users (
    id         text PRIMARY KEY,  -- from Cognito, and the user_id in the other tables
    email      text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
