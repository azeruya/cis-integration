# Mindray HL7 Message Fixtures

## Purpose

These fixtures support regression testing of the CIS clinical observation pipeline using representative Mindray eGateway message structures.

## Technical reference

Mindray eGateway HL7 Reference Manual, version 35.0, H-046-002534-00.

Relevant sections:

- Section 4.3.1: Observation result messages.
- Section 4.3.1.1.1.6.2: OBX field definitions.
- Section 5.1: Parameter and containment definitions.
- Printed page 444: Continuous parameter message example.

## Fixture catalogue

| Fixture | Provenance | Test purpose |
|---|---|---|
| continuous_single_probe.hl7 | Adapted from documented continuous parameter structure | Structural OBXs, equipment inheritance and Fahrenheit conversion |
| continuous_dual_probe.hl7 | Adapted from documented multiple temperature channels | Competing temperature candidates |
| continuous_extended_metrics.hl7 | Adapted from documented SpO₂ and respiration channels | Supported and unsupported observations |
| invalid_metric.hl7 | Constructed negative scenario | Invalid clinical result handling |
| missing_equipment.hl7 | Constructed negative scenario | Missing equipment context |

## Normalization and adaptation

The fixtures use synthetic patient, visit, location and message identifiers. Their timestamps are fixed for deterministic testing.

Only selected observation segments from the documented structures are represented. These fixtures are not complete copies of vendor messages or actual hospital device captures.

Files are stored with one segment per line for readability. HL7 carriage-return separators and MLLP framing must be applied by the replay utility.

The test processing identifier is T.

## Expected clinical behavior

Structural observations describe device hierarchy and are not clinical measurements.

Equipment identifiers may be supplied on the first structural OBX and inherited by subsequent observations in the same containment system.

Unsupported observations must not be incorrectly mapped into supported API fields.

Invalid observations must not be returned as available numerical values.

Multiple competing temperature observations must remain ambiguous unless an explicitly approved source-selection policy exists.

## Restrictions

These fixtures are for local development and synthetic testing only.

They must not be transmitted to production hospital equipment.

Successful fixture processing does not establish actual hardware interoperability or clinical acceptance.

## Regeneration

Run:

`python -m scripts.build_mindray_fixtures`

Review fixture changes before committing them to Git.

## Fixture replay

The replay utility prepares an approved fixture for a synthetic CIS encounter while preserving its clinical content, device hierarchy, equipment identifiers and measurement units.

Run `python -m scripts.replay_mindray_fixture --help` to view its arguments.

The utility operates in dry-run mode by default. Actual transmission requires the `--send` flag.

Patient, visit and bed identifiers must use the designated FIXTURE prefixes.

Timestamp substitution preserves relative measurement timing at whole-second precision. Structural observations without timestamps remain unchanged.

Transmission is restricted to the local MLLP listener at 127.0.0.1:2575.

Before transmission, the operator must verify that the listener uses the isolated extended-development database and that the synthetic encounter exists.

An AA acknowledgement confirms message acceptance by CIS. It does not independently establish successful patient matching or clinical measurement eligibility. Those outcomes must be checked through database inspection and observation retrieval.

## Extended equipment and source-selection scenarios

| Fixture | Purpose |
|---|---|
| multiple_equipment.hl7 | Independent equipment contexts and return to a previously established containment system |
| missing_second_equipment.hl7 | Prevention of equipment identity inheritance between different systems |
| conflicting_equipment.hl7 | Invalidation of measurements associated with conflicting equipment identities |
| competing_sources.hl7 | Distinction between ECG and NIBP heart rates, and individual and averaged NIBP measurements |

These additional fixtures are constructed synthetic scenarios using documented Mindray parameter and containment definitions.

Relevant manual references include Section 5.1, the individual NIBP and average NIBP definitions, and the cardiac rate definitions.

An independently resolved equipment identifier does not automatically establish a verified clinical source mapping.

Unknown system-specific clinical paths remain unresolved. Equipment conflicts invalidate the associated containment system without deleting the original observations.

The basic vital-sign API selects the intended ECG heart rate and individual NIBP sources. Alternative measurements are retained but are not substituted for those fields.