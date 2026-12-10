
    CREATE TABLE library_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL CHECK(category IN ('movie','series','anime','cartoon','game')),
        title TEXT NOT NULL,
        original_title TEXT NOT NULL DEFAULT '',
        release_year INTEGER,
        genres TEXT NOT NULL DEFAULT '[]',
        description TEXT NOT NULL DEFAULT '',
        status TEXT CHECK(status IS NULL OR status IN ('completed','in_progress','paused','dropped')),
        source_provider TEXT,
        source_id TEXT,
        source_url TEXT,
        cover_path TEXT,
        cover_mode TEXT NOT NULL DEFAULT 'auto' CHECK(cover_mode IN ('auto','user','none')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
