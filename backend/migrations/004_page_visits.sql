BEGIN;

CREATE TABLE IF NOT EXISTS page_visits (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  visitor_id text NOT NULL,
  path text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_page_visits_visitor_id
  ON page_visits(visitor_id);

CREATE INDEX IF NOT EXISTS ix_page_visits_created_at
  ON page_visits(created_at);

COMMIT;
