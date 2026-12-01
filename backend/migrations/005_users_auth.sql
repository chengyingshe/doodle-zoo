BEGIN;

CREATE TABLE IF NOT EXISTS users (
  id bigint PRIMARY KEY,
  email text UNIQUE NOT NULL,
  password_hash text,
  nickname text NOT NULL DEFAULT '',
  avatar_url text,
  role text NOT NULL DEFAULT 'user',
  is_active boolean NOT NULL DEFAULT true,
  must_change_password boolean NOT NULL DEFAULT false,
  keeper_points integer NOT NULL DEFAULT 0,
  inventory jsonb NOT NULL DEFAULT '{"apple":3,"grass":2,"seed":1}'::jsonb,
  feed_count integer NOT NULL DEFAULT 0,
  rate_count integer NOT NULL DEFAULT 0,
  five_star_count integer NOT NULL DEFAULT 0,
  pick_count integer NOT NULL DEFAULT 0,
  play_count integer NOT NULL DEFAULT 0,
  soothe_count integer NOT NULL DEFAULT 0,
  achievements text[] NOT NULL DEFAULT '{}',
  tasks_date text NOT NULL DEFAULT '',
  tasks jsonb NOT NULL DEFAULT '{"feed":0,"rate":0,"play":0}'::jsonb,
  tasks_claimed text[] NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT users_role_check CHECK (role IN ('user', 'admin'))
);

CREATE TABLE IF NOT EXISTS oauth_accounts (
  id bigserial PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider text NOT NULL,
  provider_user_id text NOT NULL,
  provider_email text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(provider, provider_user_id),
  UNIQUE(user_id, provider)
);
CREATE INDEX IF NOT EXISTS oauth_accounts_user_idx ON oauth_accounts(user_id);

ALTER TABLE animals ADD COLUMN IF NOT EXISTS owner_user_id bigint REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS guest_created boolean NOT NULL DEFAULT false;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS guest_session_id text;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS guest_released boolean NOT NULL DEFAULT false;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS last_heartbeat_at timestamptz;
-- Upgrade databases briefly deployed with the old draft column without losing data.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='animals' AND column_name='ephemeral') THEN
    EXECUTE 'UPDATE animals SET guest_created=ephemeral WHERE ephemeral=true AND guest_created=false';
  END IF;
END $$;
CREATE INDEX IF NOT EXISTS animals_owner_user_idx ON animals(owner_user_id);
CREATE INDEX IF NOT EXISTS animals_guest_lifecycle_idx ON animals(guest_created, guest_released, last_heartbeat_at);
CREATE INDEX IF NOT EXISTS animals_device_idx ON animals(device_id);

COMMIT;
