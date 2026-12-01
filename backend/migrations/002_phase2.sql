BEGIN;

CREATE TABLE IF NOT EXISTS birth_jobs (
  animal_id bigint PRIMARY KEY REFERENCES animals(id) ON DELETE CASCADE,
  analysis_status text NOT NULL DEFAULT 'pending',
  frames_status text NOT NULL DEFAULT 'pending',
  relationships_status text NOT NULL DEFAULT 'pending',
  frame_attempts integer NOT NULL DEFAULT 0,
  relationship_attempts integer NOT NULL DEFAULT 0,
  errors jsonb NOT NULL DEFAULT '{}'::jsonb,
  usage jsonb NOT NULL DEFAULT '{}'::jsonb,
  started_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS agent_states (
  animal_id bigint PRIMARY KEY REFERENCES animals(id) ON DELETE CASCADE,
  state jsonb NOT NULL DEFAULT '{}'::jsonb,
  usage jsonb NOT NULL DEFAULT '{"calls":0,"input_tokens":0,"output_tokens":0}'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS world_events_ts_idx ON world_events(ts DESC);
CREATE INDEX IF NOT EXISTS relationships_b_idx ON relationships(b_id);

COMMIT;
