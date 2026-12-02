-- CIS / eGateway integration - initial PostgreSQL schema
-- Draft v1.0. Review identifiers, message profile, and deployment requirements
-- with the hospital and Mindray before production use.
--
-- PostgreSQL 14+ recommended. btree_gist is used for the location-history
-- exclusion constraint. gen_random_uuid() is available in modern PostgreSQL;
-- pgcrypto is enabled for compatibility with installations that require it.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- ---------------------------------------------------------------------------
-- 1. Core patient and identifier records
-- ---------------------------------------------------------------------------

CREATE TABLE patients (
    patient_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name    TEXT,
    date_of_birth   DATE,
    administrative_sex TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- An identifier is interpreted together with its assigning authority and
-- identifier type. Do not assume the identifier value alone is globally unique.
CREATE TABLE patient_identifiers (
    patient_identifier_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id            UUID NOT NULL REFERENCES patients(patient_id),
    identifier_value      TEXT NOT NULL,
    assigning_authority   TEXT,
    identifier_type       TEXT,
    is_primary            BOOLEAN NOT NULL DEFAULT FALSE,
    valid_from             TIMESTAMPTZ,
    valid_to               TIMESTAMPTZ,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from)
);

CREATE INDEX idx_patient_identifiers_lookup
    ON patient_identifiers
       (identifier_value, assigning_authority, identifier_type);

CREATE INDEX idx_patient_identifiers_patient
    ON patient_identifiers (patient_id);

-- ---------------------------------------------------------------------------
-- 2. Encounters / admissions
-- ---------------------------------------------------------------------------

CREATE TABLE admissions (
    admission_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id         UUID NOT NULL REFERENCES patients(patient_id),
    external_visit_id  TEXT,
    status             TEXT NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'discharged', 'cancelled')),
    admitted_at        TIMESTAMPTZ NOT NULL,
    discharged_at      TIMESTAMPTZ,
    source_system      TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (discharged_at IS NULL OR discharged_at >= admitted_at)
);

CREATE INDEX idx_admissions_patient_time
    ON admissions (patient_id, admitted_at DESC);

CREATE INDEX idx_admissions_external_visit
    ON admissions (external_visit_id)
    WHERE external_visit_id IS NOT NULL;

CREATE INDEX idx_admissions_active
    ON admissions (status, admitted_at)
    WHERE status = 'active';

-- ---------------------------------------------------------------------------
-- 3. Device inventory and historical encounter locations
-- ---------------------------------------------------------------------------

