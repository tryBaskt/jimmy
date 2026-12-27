-- Questions and requests in a note go to Jimmy. Each note has a chat for them, which isn't in the list of chats.

ALTER TABLE chats ADD COLUMN note_id uuid REFERENCES notes (id);

CREATE UNIQUE INDEX ON chats (note_id) WHERE deleted_at IS NULL;

CREATE INDEX ON note_comments (exchange_id);
