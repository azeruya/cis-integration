
BEGIN;

-- =========================================================
-- 1. Prevent concurrent writes during this migration
-- =========================================================

LOCK TABLE adt_events
IN SHARE ROW EXCLUSIVE MODE;

LOCK TABLE integration_outbox
IN ACCESS EXCLUSIVE MODE;


-- =========================================================
-- 2. Add delivery ordering and claiming columns
-- =========================================================

ALTER TABLE integration_outbox
    ADD COLUMN patient_id UUID,
    ADD COLUMN delivery_sequence BIGINT,
    ADD COLUMN claimed_by TEXT,
    ADD COLUMN claimed_at TIMESTAMPTZ,
    ADD COLUMN claim_token UUID;


-- =========================================================
-- 3. Create delivery sequence
-- =========================================================

CREATE SEQUENCE integration_outbox_delivery_seq
    AS BIGINT
    START WITH 1
    INCREMENT BY 1
    CACHE 1
    NO CYCLE;

ALTER SEQUENCE integration_outbox_delivery_seq
    OWNED BY integration_outbox.delivery_sequence;


-- =========================================================
-- 4. Backfill existing canonical patient identifiers
-- =========================================================

UPDATE integration_outbox io
SET patient_id = ae.patient_id
FROM adt_events ae
WHERE io.adt_event_id = ae.adt_event_id;


-- =========================================================
-- 5. Validate existing Mindray ADT records
-- =========================================================

DO $$
BEGIN

    IF EXISTS (
        SELECT 1
        FROM integration_outbox io
        LEFT JOIN adt_events ae
            ON ae.adt_event_id = io.adt_event_id
        WHERE io.destination_system = 'MINDRAY'
          AND io.message_type IN (
              'ADT^A01',
              'ADT^A02',
              'ADT^A03',
              'ADT^A08'
          )
          AND (
              io.patient_id IS NULL
              OR ae.processing_status
                  IS DISTINCT FROM 'processed'
              OR io.event_snapshot IS NULL
              OR (
                  io.event_snapshot
                  #>> '{patient,patient_id}'
              ) IS DISTINCT FROM io.patient_id::text
          )
    ) THEN

        RAISE EXCEPTION
            'Existing Mindray ADT records require reconciliation';

    END IF;

    -- Do not invent a historical order for records
    -- belonging to the same patient with tied timestamps.

    IF EXISTS (
        SELECT 1
        FROM integration_outbox
        WHERE patient_id IS NOT NULL
        GROUP BY
            destination_system,
            patient_id,
            created_at
        HAVING COUNT(*) > 1
    ) THEN

        RAISE EXCEPTION
            'Ambiguous historical outbox ordering';

    END IF;

    -- There is no active delivery worker yet.
    -- Existing in-flight messages must be reviewed first.

    IF EXISTS (
        SELECT 1
        FROM integration_outbox
        WHERE status IN ('sending', 'sent')
    ) THEN

        RAISE EXCEPTION
            'Existing in-flight messages require reconciliation';

    END IF;

END;
$$;


-- =========================================================
-- 6. Backfill delivery sequence for existing test records
-- =========================================================

WITH ordered_records AS (

    SELECT
        outbox_id,

        ROW_NUMBER() OVER (
            ORDER BY created_at, outbox_id
        ) AS sequence_number

    FROM integration_outbox

)

UPDATE integration_outbox io

SET delivery_sequence = ordered.sequence_number

FROM ordered_records ordered

WHERE io.outbox_id = ordered.outbox_id;


-- =========================================================
-- 7. Synchronize the sequence with existing records
-- =========================================================

SELECT setval(
    'integration_outbox_delivery_seq',

    COALESCE(
        MAX(delivery_sequence),
        1
    ),

    MAX(delivery_sequence) IS NOT NULL

)
FROM integration_outbox;


-- =========================================================
-- 8. Add constraints
-- =========================================================

