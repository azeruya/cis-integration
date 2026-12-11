
-- =========================================================
-- Migration 009: Equipment resolution metadata
-- =========================================================

ALTER TABLE observations

ADD COLUMN equipment_resolution_status TEXT,

ADD COLUMN equipment_identifier_type TEXT,

ADD COLUMN equipment_namespace TEXT,

ADD COLUMN equipment_device_type_hint TEXT,

ADD COLUMN containment_system_id TEXT,

ADD COLUMN containment_virtual_device_id TEXT,

ADD COLUMN containment_channel_id TEXT,

ADD COLUMN containment_metric_id TEXT,

ADD COLUMN containment_extension_id TEXT;


-- =========================================================
-- Equipment resolution status
-- =========================================================

ALTER TABLE observations

ADD CONSTRAINT observations_equipment_resolution_status_check

CHECK (
    equipment_resolution_status IS NULL

    OR equipment_resolution_status IN (
        'explicit',
        'inherited',
        'missing',
        'invalid_containment',
        'invalid_identifier',
        'conflict'
    )
);


-- =========================================================
-- Column documentation
-- =========================================================

COMMENT ON COLUMN observations.equipment_resolution_status
IS 'Result of message-local equipment identity resolution. Does not establish verified physical device association.';

COMMENT ON COLUMN observations.equipment_identifier_type
IS 'Resolved equipment identifier type, such as EUI-64 or DNS.';

COMMENT ON COLUMN observations.equipment_namespace
IS 'Namespace associated with the resolved equipment identifier.';

COMMENT ON COLUMN observations.equipment_device_type_hint
IS 'Device type hint supplied in OBX-18.2. Not independently verified.';

COMMENT ON COLUMN observations.containment_system_id
IS 'System component M of the parsed OBX-4 containment path.';

COMMENT ON COLUMN observations.containment_virtual_device_id
IS 'Virtual device component V of the parsed OBX-4 containment path.';

COMMENT ON COLUMN observations.containment_channel_id
IS 'Channel component C of the parsed OBX-4 containment path.';

COMMENT ON COLUMN observations.containment_metric_id
IS 'Metric component I of the parsed OBX-4 containment path.';

COMMENT ON COLUMN observations.containment_extension_id
IS 'Optional additional facet or specification component of OBX-4.';
