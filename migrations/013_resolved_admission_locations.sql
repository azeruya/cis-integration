BEGIN;

-- Restore resolved admission location columns that exist
-- in cis_db_schema.sql but were missing from the
-- baseline migration sequence.

ALTER TABLE public.observation_groups
ADD COLUMN IF NOT EXISTS resolved_admission_location_id uuid;

ALTER TABLE public.observations
ADD COLUMN IF NOT EXISTS resolved_admission_location_id uuid;


-- Restore foreign key constraints.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.observation_groups'::regclass
          AND conname =
              'observation_groups_resolved_admission_location_id_fkey'
    ) THEN
        ALTER TABLE public.observation_groups
        ADD CONSTRAINT
            observation_groups_resolved_admission_location_id_fkey
        FOREIGN KEY (resolved_admission_location_id)
        REFERENCES public.admission_locations(admission_location_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.observations'::regclass
          AND conname =
              'observations_resolved_admission_location_id_fkey'
    ) THEN
        ALTER TABLE public.observations
        ADD CONSTRAINT
            observations_resolved_admission_location_id_fkey
        FOREIGN KEY (resolved_admission_location_id)
        REFERENCES public.admission_locations(admission_location_id);
    END IF;
END
$$;


-- Restore lookup indexes.

CREATE INDEX IF NOT EXISTS
    idx_observation_groups_resolved_location
ON public.observation_groups (resolved_admission_location_id);

CREATE INDEX IF NOT EXISTS
    idx_observations_resolved_location
ON public.observations (resolved_admission_location_id);

COMMIT;