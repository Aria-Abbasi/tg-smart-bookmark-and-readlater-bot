PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    created_at TEXT NOT NULL,
    digest_enabled INTEGER NOT NULL DEFAULT 1 CHECK (digest_enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS bookmarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    title TEXT,
    author TEXT,
    site TEXT,
    published_at TEXT,
    saved_at TEXT NOT NULL,
    read_at TEXT,
    archived_at TEXT,
    reading_minutes INTEGER,
    word_count INTEGER,
    excerpt TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    tags_search TEXT NOT NULL DEFAULT '',
    content_md TEXT,
    content_html TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'archived', 'failed')),
    content_hash TEXT,
    failure_reason TEXT,
    last_digested_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, canonical_url)
);

CREATE INDEX IF NOT EXISTS idx_bookmarks_user_saved ON bookmarks(user_id, saved_at DESC);
CREATE INDEX IF NOT EXISTS idx_bookmarks_user_status ON bookmarks(user_id, status, read_at);
CREATE INDEX IF NOT EXISTS idx_bookmarks_digest ON bookmarks(user_id, status, read_at, last_digested_at);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    slug TEXT NOT NULL,
    UNIQUE (user_id, slug)
);

CREATE TABLE IF NOT EXISTS bookmark_tags (
    bookmark_id INTEGER NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (bookmark_id, tag_id)
);

CREATE INDEX IF NOT EXISTS idx_bookmark_tags_tag ON bookmark_tags(tag_id);

CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    week_start TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    bookmark_ids TEXT NOT NULL DEFAULT '[]',
    UNIQUE (user_id, week_start)
);

CREATE TABLE IF NOT EXISTS highlights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bookmark_id INTEGER NOT NULL REFERENCES bookmarks(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    quote TEXT NOT NULL,
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_highlights_bookmark ON highlights(bookmark_id, created_at);

CREATE VIRTUAL TABLE IF NOT EXISTS bookmarks_fts USING fts5(
    title,
    author,
    site,
    tags_search,
    excerpt,
    content_md,
    content = 'bookmarks',
    content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS bookmarks_ai AFTER INSERT ON bookmarks BEGIN
    INSERT INTO bookmarks_fts(rowid, title, author, site, tags_search, excerpt, content_md)
    VALUES (new.id, new.title, new.author, new.site, new.tags_search, new.excerpt, new.content_md);
END;

CREATE TRIGGER IF NOT EXISTS bookmarks_ad AFTER DELETE ON bookmarks BEGIN
    INSERT INTO bookmarks_fts(bookmarks_fts, rowid, title, author, site, tags_search, excerpt, content_md)
    VALUES ('delete', old.id, old.title, old.author, old.site, old.tags_search, old.excerpt, old.content_md);
END;

CREATE TRIGGER IF NOT EXISTS bookmarks_au AFTER UPDATE ON bookmarks BEGIN
    INSERT INTO bookmarks_fts(bookmarks_fts, rowid, title, author, site, tags_search, excerpt, content_md)
    VALUES ('delete', old.id, old.title, old.author, old.site, old.tags_search, old.excerpt, old.content_md);
    INSERT INTO bookmarks_fts(rowid, title, author, site, tags_search, excerpt, content_md)
    VALUES (new.id, new.title, new.author, new.site, new.tags_search, new.excerpt, new.content_md);
END;
