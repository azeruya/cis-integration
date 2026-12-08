BEGIN;

-- =========================================================
-- 1. Add optional descriptive location metadata
-- =========================================================

ALTER TABLE admission_locations

    ADD COLUMN department_name TEXT,

    ADD COLUMN room_name TEXT,

    ADD COLUMN bed_name TEXT;


-- =========================================================
-- 2. Validate optional location names
-- =========================================================

ALTER TABLE admission_locations

    ADD CONSTRAINT admission_locations_department_name_check

        CHECK (
            department_name IS NULL
            OR (
                char_length(department_name)
                    BETWEEN 1 AND 255
                AND department_name = btrim(department_name)
                AND department_name !~ '[[:cntrl:]]'
            )
        ),

    ADD CONSTRAINT admission_locations_room_name_check

        CHECK (
            room_name IS NULL
            OR (
                char_length(room_name)
                    BETWEEN 1 AND 255
                AND room_name = btrim(room_name)
                AND room_name !~ '[[:cntrl:]]'
            )
        ),

    ADD CONSTRAINT admission_locations_bed_name_check

        CHECK (
            bed_name IS NULL
            OR (
                char_length(bed_name)
                    BETWEEN 1 AND 255
                AND bed_name = btrim(bed_name)
                AND bed_name !~ '[[:cntrl:]]'
            )
        );


-- =========================================================
-- 3. Document location metadata semantics
-- =========================================================

COMMENT ON COLUMN admission_locations.department_name IS
    'Optional department display name supplied by the source '
    'system. Not part of canonical location identity.';


COMMENT ON COLUMN admission_locations.room_name IS
    'Optional room display name supplied by the source '
    'system. Not part of canonical location identity.';


COMMENT ON COLUMN admission_locations.bed_name IS
    'Optional bed display name supplied by the source '
    'system. Not part of canonical location identity.';


COMMIT;