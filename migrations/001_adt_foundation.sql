
BEGIN;

-- =========================================================
-- 1. Patient identifier uniqueness
-- =========================================================

CREATE UNIQUE INDEX uq_patient_identifiers_identity
ON patient_identifiers (
    identifier_value,
    assigning_authority,
    identifier_type
)
WHERE assigning_authority IS NOT NULL
  AND identifier_type IS NOT NULL;


-- =========================================================
-- 2. Admission facility scope and uniqueness
-- =========================================================

ALTER TABLE admissions
ADD COLUMN facility_code text;

CREATE UNIQUE INDEX uq_admissions_external_visit_scope
ON admissions (
    source_system,
    facility_code,
    external_visit_id
)
WHERE source_system IS NOT NULL
  AND facility_code IS NOT NULL
  AND external_visit_id IS NOT NULL;


-- =========================================================
-- 3. Inbound SIMRS ADT event records
-- =========================================================

CREATE TABLE adt_events (
    adt_event_id uuid PRIMARY KEY
        DEFAULT gen_random_uuid(),

    event_id text NOT NULL,

    event_type text NOT NULL,

    source_system text NOT NULL,

    facility_code text NOT NULL,

    occurred_at timestamptz NOT NULL,

    received_at timestamptz NOT NULL
        DEFAULT now(),

    payload jsonb NOT NULL,

    payload_hash text NOT NULL,

    patient_id uuid
        REFERENCES patients(patient_id),

    admission_id uuid
        REFERENCES admissions(admission_id),

    processing_status text NOT NULL
        DEFAULT 'received',

    processed_at timestamptz,

    error_detail text,

    CONSTRAINT uq_adt_events_source_event
        UNIQUE (
            source_system,
            facility_code,
            event_id
        ),

    CONSTRAINT adt_events_type_check
        CHECK (
            event_type IN (
                'ADMISSION',
                'TRANSFER',
                'DISCHARGE',
                'PATIENT_UPDATE'
            )
        ),

    CONSTRAINT adt_events_status_check
        CHECK (
            processing_status IN (
                'received',
                'processing',
                'processed',
                'failed',
                'needs_reconciliation'
            )
        )
);

CREATE INDEX idx_adt_events_patient
ON adt_events (patient_id);

CREATE INDEX idx_adt_events_admission
ON adt_events (admission_id, occurred_at);

CREATE INDEX idx_adt_events_status
ON adt_events (
    processing_status,
    received_at
);


-- =========================================================
-- 4. Extend the existing integration outbox
-- =========================================================

ALTER TABLE integration_outbox
ADD COLUMN adt_event_id uuid
    REFERENCES adt_events(adt_event_id),

ADD COLUMN admission_id uuid
    REFERENCES admissions(admission_id),

ADD COLUMN event_snapshot jsonb,

ADD COLUMN ack_code text,

ADD COLUMN ack_message text,

ADD COLUMN sent_at timestamptz;


-- The final HL7 wire payload may not exist yet.
-- Phase 7 will generate it from event_snapshot.

ALTER TABLE integration_outbox
ALTER COLUMN payload DROP NOT NULL;

ALTER TABLE integration_outbox
ADD CONSTRAINT integration_outbox_content_check
CHECK (
    payload IS NOT NULL
    OR event_snapshot IS NOT NULL
);


-- =========================================================
-- 5. Extend outbox processing statuses
-- =========================================================

ALTER TABLE integration_outbox
DROP CONSTRAINT integration_outbox_status_check;

ALTER TABLE integration_outbox
ADD CONSTRAINT integration_outbox_status_check
CHECK (
    status IN (
        'pending',
        'sending',
        'sent',
        'acknowledged',
        'retry',
        'failed',
        'needs_reconciliation'
    )
);


-- Prevent duplicate logical outbound messages
-- for the same event, destination and message type.

CREATE UNIQUE INDEX uq_outbox_adt_event
ON integration_outbox (
    adt_event_id,
    destination_system,
    message_type
)
WHERE adt_event_id IS NOT NULL;


CREATE UNIQUE INDEX uq_outbox_message_control
ON integration_outbox (
    destination_system,
    message_control_id
)
WHERE message_control_id IS NOT NULL;


CREATE INDEX idx_outbox_admission
ON integration_outbox (
    admission_id,
    created_at
);


COMMIT;
