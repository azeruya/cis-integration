BEGIN;

-- Support latest and historical clinical observation
-- retrieval using the verified encounter association.

CREATE INDEX
    idx_observation_groups_resolved_admission_time

ON observation_groups (
    resolved_admission_id,
    group_observed_at DESC,
    observation_group_id DESC
)

WHERE match_status = 'matched'
  AND resolved_admission_id IS NOT NULL
  AND group_observed_at IS NOT NULL;


COMMENT ON INDEX
    idx_observation_groups_resolved_admission_time

IS
    'Supports clinical observation retrieval using '
    'verified admission associations and observation time.';

COMMIT;