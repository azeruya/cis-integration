# CIS Location Management

## 1. Purpose

The CIS location management component maintains canonical patient location assignments and supports future translation between SIMRS and Mindray location identifiers.

## 2. Canonical Location Identity

A canonical location is identified by:

- Facility code
- Department code
- Room code (optional)
- Bed code

Location identity is independent of human-readable display names.

Canonical location codes are used for bed occupancy validation, historical location matching and admission lifecycle management.

## 3. Optional Location Names

The ADT API supports the following optional descriptive fields:

| Field | Type | Required |
|---|---|---|
| department_code | String | Yes |
| department_name | String | No |
| room_code | String | No |
| room_name | String | No |
| bed_code | String | Yes |
| bed_name | String | No |

Location names are limited to 255 characters. Leading and trailing whitespace is normalized, while empty names and embedded control characters are rejected.

Omitted or null names are permitted. Existing ADT payloads remain backward-compatible.

Location names are not used as substitutes for missing canonical identifiers.

## 4. Historical Location Persistence

Migration 006 introduces nullable department_name, room_name and bed_name columns in admission_locations.

Admission and transfer events persist the supplied names alongside canonical location codes.

A transfer closes the previous location assignment and creates a new historical record. The previous location's descriptive metadata is preserved.

Location names are not automatically inherited when a new location assignment omits them.

Discharge closes the existing location assignment without modifying its descriptive metadata.

A change in display name alone does not constitute a patient transfer.

## 5. Event Idempotency

ADT event hashing continues to use deterministic JSON normalization and SHA-256.

Optional fields omitted from a request remain excluded from normalized event payloads.

Existing requests without location names retain their original normalized representation.

Reusing an event ID with different location metadata is considered a payload conflict.

Under the existing normalization policy, an explicitly supplied null field is distinct from an omitted field.

## 6. Outbound Event Snapshots

New outbound ADT snapshots preserve canonical location codes and optional descriptive names.

Transfer snapshots contain both the previous and current location assignments.

Snapshot version 1 remains supported because the additional fields are optional descriptive metadata.

Existing historical snapshots and materialized HL7 payloads are not rewritten.

Location names do not change the generated HL7 PV1 location field.

## 7. Bidirectional Location Mapping

The location mapping foundation is implemented in app/mapping/location_mapper.py.

The component provides:

- Validated and immutable location identity objects.
- Explicit SIMRS-to-Mindray mappings.
- Explicit Mindray-to-SIMRS reverse mappings.
- Duplicate and ambiguous exact-key mapping detection.
- Facility-scoped location identities.
- Exact, case-sensitive identifier matching.
- Explicit errors for missing mappings.

Display-name matching and automatic identity fallback are not supported.

## 8. Current Integration Status

The mapping component is independently implemented and tested but is not yet activated in the outbound ADT or inbound ORU processing pipelines.

Actual hospital Mindray identifiers must be verified before activation.

The current implementation assumes one-to-one exact mappings within the configured source and gateway namespaces.

Missing-room ambiguity, gateway-specific namespaces, temporal mapping changes and historical observation resolution must be addressed before production activation.

## 9. Hospital Integration Requirements

The following must be established during hospital staging:

- Actual SIMRS department, room and bed inventory.
- Configured Mindray location identifiers.
- Verified physical bed and device associations.
- Approved persistent mapping configuration.
- Safe behavior for missing or ambiguous mappings.
- Historical mapping version management.
- Outbound and inbound mapping integration tests.
- Administrative authorization and mapping change procedures.

Existing materialized HL7 messages must not be regenerated automatically when location mappings change.

## 10. Testing

Phase 9.6 includes automated testing for optional location validation, event hash compatibility, database persistence, historical location preservation, outbound snapshot consistency, HL7 backward compatibility and bidirectional mapping.

Local synthetic tests do not establish compatibility with the actual hospital Mindray gateway.