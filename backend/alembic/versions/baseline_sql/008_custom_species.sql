DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='custom_species' AND column_name='id' AND data_type='text'
  ) AND NOT EXISTS (
    SELECT 1 FROM information_schema.tables
    WHERE table_schema='public' AND table_name='custom_species_legacy'
  ) THEN
    ALTER TABLE custom_species RENAME TO custom_species_legacy;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS custom_species (
  id bigserial PRIMARY KEY,
  label text NOT NULL,
  label_norm text NOT NULL UNIQUE,
  created_by_device text NOT NULL,
  created_by_user bigint NULL REFERENCES users(id) ON DELETE SET NULL,
  usage_count integer NOT NULL DEFAULT 0,
  is_disabled boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='animals' AND column_name='custom_species_id' AND data_type='text'
  ) THEN
    ALTER TABLE animals ALTER COLUMN custom_species_id TYPE bigint
      USING CASE WHEN custom_species_id ~ '^[0-9]+$' THEN custom_species_id::bigint ELSE NULL END;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname='animals_custom_species_id_fkey'
  ) THEN
    ALTER TABLE animals ADD CONSTRAINT animals_custom_species_id_fkey
      FOREIGN KEY (custom_species_id) REFERENCES custom_species(id) ON DELETE SET NULL;
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS custom_species_public_order
  ON custom_species(is_disabled, usage_count DESC, created_at DESC);