ALTER TABLE integration_outbox

    ALTER COLUMN delivery_sequence SET NOT NULL,

    ADD CONSTRAINT integration_outbox_patient_id_fkey
        FOREIGN KEY (patient_id)
        REFERENCES patients(patient_id),

    ADD CONSTRAINT integration_outbox_delivery_seq_key
        UNIQUE (delivery_sequence),

    ADD CONSTRAINT integration_outbox_delivery_seq_check
        CHECK (delivery_sequence > 0),

    ADD CONSTRAINT integration_outbox_adt_patient_check
        CHECK (
            destination_system <> 'MINDRAY'
            OR message_type NOT IN (
                'ADT^A01',
                'ADT^A02',
                'ADT^A03',
                'ADT^A08'
            )
            OR patient_id IS NOT NULL
        ),

    ADD CONSTRAINT integration_outbox_claim_metadata_check
        CHECK (
            (
                claimed_by IS NULL
                AND claimed_at IS NULL
                AND claim_token IS NULL
            )
            OR
            (
                claimed_by IS NOT NULL
                AND length(btrim(claimed_by)) > 0
                AND claimed_at IS NOT NULL
                AND claim_token IS NOT NULL
            )
        );


-- =========================================================
-- 9. Add delivery indexes
-- =========================================================

CREATE INDEX idx_outbox_patient_delivery_order

ON integration_outbox (
    destination_system,
    patient_id,
    delivery_sequence
);


CREATE INDEX idx_outbox_unresolved_predecessor

ON integration_outbox (
    destination_system,
    patient_id,
    delivery_sequence
)

WHERE status <> 'acknowledged';


CREATE INDEX idx_outbox_claim_candidate

ON integration_outbox (
    destination_system,
    next_attempt_at,
    delivery_sequence
)

WHERE status IN ('pending', 'retry');


CREATE UNIQUE INDEX uq_outbox_claim_token

ON integration_outbox (
    claim_token
)

WHERE claim_token IS NOT NULL;


-- =========================================================
-- 10. Automatic patient and sequence assignment
-- =========================================================

CREATE FUNCTION assign_outbox_delivery_metadata()

RETURNS TRIGGER

LANGUAGE plpgsql

AS $$

DECLARE

    snapshot_patient_id UUID;

BEGIN

    -- Automatically extract canonical patient identity
    -- from our immutable ADT snapshot.

    IF NEW.destination_system = 'MINDRAY'

       AND NEW.message_type IN (
           'ADT^A01',
           'ADT^A02',
           'ADT^A03',
           'ADT^A08'
       )

    THEN

        snapshot_patient_id := (
            NEW.event_snapshot
            #>> '{patient,patient_id}'
        )::UUID;

        IF snapshot_patient_id IS NULL THEN

            RAISE EXCEPTION
                'Mindray ADT outbox requires a patient ID';

        END IF;

        IF NEW.patient_id IS NOT NULL

           AND NEW.patient_id <> snapshot_patient_id

        THEN

            RAISE EXCEPTION
                'Outbox patient does not match snapshot';

        END IF;

        NEW.patient_id := snapshot_patient_id;

    END IF;


    -- The caller must not provide its own ordering value.

    IF NEW.delivery_sequence IS NOT NULL THEN

        RAISE EXCEPTION
            'Delivery sequence is assigned automatically';

    END IF;


    -- Existing ADT processing holds its patient identity
    -- lock when this insertion takes place.

    NEW.delivery_sequence := nextval(
        'integration_outbox_delivery_seq'
    );

    RETURN NEW;

END;

$$;


CREATE TRIGGER trg_assign_outbox_delivery_metadata

BEFORE INSERT ON integration_outbox

FOR EACH ROW

EXECUTE FUNCTION assign_outbox_delivery_metadata();


-- =========================================================
-- 11. Protect delivery identity and ordering
-- =========================================================

CREATE FUNCTION protect_outbox_delivery_metadata()

RETURNS TRIGGER

LANGUAGE plpgsql

AS $$

BEGIN

    IF NEW.patient_id
       IS DISTINCT FROM OLD.patient_id

       OR NEW.delivery_sequence
       IS DISTINCT FROM OLD.delivery_sequence

    THEN

        RAISE EXCEPTION
            'Outbox delivery identity and order are immutable';

    END IF;

    RETURN NEW;

END;

$$;


CREATE TRIGGER trg_protect_outbox_delivery_metadata

BEFORE UPDATE ON integration_outbox

FOR EACH ROW

EXECUTE FUNCTION protect_outbox_delivery_metadata();


COMMIT;
