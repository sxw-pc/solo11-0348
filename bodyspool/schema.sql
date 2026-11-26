BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS command_journal (
    seq INTEGER PRIMARY KEY CHECK(seq > 0),
    request_id TEXT NOT NULL UNIQUE,
    original TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_head (id INTEGER PRIMARY KEY CHECK(id=1), last_seq INTEGER NOT NULL);
INSERT OR IGNORE INTO journal_head VALUES (1,0);

CREATE TABLE IF NOT EXISTS spool_limit (
    id INTEGER PRIMARY KEY CHECK(id=1), byte_capacity INTEGER NOT NULL, body_limit INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bodies (
    body TEXT PRIMARY KEY, declared INTEGER NOT NULL, received INTEGER NOT NULL, digest TEXT,
    state TEXT NOT NULL CHECK(state IN ('receiving','sealed','retired'))
);
CREATE TABLE IF NOT EXISTS chunks (
    body TEXT NOT NULL REFERENCES bodies, start INTEGER NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY (body,start)
);
CREATE TABLE IF NOT EXISTS routes (
    grant_id TEXT PRIMARY KEY, issuer TEXT NOT NULL, policy TEXT NOT NULL,
    upstream TEXT NOT NULL, active INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    attempt TEXT PRIMARY KEY, body TEXT NOT NULL REFERENCES bodies,
    grant_id TEXT REFERENCES routes, upstream TEXT NOT NULL,
    predecessor TEXT UNIQUE REFERENCES attempts, ordinal INTEGER NOT NULL,
    offered INTEGER NOT NULL, state TEXT NOT NULL, failure TEXT,
    UNIQUE(body,ordinal)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_attempt ON attempts(body) WHERE state='open';
CREATE TABLE IF NOT EXISTS slices (
    attempt TEXT NOT NULL REFERENCES attempts, start INTEGER NOT NULL, end INTEGER NOT NULL,
    digest TEXT NOT NULL, PRIMARY KEY (attempt,start)
);
CREATE TABLE IF NOT EXISTS wire_proofs (
    attempt TEXT PRIMARY KEY REFERENCES attempts, observer TEXT NOT NULL, emitted INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS effect_proofs (
    attempt TEXT PRIMARY KEY REFERENCES attempts, observer TEXT NOT NULL, disposition TEXT NOT NULL,
    digest TEXT NOT NULL, business_ref TEXT NOT NULL
);
COMMIT;
