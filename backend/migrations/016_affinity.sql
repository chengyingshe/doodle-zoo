BEGIN;
CREATE TABLE IF NOT EXISTS visitor_affinity (
 visitor_key TEXT NOT NULL,
 animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 points INTEGER NOT NULL DEFAULT 0,
 last_interact_game_date DATE,
 streak_days INTEGER NOT NULL DEFAULT 0,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(visitor_key,animal_id)
);
CREATE TABLE IF NOT EXISTS affinity_daily (
 visitor_key TEXT NOT NULL,
 animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 game_date DATE NOT NULL,
 amount INTEGER NOT NULL DEFAULT 0 CHECK(amount BETWEEN 0 AND 6),
 PRIMARY KEY(visitor_key,animal_id,game_date)
);
COMMIT;
