BEGIN;
SELECT pg_advisory_xact_lock(1120015);
ALTER TABLE animals ADD COLUMN IF NOT EXISTS exp INTEGER NOT NULL DEFAULT 0;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS level INTEGER NOT NULL DEFAULT 1;
CREATE TABLE IF NOT EXISTS exp_events (
 id BIGSERIAL PRIMARY KEY,
 animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 game_date DATE NOT NULL,
 source TEXT NOT NULL,
 amount INTEGER NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_exp_events_animal_date ON exp_events(animal_id, game_date);
-- Counters survive audit retention, so pruning cannot reopen a daily allowance.
CREATE TABLE IF NOT EXISTS exp_daily (
 animal_id BIGINT NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
 game_date DATE NOT NULL,
 source TEXT NOT NULL,
 amount INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(animal_id, game_date, source)
);
-- A durable marker makes backfill idempotent even after exp_events are pruned.
CREATE TABLE IF NOT EXISTS growth_backfills (
 animal_id BIGINT PRIMARY KEY REFERENCES animals(id) ON DELETE CASCADE
);
-- Startup replays migration files: only the initial population is eligible.
CREATE TABLE IF NOT EXISTS growth_initialization (
 id INTEGER PRIMARY KEY CHECK(id=1)
);
WITH clock AS (
 SELECT DATE '2026-01-01' + floor((extract(epoch FROM now())-1767225600)*12/86400)::int AS day
), candidates AS (
 SELECT a.id, c.day, LEAST(3000, GREATEST(0, c.day -
 (DATE '2026-01-01' + floor((extract(epoch FROM a.created_at)-1767225600)*12/86400)::int))*8
 + (SELECT count(*)::int*2 FROM relationships r WHERE r.a_id=a.id OR r.b_id=a.id)) AS amount
 FROM animals a CROSS JOIN clock c WHERE a.exp=0
 AND NOT EXISTS (SELECT 1 FROM growth_initialization WHERE id=1)
 AND NOT EXISTS (SELECT 1 FROM growth_backfills b WHERE b.animal_id=a.id)
), marked AS (
 INSERT INTO growth_backfills SELECT id FROM candidates ON CONFLICT DO NOTHING RETURNING animal_id
), updated AS (
 UPDATE animals a SET exp=c.amount,level=LEAST(20,floor(sqrt(c.amount::numeric/50))::int+1)
 FROM candidates c JOIN marked m ON m.animal_id=c.id WHERE a.id=c.id
 RETURNING a.id,c.day,c.amount
)
INSERT INTO exp_events(animal_id,game_date,source,amount) SELECT id,day,'backfill',amount FROM updated;
INSERT INTO growth_initialization(id) VALUES(1) ON CONFLICT DO NOTHING;
COMMIT;
