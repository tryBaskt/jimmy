-- The words in the paragraph that a comment is about. Null means all of it, as in comments from before this.
ALTER TABLE note_comments ADD COLUMN quote text;
