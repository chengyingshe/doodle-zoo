BEGIN;
SELECT pg_advisory_xact_lock(1130018);
CREATE TABLE IF NOT EXISTS animal_inventory (
 animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 item_key TEXT NOT NULL, qty INTEGER NOT NULL CHECK(qty>=0),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(animal_id,item_key)
);
CREATE TABLE IF NOT EXISTS craft_log (
 id BIGSERIAL PRIMARY KEY, animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 recipe_key TEXT NOT NULL, finished_at TIMESTAMPTZ NOT NULL DEFAULT now(), byproduct BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS craft_log_animal_time ON craft_log(animal_id,finished_at);
CREATE TABLE IF NOT EXISTS help_gather_daily (
 visitor_key TEXT NOT NULL, animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 game_date DATE NOT NULL, PRIMARY KEY(visitor_key,animal_id,game_date)
);
COMMIT;
