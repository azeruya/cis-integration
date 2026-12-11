
-- =========================================================
-- Migration 010: Decoded HL7 observation values
-- =========================================================

ALTER TABLE observations

ADD COLUMN value_decode_status TEXT,

ADD COLUMN value_decode_reason TEXT,

ADD COLUMN value_decoded JSONB;


-- =========================================================
-- Supported decoding statuses
-- =========================================================

ALTER TABLE observations

ADD CONSTRAINT observations_value_decode_status_check

CHECK (
    value_decode_status IS NULL

    OR value_decode_status IN (
        'decoded',
        'missing',
        'invalid',
        'unsupported'
    )
);


-- =========================================================
-- Decoded value consistency
-- =========================================================

ALTER TABLE observations

ADD CONSTRAINT observations_value_decoded_consistency_check

CHECK (
    (
        value_decode_status IS NULL

        AND value_decode_reason IS NULL

        AND value_decoded IS NULL
    )

    OR

    (
        value_decode_status IS NOT NULL

        AND value_decode_status = 'decoded'

        AND value_decode_reason IS NULL

        AND value_decoded IS NOT NULL

        AND jsonb_typeof(value_decoded) = 'object'
    )

    OR

    (
        value_decode_status IS NOT NULL

        AND value_decode_status IN (
            'missing',
            'invalid',
            'unsupported'
        )

        AND value_decode_reason IS NOT NULL

        AND char_length(
            btrim(value_decode_reason)
        ) > 0

        AND value_decoded IS NULL
    )
);


-- =========================================================
-- Column documentation
-- =========================================================

COMMENT ON COLUMN observations.value_decode_status
IS 'Result of OBX-5 representation decoding. Does not establish clinical validity.';

COMMENT ON COLUMN observations.value_decode_reason
IS 'Reason an observation value could not be decoded.';

COMMENT ON COLUMN observations.value_decoded
IS 'Structured decoded representation of OBX-5. Original value remains in value_raw.';
