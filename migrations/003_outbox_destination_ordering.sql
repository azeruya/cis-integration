
BEGIN;

LOCK TABLE integration_outbox
IN ACCESS EXCLUSIVE MODE;


-- =========================================================
-- 1. Serialize Mindray outbox sequence allocation
-- =========================================================

CREATE FUNCTION lock_mindray_outbox_enqueue()

RETURNS TRIGGER

LANGUAGE plpgsql

AS $$

BEGIN

    IF NEW.destination_system = 'MINDRAY' THEN

        -- Reserved advisory lock namespace for
        -- Mindray outbound queue insertion.

        PERFORM pg_advisory_xact_lock(
            84003,
            1
        );

    END IF;

    RETURN NEW;

END;

$$;


-- PostgreSQL executes triggers of the same kind
-- in alphabetical name order.
--
-- This trigger must execute BEFORE:
-- trg_assign_outbox_delivery_metadata

CREATE TRIGGER trg_00_lock_mindray_outbox_enqueue

BEFORE INSERT ON integration_outbox

FOR EACH ROW

EXECUTE FUNCTION lock_mindray_outbox_enqueue();


-- =========================================================
-- 2. Efficient lookup of earliest unresolved message
-- =========================================================

CREATE INDEX idx_outbox_destination_head

ON integration_outbox (
    destination_system,
    delivery_sequence
)

WHERE status <> 'acknowledged';


COMMIT;
