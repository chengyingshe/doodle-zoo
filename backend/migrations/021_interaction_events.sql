BEGIN;
SELECT pg_advisory_xact_lock(1140021);
CREATE TABLE IF NOT EXISTS interaction_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT now(),
  game_day date NOT NULL,
  game_hhmm varchar(5) NOT NULL,
  event_type text NOT NULL,
  actor_type text NOT NULL DEFAULT 'animal' CHECK (actor_type IN ('animal', 'npc')),
  actor_id bigint NOT NULL,
  target_id bigint,
  habitat text NOT NULL,
  template_key text NOT NULL,
  params jsonb NOT NULL DEFAULT '{}',
  affinity_delta double precision
);
CREATE INDEX IF NOT EXISTS interaction_events_actor_idx ON interaction_events(actor_id, id DESC);
CREATE INDEX IF NOT EXISTS interaction_events_target_idx ON interaction_events(target_id, id DESC) WHERE target_id IS NOT NULL;
COMMIT;
