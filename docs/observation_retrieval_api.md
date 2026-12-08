# CIS–SIMRS Observation Retrieval API

**API version:** v1  
**Document version:** 1.0  
**Environment:** User Acceptance Testing (UAT)

## 1. Overview

The Clinical Information System (CIS) provides REST API endpoints for retrieving patient monitoring observations received through the Mindray eGateway HL7 interface.

SIMRS can retrieve the latest observation record or historical observation records using the patient's registration or visit number.

The UAT environment contains synthetic patient data and measurements only.

## 2. Connection Details

| Item | Specification |
|---|---|
| Protocol | HTTPS for external UAT |
| Data format | JSON |
| HTTP method | GET |
| Authentication | X-API-Key |
| API prefix | /api/v1 |
| Hospital timezone | Asia/Jakarta (UTC+7) |

The UAT base URL and API key will be provided separately.

All requests must include the following HTTP header:

`X-API-Key: YOUR_UAT_API_KEY`

## 3. Available Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /observations/{visit_number}/latest | Retrieve the latest eligible observation record |
| GET | /observations/{visit_number} | Retrieve historical observation records |

Both endpoints are relative to the /api/v1 prefix.

## 4. Latest Observation

**Endpoint**

GET /api/v1/observations/{visit_number}/latest

**Path parameter**

- visit_number: Patient registration or encounter number in SIMRS. Required.

**Example**

GET /api/v1/observations/ICU-DEMO-REG-001/latest

The endpoint returns one eligible observation group, selected according to clinical observation time rather than message arrival time.

Measurements from separate observation groups are not combined.

## 5. Historical Observations

**Endpoint**

GET /api/v1/observations/{visit_number}

**Query parameters**

| Parameter | Type | Required | Default |
|---|---|---|---|
| start_date | YYYY-MM-DD | Yes | — |
| end_date | YYYY-MM-DD | Yes | — |
| limit | Integer | No | 100 |
| offset | Integer | No | 0 |

**Example**

GET /api/v1/observations/ICU-DEMO-REG-001?start_date=2026-12-08&end_date=2026-12-08&limit=100&offset=0

The requested start and end dates are inclusive calendar dates interpreted using the configured hospital timezone.

The maximum date range is 31 calendar days. The maximum page size is 500 observation groups, and the maximum offset is 100,000.

Records are returned in chronological order.

## 6. Supported Clinical Parameters

| JSON field | Description | Unit | MDC identifier |
|---|---|---|---|
| heart_rate | ECG heart rate | bpm | 147842 |
| spo2 | Peripheral oxygen saturation | % | 150456 |
| respiratory_rate | Respiratory rate | breaths/min | 151562 |
| systolic_bp | Noninvasive systolic BP | mmHg | 150021 |
| diastolic_bp | Noninvasive diastolic BP | mmHg | 150022 |
| mean_arterial_pressure | Noninvasive mean BP | mmHg | 150023 |
| temperature | Generic temperature | Cel | 150344 |
| cvp | Mean central venous pressure | mmHg | 150087 |

The initial blood pressure fields represent noninvasive blood pressure. Invasive arterial pressure will be introduced separately.

Actual gateway parameter and measurement-channel configurations remain subject to hospital integration verification.

## 7. Observation Record Structure

Each observation record contains:

| Field | Description |
|---|---|
| observation_group_id | Unique observation group identifier, serialized as a string |
| visit_number | SIMRS registration number |
| observed_at | Observation group timestamp |
| received_at | Time the associated HL7 message was received |
| record_status | complete, partial or unavailable |
| location | Historical patient location, or null |
| location_status | resolved or unresolved |
| vital_signs | Numeric measurement values |
| units | Measurement units |
| measurements | Individual measurement metadata |
| summary | Availability counts |

### 7.1 Example Vital-Sign Values

The vital_signs object contains the following fields:

| Field | Example |
|---|---:|
| heart_rate | 80 |
| spo2 | 98 |
| respiratory_rate | 18 |
| systolic_bp | 120 |
| diastolic_bp | 78 |
| mean_arterial_pressure | 92 |
| temperature | 36.8 |
| cvp | 8 |

Values are returned as JSON numbers or null.

Missing or invalid measurements must not be interpreted as zero.

