BEGIN;

-- =========================================================
-- 1. Prevent concurrent outbox modifications
-- =========================================================

LOCK TABLE integration_outbox
IN ACCESS EXCLUSIVE MODE;


-- =========================================================
-- 2. Update destination-wide queue head index
-- =========================================================

DROP INDEX idx_outbox_destination_head;

CREATE INDEX idx_outbox_destination_head

ON integration_outbox (
    destination_system,
    delivery_sequence
)

WHERE status NOT IN (
    'acknowledged',
    'resolved'
);


-- =========================================================
-- 3. Update unresolved patient predecessor index
-- =========================================================

DROP INDEX idx_outbox_unresolved_predecessor;

CREATE INDEX idx_outbox_unresolved_predecessor

ON integration_outbox (
    destination_system,
    patient_id,
    delivery_sequence
)

WHERE status NOT IN (
    'acknowledged',
    'resolved'
);


COMMIT;