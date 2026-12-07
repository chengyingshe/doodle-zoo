CREATE TABLE IF NOT EXISTS world_events_calendar (
    id BIGSERIAL PRIMARY KEY,
    game_date DATE NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','active','done')),
    start_game_min INTEGER NOT NULL CHECK (start_game_min BETWEEN 0 AND 1439),
    end_game_min INTEGER NOT NULL CHECK (end_game_min BETWEEN 1 AND 1440),
    payload JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (game_date,event_type,start_game_min)
);
CREATE INDEX IF NOT EXISTS idx_world_events_date ON world_events_calendar(game_date,status);
