BEGIN;
SELECT pg_advisory_xact_lock(1130020);
-- Tick scans widen as exp/inventory upserts leave dead tuples on full pages.
-- Lower fillfactor and rewrite once so those updates stay HOT (no new index
-- entries, prunable chains) instead of bloating every index the tick reads.
-- Production replays migrations at startup, so the rewrite is guarded by the
-- stored fillfactor and runs only until it first lands.
DO $$ DECLARE r record; BEGIN
 FOR r IN SELECT c.relname AS tbl, i.relname AS idx, c.reloptions
   FROM pg_index x JOIN pg_class c ON c.oid=x.indrelid JOIN pg_class i ON i.oid=x.indexrelid
   JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE x.indisprimary AND n.nspname=current_schema()
     AND c.relname IN ('animals','animal_inventory_version','animal_inventory','attr_snapshots','sources','trees')
 LOOP
   IF r.reloptions IS NULL OR NOT (r.reloptions @> ARRAY['fillfactor=70']) THEN
     EXECUTE format('ALTER TABLE %I SET (fillfactor=70)', r.tbl);
     EXECUTE format('CLUSTER %I USING %I', r.tbl, r.idx);
   END IF;
 END LOOP;
END $$;
-- Born-animal metadata read (every tick) as an index-only scan.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='animals'::regclass
            AND attname='birth_status' AND NOT attisdropped) THEN
 CREATE INDEX IF NOT EXISTS animals_born_meta_idx ON animals(id)
   INCLUDE (name,species,species_label,diet,custom_foods,habitat,nocturnal,created_at)
   WHERE birth_status='born';
 END IF;
END $$;
-- Reconcile reads the inventory table every tick; inventory rows are
-- insert/delete only, so a covering index stays index-only. The version
-- table is read through its primary key instead: version is rewritten by
-- every mirror, and covering it would force non-HOT updates.
CREATE INDEX IF NOT EXISTS animal_inventory_cover_idx
  ON animal_inventory(animal_id,item_key,location) INCLUDE (qty);
-- The per-tick exp_events prune partitions by animal; keep it index-driven
-- as events accumulate.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='exp_events'::regclass
            AND attname='id' AND NOT attisdropped) THEN
 CREATE INDEX IF NOT EXISTS exp_events_animal_id_idx ON exp_events(animal_id,id DESC);
 END IF;
END $$;
COMMIT;
