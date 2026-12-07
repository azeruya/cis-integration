# Outbound ADT Reconciliation

## 1. Purpose

The outbound reconciliation mechanism provides controlled administrative recovery for ADT messages whose delivery outcomes are uncertain or require investigation.

The mechanism preserves destination-wide FIFO delivery ordering, prevents automatic retransmission of uncertain messages, and maintains an immutable reconciliation audit history.

## 2. Delivery Statuses

| Status | Description |
|---|---|
| pending | Waiting for delivery |
| sending | Claimed by an outbound worker |
| retry | Eligible for retransmission according to retry policy |
| acknowledged | A correlated HL7 AA acknowledgement was received |
| failed | Delivery failed and requires investigation |
| needs_reconciliation | Delivery outcome is uncertain or requires investigation |
| resolved | Gateway application was manually verified |
| sent | Legacy delivery status |

Only acknowledged and resolved deliveries are considered terminal states for successful queue progression.

A resolved delivery does not imply that an HL7 acknowledgement was received.

## 3. Administrative Commands

List unresolved reconciliation candidates:

```bash
DB_NAME=cis_db_delivery_test python -m app.outbound.reconcile list
```

Inspect a delivery and its reconciliation history:

```bash
DB_NAME=cis_db_delivery_test python -m app.outbound.reconcile inspect DELIVERY_SEQUENCE
```

The administrative CLI also supports confirm-applied and authorize-retry commands.

Mutation commands require explicit reconciliation enablement, supporting evidence, operator attestation and interactive confirmation.

## 4. Reconciliation Decisions

### 4.1 Confirm Applied

This decision is permitted when an authorized operator has verified that the receiving system successfully applied the intended ADT event.

The delivery transitions to resolved. The original message control ID, HL7 payload, attempt count and acknowledgement evidence are preserved.

The operation does not create a fabricated AA acknowledgement.

### 4.2 Authorize Retry

This decision is permitted when an authorized operator has verified that retransmission is safe.

The delivery transitions to retry while preserving the original HL7 payload, message control ID and attempt count.

Retransmission remains subject to the configured attempt limit and HL7 validation.

The current implementation restricts retry authorization when gateway receipt evidence has already been recorded.

### 4.3 Uncertain Outcome

If the actual gateway outcome cannot be determined, the delivery must remain unresolved.

Administrators must not bypass the queue, fabricate an acknowledgement or manually reset delivery statuses.

## 5. Audit History

Each successful administrative reconciliation creates a persistent audit record containing:

- Outbox identity
- Reconciliation decision
- Previous and resulting statuses
- Operator identity
- Reason and evidence reference
- Delivery attempt count
- Original message control ID
- SHA-256 payload fingerprint
- Previous acknowledgement and error information
- Reconciliation timestamp

Audit insertion and delivery state transition are performed atomically.

Database triggers prevent ordinary update, deletion and truncation of reconciliation audit records.

## 6. Safety Mechanisms

The reconciliation implementation includes:

- Explicit administrative enablement
- Local test database restrictions
- Effective operating system account identification
- Queue-head enforcement
- Active claim protection
- Stale decision protection
- Original payload fingerprint verification
- Stored HL7 validation before authorized retry
- Retry attempt limit enforcement
- Transactional audit recording
- Concurrent administrative decision protection

## 7. Testing

Automated testing covers service validation, PostgreSQL state transitions, audit immutability, transaction rollback, concurrent reconciliation, FIFO queue progression and administrative CLI behavior.

Local integration testing covers authorized retransmission and manually verified application using synthetic mock gateway scenarios.

These tests do not establish compatibility with the actual hospital Mindray gateway.

## 8. Deployment Limitations

The current reconciliation implementation is restricted to the local synthetic delivery testing database.

Before hospital deployment, the following must be established:

- Authorized administrative accounts and database permissions
- Hospital-approved evidence verification procedures
- Actual Mindray application and acknowledgement semantics
- Secure audit and evidence retention
- Operational monitoring and escalation procedures
- Recovery policies for explicit AE and AR responses
- Approved handling of exhausted retry limits

The operator identity and evidence attestation mechanisms used during development are not substitutes for production administrative authorization.

Synthetic test evidence must not be used to justify reconciliation of real clinical messages.