PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS pupils(id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assignments(id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, pupil_id TEXT NOT NULL REFERENCES pupils(id), assignment_id TEXT NOT NULL REFERENCES assignments(id), data TEXT NOT NULL, UNIQUE(pupil_id,assignment_id));
CREATE TABLE IF NOT EXISTS events(draft_id TEXT NOT NULL REFERENCES drafts(id), id TEXT NOT NULL, hash TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY(draft_id,id));
CREATE TABLE IF NOT EXISTS submissions(id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES drafts(id), content_revision INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(draft_id,content_revision));
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES drafts(id), data TEXT NOT NULL, audio BLOB);
CREATE TABLE IF NOT EXISTS receipt_notes(id TEXT PRIMARY KEY, submission_id TEXT NOT NULL REFERENCES submissions(id), data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS receipt_notes_submission ON receipt_notes(submission_id);
