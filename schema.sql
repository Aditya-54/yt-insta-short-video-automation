-- AI Shorts Engine MVP Schema

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL CHECK(mode IN ('clip', 'ai')),
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    topic TEXT DEFAULT '',
    niche TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    output_path TEXT DEFAULT '',
    youtube_video_id TEXT DEFAULT '',
    youtube_url TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'rendered', 'uploaded', 'failed')),
    duration_seconds REAL DEFAULT 0,
    hook_text TEXT DEFAULT '',
    script_text TEXT DEFAULT '',
    caption_style TEXT DEFAULT 'default',
    background_template TEXT DEFAULT '',
    generation_settings_snapshot TEXT DEFAULT '{}',
    error_message TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS analytics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id),
    views INTEGER DEFAULT 0,
    likes INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    ctr REAL DEFAULT 0.0,
    avg_view_duration REAL DEFAULT 0.0,
    avg_view_percentage REAL DEFAULT 0.0,
    retention_curve TEXT DEFAULT '[]',
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('started', 'running', 'success', 'failed', 'skipped')),
    message TEXT DEFAULT '',
    details TEXT DEFAULT '{}',
    video_id INTEGER REFERENCES videos(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS strategy_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parameter_name TEXT NOT NULL,
    old_value TEXT DEFAULT '',
    new_value TEXT NOT NULL,
    reason TEXT DEFAULT '',
    performance_snapshot TEXT DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS generation_settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    setting_key TEXT NOT NULL UNIQUE,
    setting_value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Default generation settings
INSERT OR IGNORE INTO generation_settings (setting_key, setting_value) VALUES
    ('hook_style', 'question'),
    ('caption_style', 'word_highlight'),
    ('niche', 'technology'),
    ('niche_pool', '["technology","science","psychology","history","finance","health","philosophy","true_crime"]'),
    ('hook_styles_pool', '["question","bold_claim","statistic","story_open","controversy"]'),
    ('caption_styles_pool', '["word_highlight","minimal","karaoke","bold_centered"]'),
    ('background_templates_pool', '["subway_surfers","minecraft","temple_run","satisfying","gta"]'),
    ('background_template', 'subway_surfers'),
    ('hook_max_words', '12'),
    ('script_target_words', '120'),
    ('caption_font_size', '48'),
    ('upload_privacy', 'public'),
    ('system_paused', 'false'),
    ('shuffle_enabled', 'true'),
    ('current_niche_index', '0'),
    ('current_hook_index', '0'),
    ('current_caption_index', '0'),
    ('current_bg_index', '0'),
    ('auto_videos_rendered', '0'),
    ('auto_videos_cap', '6'),
    ('daily_upload_count', '0'),
    ('daily_upload_date', ''),
    ('daily_upload_cap', '6');

CREATE TABLE IF NOT EXISTS video_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL CHECK(mode IN ('clip', 'ai')),
    title TEXT NOT NULL DEFAULT '',
    topic TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    niche TEXT DEFAULT '',
    background_template TEXT DEFAULT '',
    duration_seconds INTEGER DEFAULT 60,
    add_captions INTEGER DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 10,
    status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued', 'processing', 'done', 'failed')),
    research_reasoning TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status);
CREATE INDEX IF NOT EXISTS idx_videos_mode ON videos(mode);
CREATE INDEX IF NOT EXISTS idx_analytics_video ON analytics(video_id);
CREATE INDEX IF NOT EXISTS idx_logs_run ON agent_logs(run_id);
CREATE INDEX IF NOT EXISTS idx_logs_agent ON agent_logs(agent_name);
CREATE INDEX IF NOT EXISTS idx_queue_status ON video_queue(status);