### 7.2 Location Information

The location object contains:

- admission_location_id
- facility_code
- department_code
- department_name
- room_code
- room_name
- bed_code
- bed_name

Location names are optional descriptive metadata. Historical location information refers to the observation group time, not necessarily the patient's current location.

### 7.3 Individual Measurement Metadata

Each parameter in the measurements object includes:

- status
- unit
- measurement_source
- observation_code
- coding_system
- candidate_count
- observation_id
- observed_at
- equipment_instance_id
- sub_id
- resolved_admission_location_id
- abnormal_flags
- result_status
- confirmed_by_user

SIMRS should use the individual measurement timestamp when displaying or importing a specific clinical measurement.

## 8. Measurement Availability

| Status | Meaning |
|---|---|
| available | A valid, unambiguous measurement is available |
| missing | No measurement was supplied for this parameter |
| invalid | A measurement was supplied but did not meet retrieval validation requirements |
| ambiguous | Multiple measurement candidates exist without an approved selection rule |

Unavailable measurement values are returned as null.

The overall record_status is complete when all eight parameters are available, partial when some are available, and unavailable when none are available.

A complete record does not imply simultaneous acquisition, normal physiological values or clinician confirmation.

## 9. Mindray Observation Confirmation

The API preserves the following supported Mindray result statuses:

| Result status | Meaning | confirmed_by_user |
|---|---|---|
| R | Valid, unconfirmed measurement | false |
| F | Valid measurement confirmed by a user | true |

Invalid measurements and measurements flagged as DEMO or INV are not returned as available clinical values.

SIMRS must not interpret an unconfirmed device measurement as a clinician-verified entry.

## 10. Historical Response and Pagination

The historical response contains:

- visit_number
- start_date
- end_date
- timezone
- pagination
- records

The pagination object contains:

| Field | Description |
|---|---|
| limit | Requested page size |
| offset | Requested starting position |
| returned | Number of records returned |
| has_more | Whether additional eligible records exist |
| next_offset | Offset for the next page, or null |
| offset_limit_reached | Whether the maximum supported offset prevents further pagination |

When next_offset is available, SIMRS may use it to request the next page.

A valid visit with no observations in the requested date range returns HTTP 200 with an empty records array.

Pagination operates on observation groups, not individual measurements. Concurrent or delayed incoming observations may change page boundaries between requests.

## 11. HTTP Response Codes

| HTTP status | Meaning |
|---|---|
| 200 | Successful retrieval |
| 401 | Missing or invalid API key |
| 404 | Admission not found, outside authorized scope, or no eligible latest observation |
| 422 | Invalid request, date range or pagination |
| 500 | Internal retrieval failure |
| 503 | Authentication or observation retrieval unavailable |

## 12. Timestamp Handling

Timestamps use ISO 8601 and include timezone information.

For example:

2026-12-08T05:00:00Z

represents the same instant as:

2026-12-08T12:00:00+07:00

Date-range queries are interpreted using Asia/Jakarta.

## 13. Clinical Data Integrity

CIS retrieves observations associated with verified patient encounters within the configured authorization scope.

Unmatched patient observations, conflicting patient identities and integrity-conflicted incoming messages are excluded.

Measurements are not automatically combined across observation groups, and missing values are not reconstructed from previous observations.

SIMRS should retain observation identifiers and timestamps when importing records to support duplicate detection and subsequent reconciliation.

A record previously retrieved may become ineligible following a later integrity conflict. Clinical correction and withdrawal workflows require further integration validation.

## 14. Security

API credentials must be stored securely on the SIMRS server and must not be embedded in public frontend code.

Patient identifiers and clinical information must not be recorded in unnecessary application logs or public debugging tools.

Successful observation responses use Cache-Control: no-store.

The UAT environment must not contain actual patient information.

## 15. Future Extensions

The following data categories are planned for subsequent hospital integration:

- Advanced invasive hemodynamic measurements.
- EtCO2 and additional respiratory measurements.
- Ventilator settings and measurements.
- Smart infusion and syringe pump data.
- Clinical alarms and alerts.
- Waveform snapshots.

These features are not included in the initial observation retrieval contract.

Their implementation depends on the installed Mindray equipment, gateway interfaces and verified HL7 export capabilities.