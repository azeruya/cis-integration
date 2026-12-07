BEGIN;

-- =========================================================
-- 1. Prevent concurrent outbox changes during migration
-- =========================================================

LOCK TABLE integration_outbox
IN ACCESS EXCLUSIVE MODE;


-- =========================================================
-- 2. Extend delivery status constraint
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
            'needs_reconciliation',
            'resolved'
        )
    );


-- =========================================================
-- 3. Create reconciliation audit table
-- =========================================================

CREATE TABLE outbox_reconciliation_audit (

    reconciliation_id UUID
        PRIMARY KEY
        DEFAULT gen_random_uuid(),

    outbox_id UUID
        NOT NULL
        REFERENCES integration_outbox(outbox_id)
        ON DELETE RESTRICT,

    decision TEXT NOT NULL,

    previous_status TEXT NOT NULL,

    resulting_status TEXT NOT NULL,

    operator_identity TEXT NOT NULL,

    reason TEXT NOT NULL,

    evidence_reference TEXT NOT NULL,

    attempt_count INTEGER NOT NULL,

    message_control_id TEXT NOT NULL,

    payload_fingerprint TEXT NOT NULL,

    previous_ack_code TEXT,

    previous_last_error TEXT,

    created_at TIMESTAMPTZ
        NOT NULL
        DEFAULT NOW(),


    -- -----------------------------------------------------
    -- Supported reconciliation decisions
    -- -----------------------------------------------------

    CONSTRAINT outbox_reconciliation_decision_check
        CHECK (
            decision IN (
                'confirm_applied',
                'authorize_retry'
            )
        ),


    -- -----------------------------------------------------
    -- Only unresolved deliveries may be reconciled
    -- -----------------------------------------------------

    CONSTRAINT outbox_reconciliation_previous_status_check
        CHECK (
            previous_status IN (
                'needs_reconciliation',
                'failed'
            )
        ),


    -- -----------------------------------------------------
    -- Ensure decision and resulting status agree
    -- -----------------------------------------------------

    CONSTRAINT outbox_reconciliation_transition_check
        CHECK (
            (
                decision = 'confirm_applied'
                AND resulting_status = 'resolved'
            )
            OR
            (
                decision = 'authorize_retry'
                AND resulting_status = 'retry'
            )
        ),


    -- -----------------------------------------------------
    -- Require administrative identity and supporting evidence
    -- -----------------------------------------------------

    CONSTRAINT outbox_reconciliation_operator_check
        CHECK (
            length(btrim(operator_identity))
            BETWEEN 1 AND 128
        ),

    CONSTRAINT outbox_reconciliation_reason_check
        CHECK (
            length(btrim(reason))
            BETWEEN 1 AND 2000
        ),

    CONSTRAINT outbox_reconciliation_evidence_check
        CHECK (
            length(btrim(evidence_reference))
            BETWEEN 1 AND 2000
        ),


    -- -----------------------------------------------------
    -- Preserve the original delivery identity
    -- -----------------------------------------------------

    CONSTRAINT outbox_reconciliation_attempt_check
        CHECK (attempt_count >= 1),

    CONSTRAINT outbox_reconciliation_control_id_check
        CHECK (
            length(btrim(message_control_id)) > 0
        ),

    CONSTRAINT outbox_reconciliation_fingerprint_check
        CHECK (
            payload_fingerprint ~ '^[0-9a-f]{64}$'
        )

);


-- =========================================================
-- 4. Index reconciliation history
-- =========================================================

CREATE INDEX idx_outbox_reconciliation_history

ON outbox_reconciliation_audit (
    outbox_id,
    created_at DESC
);


-- =========================================================
-- 5. Protect reconciliation audit history
-- =========================================================

CREATE FUNCTION protect_outbox_reconciliation_audit()

RETURNS TRIGGER

LANGUAGE plpgsql

AS $$

BEGIN

    RAISE EXCEPTION
        'Outbox reconciliation audit records are immutable';

END;

$$;


CREATE TRIGGER trg_protect_outbox_reconciliation_audit

BEFORE UPDATE OR DELETE

ON outbox_reconciliation_audit

FOR EACH ROW

EXECUTE FUNCTION protect_outbox_reconciliation_audit();


CREATE TRIGGER trg_protect_outbox_reconciliation_truncate

BEFORE TRUNCATE

ON outbox_reconciliation_audit

FOR EACH STATEMENT

EXECUTE FUNCTION protect_outbox_reconciliation_audit();


-- =========================================================
-- 6. Document reconciliation semantics
-- =========================================================

COMMENT ON TABLE outbox_reconciliation_audit IS
    'Administrative decisions resolving uncertain or failed '
    'outbound deliveries. Audit history is append-only.';


COMMENT ON COLUMN outbox_reconciliation_audit.payload_fingerprint IS
    'SHA-256 hexadecimal fingerprint of the original HL7 payload.';


COMMENT ON COLUMN outbox_reconciliation_audit.operator_identity IS
    'Verified administrative identity responsible for the decision.';


COMMENT ON COLUMN outbox_reconciliation_audit.evidence_reference IS
    'Reference to evidence supporting the reconciliation decision. '
    'Avoid storing unnecessary patient information.';


COMMIT;