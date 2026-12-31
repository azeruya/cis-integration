BEGIN;

-- Restore the partial unique index required by inbound
-- HL7 message idempotency and ON CONFLICT handling.
--
-- This index exists in cis_db_schema.sql but was missing
-- from the baseline migration sequence.

CREATE UNIQUE INDEX IF NOT EXISTS
    uq_integration_messages_inbound_control
ON public.integration_messages (
    sending_application,
    sending_facility,
    message_control_id
)
WHERE direction = 'inbound'
  AND sending_application IS NOT NULL
  AND sending_facility IS NOT NULL
  AND message_control_id IS NOT NULL;

COMMIT;