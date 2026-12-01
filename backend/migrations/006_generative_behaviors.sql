BEGIN;

CREATE TABLE IF NOT EXISTS daily_plans (
  animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  plan_date date NOT NULL,
  plan jsonb NOT NULL DEFAULT '[]'::jsonb,
  source text NOT NULL DEFAULT 'rules' CHECK (source IN ('llm', 'rules')),
  usage jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (animal_id, plan_date)
);

CREATE TABLE IF NOT EXISTS animal_memories (
  id bigserial PRIMARY KEY,
  animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  event_id bigint REFERENCES world_events(id) ON DELETE SET NULL,
  happened_at timestamptz NOT NULL DEFAULT now(),
  importance integer NOT NULL DEFAULT 1 CHECK (importance BETWEEN 1 AND 10),
  content text NOT NULL,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (animal_id, event_id)
);
CREATE INDEX IF NOT EXISTS animal_memories_animal_time_idx
  ON animal_memories(animal_id, happened_at DESC);

CREATE TABLE IF NOT EXISTS animal_reflections (
  animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  reflection_date date NOT NULL,
  thought text NOT NULL,
  target_id bigint REFERENCES animals(id) ON DELETE SET NULL,
  impression text NOT NULL DEFAULT '',
  affinity_delta double precision NOT NULL DEFAULT 0,
  mood_delta double precision NOT NULL DEFAULT 0,
  source text NOT NULL DEFAULT 'rules' CHECK (source IN ('llm', 'rules')),
  usage jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (animal_id, reflection_date)
);

CREATE INDEX IF NOT EXISTS animal_reflections_animal_time_idx
  ON animal_reflections(animal_id, reflection_date DESC);

COMMIT;