CREATE TABLE devices (
    device_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    device_identifier  TEXT,
    device_name        TEXT,
    mac_address        TEXT,
    manufacturer       TEXT,
    model              TEXT,
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_devices_mac_address
    ON devices (mac_address)
    WHERE mac_address IS NOT NULL;

-- Keep location values as received/normalized codes. A later version may
-- introduce normalized facility/department/room/bed reference tables.
CREATE TABLE admission_locations (
    admission_location_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    admission_id          UUID NOT NULL REFERENCES admissions(admission_id),
    facility_code         TEXT,
    department_code       TEXT,
    room_code             TEXT,
    bed_code              TEXT,
    device_id             UUID REFERENCES devices(device_id),
    device_mac_observed   TEXT,
    start_at              TIMESTAMPTZ NOT NULL,
    end_at                TIMESTAMPTZ,
    source_system         TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (end_at IS NULL OR end_at > start_at),

    -- A single encounter cannot have overlapping location assignments.
    -- Half-open ranges [start_at, end_at) avoid double matches at transfer time.
    EXCLUDE USING gist (
        admission_id WITH =,
        tstzrange(start_at, COALESCE(end_at, 'infinity'::timestamptz), '[)') WITH &&
    )
);

CREATE INDEX idx_admission_locations_time
    ON admission_locations (admission_id, start_at, end_at);

CREATE INDEX idx_admission_locations_location
    ON admission_locations
       (facility_code, department_code, room_code, bed_code, start_at, end_at);

CREATE INDEX idx_admission_locations_device_mac
    ON admission_locations (device_mac_observed)
    WHERE device_mac_observed IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 4. Integration message inbox / raw-message audit
-- ---------------------------------------------------------------------------

CREATE TABLE integration_messages (
    integration_message_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    direction               TEXT NOT NULL
                            CHECK (direction IN ('inbound', 'outbound')),
    source_system           TEXT,
    destination_system      TEXT,
    message_type            TEXT,
    message_control_id      TEXT,
    sending_application     TEXT,
    sending_facility        TEXT,
    receiving_application   TEXT,
    receiving_facility      TEXT,
    message_timestamp       TIMESTAMPTZ,
    raw_message             TEXT NOT NULL,
    processing_status       TEXT NOT NULL DEFAULT 'received'
                            CHECK (processing_status IN
                                ('received', 'processing', 'processed',
                                 'failed', 'needs_reconciliation')),
    ack_code                TEXT,
    ack_message             TEXT,
    received_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at            TIMESTAMPTZ,
    error_detail            TEXT
);

-- Message control IDs should be deduplicated in sender context, not assumed
-- globally unique across every system. This is a lookup index; confirm the
-- sender's uniqueness rules before adding a strict UNIQUE constraint.
CREATE INDEX idx_integration_messages_control_id
    ON integration_messages
       (source_system, sending_application, sending_facility, message_control_id)
    WHERE message_control_id IS NOT NULL;

CREATE INDEX idx_integration_messages_status
    ON integration_messages (processing_status, received_at);

-- ---------------------------------------------------------------------------
-- 5. OBR groups and OBX observations
-- ---------------------------------------------------------------------------

CREATE TABLE observation_groups (
    observation_group_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    integration_message_id UUID NOT NULL
                           REFERENCES integration_messages(integration_message_id),
    group_index             INTEGER NOT NULL,
    placer_order_number     TEXT,
    filler_order_number     TEXT,
    observation_code        TEXT,
    observation_text        TEXT,
    coding_system           TEXT,
    group_observed_at       TIMESTAMPTZ,

    -- Patient resolution and encounter association are kept separately.
    resolved_patient_id     UUID REFERENCES patients(patient_id),
    resolved_admission_id   UUID REFERENCES admissions(admission_id),
    admission_id            UUID REFERENCES admissions(admission_id),

    match_status            TEXT NOT NULL DEFAULT 'pending'
                            CHECK (match_status IN
                                ('pending', 'matched', 'unmatched',
                                 'ambiguous', 'conflict')),
    match_method            TEXT
                            CHECK (match_method IS NULL OR match_method IN
                                ('patient_and_encounter', 'patient_and_location',
                                 'location_only', 'manual', 'unmatched')),
    match_conflict          TEXT,
    match_details           JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (integration_message_id, group_index)
);

CREATE INDEX idx_observation_groups_admission
    ON observation_groups (admission_id, group_observed_at);

CREATE INDEX idx_observation_groups_match_status
    ON observation_groups (match_status, created_at);

CREATE TABLE observations (
    observation_id          BIGSERIAL PRIMARY KEY,
    observation_group_id    UUID NOT NULL
                            REFERENCES observation_groups(observation_group_id),
    obx_set_id              TEXT,
    observation_code        TEXT,
    observation_text        TEXT,
    coding_system           TEXT,
    sub_id                  TEXT,
    value_type              TEXT,
    value_raw               TEXT,
    value_numeric           NUMERIC,
    units_code              TEXT,
    units_text              TEXT,
    reference_range         TEXT,
    abnormal_flags          TEXT,
    result_status           TEXT,
    observed_at             TIMESTAMPTZ,
    equipment_instance_id   TEXT,
    observation_site        TEXT,
    raw_obx_segment         TEXT,
    received_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_observations_group
    ON observations (observation_group_id);

CREATE INDEX idx_observations_observed_at
    ON observations (observed_at);

CREATE INDEX idx_observations_code_time
    ON observations (observation_code, observed_at);

-- ---------------------------------------------------------------------------
-- 6. Outbound queue for CIS -> eGateway messages (used in later phase)
-- ---------------------------------------------------------------------------

CREATE TABLE integration_outbox (
    outbox_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    destination_system       TEXT NOT NULL,
    message_type             TEXT NOT NULL,
    message_control_id       TEXT,
    payload                  TEXT NOT NULL,
    status                   TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN
                                 ('pending', 'sending', 'sent', 'acknowledged',
                                  'retry', 'failed')),
    attempt_count            INTEGER NOT NULL DEFAULT 0,
    next_attempt_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_attempt_at          TIMESTAMPTZ,
    acknowledged_at          TIMESTAMPTZ,
    last_error               TEXT,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_integration_outbox_pending
    ON integration_outbox (status, next_attempt_at)
    WHERE status IN ('pending', 'retry');

-- ---------------------------------------------------------------------------
-- Implementation notes
-- ---------------------------------------------------------------------------
-- 1. PV1-19 is stored as external_visit_id only after its meaning is confirmed
--    with the hospital/Mindray. Do not assume it is BPJS SEP.
-- 2. PID-3 should be parsed into identifier_value, assigning_authority and
--    identifier_type. Preserve the original HL7 message regardless.
-- 3. PV1-3.9 MAC is device metadata/cross-check, not a patient key.
-- 4. Match historical location using observed_at and [start_at, end_at).
-- 5. Do not discard unmatched observations. Set match_status and retain them.
-- 6. Do not return a successful application ACK if durable message storage
--    failed. Confirm exact ACK semantics and framing with the eGateway profile.
-- 7. This schema is a starting point. Add hospital-specific constraints,
--    access controls, encryption, retention, backup and audit policies before
--    production use.
