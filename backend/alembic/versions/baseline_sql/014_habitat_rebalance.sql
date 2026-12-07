-- Movement/state repair is performed by the runtime, never by this data migration.
UPDATE animals SET habitat = '雨林' WHERE id = 115 AND habitat IS DISTINCT FROM '雨林';
UPDATE animals SET habitat = '草原' WHERE id = 116 AND habitat IS DISTINCT FROM '草原';

-- Some installations have a habitat column in the custom catalogue, others do not.
-- Empty catalogue habitats are deliberately left untouched.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema='public' AND table_name='custom_species' AND column_name='habitat') THEN
        EXECUTE $sql$
            UPDATE custom_species c SET habitat = a.habitat
            FROM animals a
            WHERE a.id IN (115,116) AND a.custom_species_id=c.id
              AND c.habitat IS NOT NULL AND c.habitat <> ''
              AND c.habitat IS DISTINCT FROM a.habitat
        $sql$;
    END IF;
END $$;
