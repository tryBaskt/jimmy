-- The notes agent no longer gives what it spots a kind. It hands all of it to Jimmy, who can also say nothing.

ALTER TABLE note_comments
    ALTER COLUMN kind DROP NOT NULL,  -- only comments from before this have one
    DROP CONSTRAINT note_comments_status_check,
    ADD CONSTRAINT note_comments_status_check CHECK (status IN ('OPEN', 'ACCEPTED', 'DISMISSED', 'QUIET'));
