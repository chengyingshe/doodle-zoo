ALTER TABLE animals
  ALTER COLUMN species SET DEFAULT 'pending',
  ALTER COLUMN species_label SET DEFAULT '待识别',
  ALTER COLUMN habitat SET DEFAULT '',
  ADD COLUMN IF NOT EXISTS birth_status text NOT NULL DEFAULT 'born';

ALTER TABLE birth_jobs
  ADD COLUMN IF NOT EXISTS analysis_attempts integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS celery_task_id text,
  ADD COLUMN IF NOT EXISTS queued_at timestamptz;

ALTER TABLE world_events
  ADD COLUMN IF NOT EXISTS published_at timestamptz;

CREATE UNIQUE INDEX IF NOT EXISTS world_events_one_animal_born
  ON world_events(actor_id, action) WHERE action = 'animal_born';
