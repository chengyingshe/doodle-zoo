BEGIN;
SELECT pg_advisory_xact_lock(1130019);
ALTER TABLE animal_inventory ADD COLUMN IF NOT EXISTS location TEXT NOT NULL DEFAULT 'bag' CHECK(location IN ('bag','collection'));
ALTER TABLE animal_inventory ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE animal_inventory DROP CONSTRAINT IF EXISTS animal_inventory_pkey;
ALTER TABLE animal_inventory ADD PRIMARY KEY(animal_id,item_key,location);
UPDATE animal_inventory SET location='collection' WHERE item_key IN ('star_candy','rainbow_bouquet','moonstone','star_puppet','golden_acorn');
CREATE TABLE IF NOT EXISTS animal_inventory_version (
 animal_id BIGINT PRIMARY KEY REFERENCES animals(id) ON DELETE CASCADE,
 version BIGINT NOT NULL DEFAULT 0 CHECK(version>=0),
 crafting JSONB, pity INTEGER NOT NULL DEFAULT 0 CHECK(pity BETWEEN 0 AND 15), mood_day TEXT
);
INSERT INTO animal_inventory_version(animal_id,version) SELECT DISTINCT animal_id,0 FROM animal_inventory ON CONFLICT DO NOTHING;
ALTER TABLE craft_log ADD COLUMN IF NOT EXISTS craft_id TEXT;
UPDATE craft_log SET craft_id='legacy-' || id::text WHERE craft_id IS NULL;
ALTER TABLE craft_log ALTER COLUMN craft_id SET NOT NULL;
ALTER TABLE craft_log DROP CONSTRAINT IF EXISTS craft_log_pkey;
ALTER TABLE craft_log ADD PRIMARY KEY(craft_id);
-- Cancellation audit must survive release; animal_id remains a historical ID.
ALTER TABLE craft_log DROP CONSTRAINT IF EXISTS craft_log_animal_id_fkey;
ALTER TABLE craft_log ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;
ALTER TABLE craft_log ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'done' CHECK(status IN ('done','cancelled'));
UPDATE craft_log SET started_at=finished_at WHERE started_at IS NULL;
CREATE TABLE IF NOT EXISTS help_gather_log (
 visitor_key TEXT NOT NULL, animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 biz_date DATE NOT NULL, PRIMARY KEY(visitor_key,animal_id,biz_date)
);
CREATE TABLE IF NOT EXISTS gather_stats_daily (
 game_date DATE NOT NULL, animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 item_key TEXT NOT NULL, gathered INTEGER NOT NULL DEFAULT 0,
 crafted_t2 INTEGER NOT NULL DEFAULT 0, crafted_t3 INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(game_date,animal_id,item_key)
);
ALTER TABLE garden_plots ADD COLUMN IF NOT EXISTS version BIGINT NOT NULL DEFAULT 0;
-- Keep the recent-feeding context query off unrelated autonomous events.
DO $$ BEGIN
 IF to_regclass('world_events') IS NOT NULL THEN
 CREATE INDEX IF NOT EXISTS world_events_recent_feed_idx
 ON world_events(ts) INCLUDE (target_id, actor_id)
 WHERE action IN ('visitor_feed','feed');
 END IF;
END $$;
-- Keep the new-agent scan on born animal IDs before probing personas.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='animals'::regclass
            AND attname='birth_status' AND NOT attisdropped) THEN
 CREATE INDEX IF NOT EXISTS animals_born_id_idx ON animals(id) WHERE birth_status='born';
 END IF;
END $$;
COMMIT;
