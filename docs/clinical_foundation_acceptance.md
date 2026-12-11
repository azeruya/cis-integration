# Clinical Mapping Foundation — Acceptance Record

## 1. Scope

Phase 9.9.2 establishes a source-aware clinical observation ingestion, interpretation, validation, aggregation and retrieval pipeline for Mindray eGateway integration.

Development branch: `feature/extended-clinical-data`

Test database: `cis_db_extended_test`

Technical reference: Mindray eGateway HL7 Reference Manual v35.0.

## 2. Supported clinical parameters

| Field | Observation code | Display unit |
|---|---|---|
| Heart rate | 147842 | bpm |
| SpO₂ | 150456 | % |
| Thoracic respiratory rate | 151578 | breaths/min |
| Systolic blood pressure | 150021 | mmHg |
| Diastolic blood pressure | 150022 | mmHg |
| Mean arterial pressure | 150023 | mmHg |
| Temperature | 150344 | Cel |
| Central venous pressure | 150087 | mmHg |

## 3. Implemented capabilities

- OBR service classification and parameter-message filtering.
- HL7 containment path interpretation.
- Equipment identity resolution and inheritance.
- Typed observation value decoding.
- Measurement-source identification.
- Unit validation and explicit temperature conversion.
- Clinical eligibility evaluation.
- Numerical JSON representation safety.
- Source-aware observation aggregation.
- Strict latest and historical observation retrieval.
- Preservation of the existing API response structure.

## 4. End-to-end verification

Test date: 9 December 2026.

Synthetic visit: `STRICT-REG-1F8EAE70E2BE`

| Verification | Observed result |
|---|---|
| Synthetic admission | 1 |
| Observation groups | 4 |
| Individual observations | 27 |
| Confirmed, decoded observations | 8 |
| Unconfirmed, decoded observations | 11 |
| Invalid observations | 8 |
| Explicit equipment identities | 4 |
| Inherited equipment identities | 23 |
| Patient-and-encounter matched groups | 4 |
| Pending outbound ADT messages | 1 |
| Outbound delivery attempts | 0 |

Verified scenarios include complete retrieval, partial retrieval, invalid measurement handling, recovery to valid measurements, duplicate replay, historical pagination and API authentication.

The synthetic observation groups produced the expected complete, partial, unavailable and complete record statuses respectively.

## 5. Result status interpretation

Mindray OBX-11:

- F: Valid, confirmed by user.
- R: Valid, unconfirmed.
- X: Invalid.

F and R observations may be returned when all other eligibility requirements are satisfied. X observations are retained for traceability but excluded from available numerical results.

The reported result status is evaluated independently from value decoding, abnormal flags, equipment context, units and encounter timestamps.

## 6. Safety decisions

- No automatic fallback to legacy mapping.
- No cross-group measurement aggregation.
- No arbitrary selection among competing eligible measurements.
- No implicit unit conversion.
- No equipment identity inheritance across unrelated containment systems.
- No numerical substitution for invalid measurements.
- No transmission of synthetic ADT messages to hospital equipment.

## 7. Remaining limitations

The following require additional development or hospital-side verification:

- Physical equipment registration and patient-device association.
- Actual Mindray device profiles and containment variations.
- Hospital clock synchronization and measurement freshness.
- Future-dated group selection and group-level timestamp policy.
- Cross-message correction and withdrawal handling.
- Cross-measurement coherence, including related blood pressure readings.
- Physiological plausibility policies.
- Clinical validation of confirmation and availability presentation in SIMRS.
- Production infrastructure, access control, monitoring and data protection.

The synthetic integration test does not establish clinical accuracy or production readiness.

## 8. Final regression

Full non-database regression: pending final checkpoint.

Extended database regression: pending final checkpoint.

Schema verification: pending final checkpoint.

## 9. Deployment status

Local extended-development implementation only.

The existing external SIMRS UAT environment remains unchanged.

Hospital equipment acceptance and production deployment have not been performed.