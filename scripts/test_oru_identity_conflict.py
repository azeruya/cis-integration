import asyncio

from scripts.send_test_oru import (
    build_oru_message,
    send_oru,
)


def extract_ack(ack, expected_control_id):
    segments = [
        segment.split("|")
        for segment in ack.split("\r")
        if segment.startswith("MSA|")
    ]

    if len(segments) != 1:
        raise RuntimeError("Invalid ACK")

    fields = segments[0]

    if len(fields) < 3:
        raise RuntimeError("Incomplete ACK")

    if fields[2] != expected_control_id:
        raise RuntimeError("ACK control ID mismatch")

    return fields[1]


async def main():

    control_id = "FAILURE-ORU-001"

    original = build_oru_message(
        control_id=control_id,
        observation_time="20261205090000+0700",
        bed="BED05",
        mrn="E2E-MRN-003",
        visit_number="E2E-REG-003",
        patient_name="Failure^Recovery^Test",
        dob="20020115",
    )

    # Change only the synthetic heart rate.
    # Keep the sender, MSH-10 and other fields unchanged.

    conflicting = original.replace(
        "|80|264864^MDC_DIM_BEAT_PER_MIN^MDC",
        "|95|264864^MDC_DIM_BEAT_PER_MIN^MDC",
        1,
    )

    if conflicting == original:
        raise RuntimeError(
            "Could not create conflicting payload"
        )

    scenarios = [
        ("Original message", original, "AA"),
        ("Conflicting message", conflicting, "AE"),
        ("Original retransmission", original, "AA"),
    ]

    for label, payload, expected in scenarios:

        ack = await send_oru(payload)

        actual = extract_ack(
            ack,
            control_id,
        )

        print(f"\n{label}")
        print(f"Expected ACK: {expected}")
        print(f"Actual ACK:   {actual}")

        assert actual == expected, (
            f"{label}: expected {expected}, got {actual}"
        )

    print("\nAll identity conflict scenarios passed.")


if __name__ == "__main__":
    asyncio.run(main())