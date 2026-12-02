BEGIN;
-- Quota is a device lifetime fact, not a count of surviving animals.
ALTER TABLE devices ADD COLUMN IF NOT EXISTS guest_created boolean NOT NULL DEFAULT false;
INSERT INTO devices(device_id,guest_created)
SELECT DISTINCT device_id,true FROM animals WHERE guest_created AND device_id IS NOT NULL
ON CONFLICT(device_id) DO UPDATE SET guest_created=true;
-- Durable cleanup survives storage/Redis outages after the DB deletion commits.
CREATE TABLE IF NOT EXISTS animal_deletions (
  animal_id bigint PRIMARY KEY,
  object_keys jsonb NOT NULL,
  event jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
