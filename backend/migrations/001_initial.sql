BEGIN;

CREATE TABLE IF NOT EXISTS meta (
  id integer PRIMARY KEY,
  next_id integer NOT NULL DEFAULT 1,
  next_custom_id integer NOT NULL DEFAULT 1,
  CONSTRAINT meta_singleton CHECK (id = 1)
);

CREATE TABLE IF NOT EXISTS animals (
  id bigint PRIMARY KEY,
  name text NOT NULL,
  species text NOT NULL,
  species_label text NOT NULL,
  habitat text NOT NULL,
  image_url text NOT NULL,
  frames jsonb,
  artist_name text NOT NULL DEFAULT '访客',
  device_id text,
  score integer NOT NULL DEFAULT 0,
  verdict text NOT NULL DEFAULT '',
  comment text NOT NULL DEFAULT '',
  suggestion text NOT NULL DEFAULT '',
  special_approval boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_fed_at timestamptz NOT NULL DEFAULT now(),
  satiety_updated_at timestamptz,
  satiety integer,
  affection integer NOT NULL DEFAULT 0,
  level integer NOT NULL DEFAULT 1,
  feed_count integer NOT NULL DEFAULT 0,
  play_count integer NOT NULL DEFAULT 0,
  rating_avg double precision,
  rating_count integer NOT NULL DEFAULT 0,
  ratings jsonb NOT NULL DEFAULT '{}'::jsonb,
  is_custom boolean NOT NULL DEFAULT false,
  custom_kind text,
  custom_description text,
  custom_foods text[],
  custom_species_id text,
  diet text,
  attrs jsonb NOT NULL DEFAULT '{}'::jsonb,
  traits jsonb NOT NULL DEFAULT '{}'::jsonb,
  image_key text
);

CREATE TABLE IF NOT EXISTS custom_species (
  id text PRIMARY KEY,
  label text NOT NULL,
  description text NOT NULL DEFAULT '',
  kind text NOT NULL,
  habitat text NOT NULL,
  foods text[] NOT NULL DEFAULT '{}',
  friendly_with text[] NOT NULL DEFAULT '{}',
  created_by text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS keeper_board (
  nickname text NOT NULL,
  points integer NOT NULL DEFAULT 0,
  week text NOT NULL,
  PRIMARY KEY (nickname, week)
);

CREATE TABLE IF NOT EXISTS devices (
  device_id text PRIMARY KEY,
  inventory jsonb NOT NULL DEFAULT '{"apple":3,"grass":2,"seed":1}'::jsonb,
  feed_count integer NOT NULL DEFAULT 0,
  rate_count integer NOT NULL DEFAULT 0,
  five_star_count integer NOT NULL DEFAULT 0,
  pick_count integer NOT NULL DEFAULT 0,
  play_count integer NOT NULL DEFAULT 0,
  soothe_count integer NOT NULL DEFAULT 0,
  keeper_points integer NOT NULL DEFAULT 0,
  achievements text[] NOT NULL DEFAULT '{}',
  tasks_date text NOT NULL DEFAULT '',
  tasks jsonb NOT NULL DEFAULT '{"feed":0,"rate":0,"play":0}'::jsonb,
  tasks_claimed text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS trees (
  id text PRIMARY KEY,
  apples integer NOT NULL DEFAULT 5,
  updated_at bigint NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  id text PRIMARY KEY,
  stock integer NOT NULL DEFAULT 5,
  updated_at bigint NOT NULL
);

CREATE TABLE IF NOT EXISTS personas (
  animal_id bigint PRIMARY KEY REFERENCES animals(id) ON DELETE CASCADE,
  diet text NOT NULL CHECK (diet IN ('食肉', '食草', '杂食')),
  traits_base jsonb NOT NULL DEFAULT '{}'::jsonb,
  traits_now jsonb NOT NULL DEFAULT '{}'::jsonb,
  attrs_base jsonb NOT NULL DEFAULT '{}'::jsonb,
  attrs_now jsonb NOT NULL DEFAULT '{}'::jsonb,
  backstory text NOT NULL DEFAULT '',
  voice text NOT NULL DEFAULT '',
  keeper_comment text NOT NULL DEFAULT '',
  source_image_key text NOT NULL,
  prompt_version text NOT NULL DEFAULT 'v1',
  rendered_prompt text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS relationships (
  a_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  b_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  kind text NOT NULL,
  affinity double precision NOT NULL DEFAULT 0 CHECK (affinity BETWEEN -1 AND 1),
  trust double precision NOT NULL DEFAULT 0 CHECK (trust BETWEEN 0 AND 1),
  summary text NOT NULL DEFAULT '',
  last_interaction_at timestamptz,
  PRIMARY KEY (a_id, b_id),
  CHECK (a_id < b_id)
);

CREATE TABLE IF NOT EXISTS world_events (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  actor_id bigint REFERENCES animals(id) ON DELETE SET NULL,
  action text NOT NULL,
  target_id bigint REFERENCES animals(id) ON DELETE SET NULL,
  speech text,
  delta jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS world_events_actor_ts_idx ON world_events(actor_id, ts DESC);
CREATE INDEX IF NOT EXISTS world_events_target_ts_idx ON world_events(target_id, ts DESC);

CREATE TABLE IF NOT EXISTS attr_snapshots (
  animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
  snapshot_date date NOT NULL,
  state jsonb NOT NULL DEFAULT '{}'::jsonb,
  traits_now jsonb NOT NULL DEFAULT '{}'::jsonb,
  attrs_now jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (animal_id, snapshot_date)
);

INSERT INTO meta (id, next_id, next_custom_id)
VALUES (1, 1, 1)
ON CONFLICT (id) DO UPDATE SET next_id = 1, next_custom_id = 1;

COMMIT;
