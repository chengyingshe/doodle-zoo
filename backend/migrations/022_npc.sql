BEGIN;
SELECT pg_advisory_xact_lock(1150022);
CREATE TABLE IF NOT EXISTS npc_rounds (
  game_day date NOT NULL,
  role text NOT NULL CHECK (role IN ('keeper','vet')),
  slot smallint NOT NULL,
  animal_id bigint,
  PRIMARY KEY(game_day, role, slot)
);
CREATE TABLE IF NOT EXISTS npc_director_jobs (
  game_day date NOT NULL,
  kind text NOT NULL CHECK (kind IN ('briefing','comment')),
  event_id bigint NOT NULL,
  hhmm varchar(5) NOT NULL,
  label text NOT NULL DEFAULT '',
  started boolean NOT NULL DEFAULT false,
  finished boolean NOT NULL DEFAULT false,
  PRIMARY KEY(game_day, kind, event_id)
);
CREATE INDEX IF NOT EXISTS npc_director_pending ON npc_director_jobs(game_day,hhmm) WHERE NOT finished;
CREATE TABLE IF NOT EXISTS npc_ai_quota (
  real_day date NOT NULL,
  scope text NOT NULL,
  used integer NOT NULL,
  PRIMARY KEY(real_day, scope)
);
CREATE TABLE IF NOT EXISTS npc_ai_audit (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  kind text NOT NULL CHECK (kind IN ('briefing','comment','chat')),
  attempted boolean NOT NULL,
  prompt_tokens integer,
  completion_tokens integer,
  fallback boolean NOT NULL DEFAULT true,
  reason text NOT NULL
);
CREATE INDEX IF NOT EXISTS npc_ai_audit_time ON npc_ai_audit(started_at);
CREATE INDEX IF NOT EXISTS interaction_events_npc_today ON interaction_events(game_day,actor_id,id DESC) WHERE actor_type='npc';
COMMIT;
