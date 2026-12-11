
-- =========================================================
-- Migration 008: Additional HL7 observation metadata
-- Reference: Mindray eGateway HL7 Manual v35.0
-- =========================================================


-- OBR-8: Observation end timestamp
ALTER TABLE observation_groups

ADD COLUMN group_observation_end_at TIMESTAMPTZ;


-- Additional OBX metadata
ALTER TABLE observations

ADD COLUMN units_coding_system TEXT,

ADD COLUMN observation_method_raw TEXT,

ADD COLUMN observation_method_code TEXT,

ADD COLUMN observation_method_text TEXT,

ADD COLUMN observation_method_coding_system TEXT,

ADD COLUMN equipment_identifier_raw TEXT;


-- =========================================================
-- Column documentation
-- =========================================================

COMMENT ON COLUMN
    observation_groups.group_observation_end_at
IS
    'Observation end timestamp supplied in OBR-8. Particularly relevant for waveform intervals.';


COMMENT ON COLUMN
    observations.units_coding_system
IS
    'Primary unit coding system supplied in OBX-6.3.';


COMMENT ON COLUMN
    observations.observation_method_raw
IS
    'Original observation method field supplied in OBX-17.';


COMMENT ON COLUMN
    observations.observation_method_code
IS
    'Primary observation method identifier supplied in OBX-17.1.';


COMMENT ON COLUMN
    observations.observation_method_text
IS
    'Primary observation method text supplied in OBX-17.2. Mindray uses APERIODIC for aperiodic measurements.';


COMMENT ON COLUMN
    observations.observation_method_coding_system
IS
    'Primary observation method coding system supplied in OBX-17.3.';


COMMENT ON COLUMN
    observations.equipment_identifier_raw
IS
    'Equipment identifier explicitly supplied in OBX-18, before equipment inheritance or resolution.';
