import argparse
import asyncio
import hashlib
import json
import os

from datetime import datetime, timezone
from pathlib import Path

from app.outbound.mllp import MLLPFrameDecoder


HOST = "127.0.0.1"
PORT = 2576


def inspect_admission(payload, expected_control_id):

    segments = payload.rstrip("\r").split("\r")

    msh = segments[0].split("|")

    if msh[0] != "MSH":

        raise ValueError("Missing MSH segment")

    if len(msh) < 12:

        raise ValueError("Incomplete MSH segment")

    if msh[8] != "ADT^A01":

        raise ValueError("Expected ADT admission")

    if msh[9] != expected_control_id:

        raise ValueError("Unexpected control ID")

    if msh[10] != "T":

        raise ValueError("Only test messages accepted")

    pid = next(
        segment.split("|")
        for segment in segments
        if segment.startswith("PID|")
    )

    pv1 = next(
        segment.split("|")
        for segment in segments
        if segment.startswith("PV1|")
    )

    mrn = pid[3].split("^")[0]

    visit_number = pv1[19]

    location = pv1[3]

    if not mrn.startswith("RECON-MRN-"):

        raise ValueError("Non-synthetic MRN rejected")

    if not visit_number.startswith("RECON-VISIT-"):

        raise ValueError("Non-synthetic visit rejected")

    if not location:

        raise ValueError("Missing patient location")

    return {
        "environment": "SYNTHETIC_TEST_ONLY",
        "application_status": "applied",
        "message_type": msh[8],
        "message_control_id": msh[9],
        "payload_fingerprint": hashlib.sha256(
            payload.encode("utf-8")
        ).hexdigest(),
        "patient_registry": {
            "mrn": mrn,
            "visit_number": visit_number,
            "location": location,
            "status": "active",
        },
        "applied_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }


def persist_application(evidence_path, record):

    # The evidence file represents our synthetic
    # receiving-system patient registry.
    #
    # Exclusive creation prevents accidental
    # reapplication to the same evidence file.

    with evidence_path.open(
        "x",
        encoding="utf-8",
    ) as file:

        json.dump(record, file, indent=2)

        file.flush()

        os.fsync(file.fileno())


async def handle_connection(
    reader,
    writer,
    expected_control_id,
    evidence_path,
):

    decoder = MLLPFrameDecoder()

    try:

        while True:

            chunk = await reader.read(4096)

            if not chunk:
                break

            frames = decoder.feed(chunk)

            for frame in frames:

                payload = (
                    frame.decode("utf-8")
                    if isinstance(frame, bytes)
                    else frame
                )

                record = inspect_admission(
                    payload,
                    expected_control_id,
                )

                persist_application(
                    evidence_path,
                    record,
                )

                print(
                    "Synthetic admission applied.",
                    flush=True,
                )

                print(
                    "Control ID:",
                    record["message_control_id"],
                    flush=True,
                )

                print(
                    "Evidence:",
                    evidence_path,
                    flush=True,
                )

                print(
                    "ACK intentionally withheld.",
                    flush=True,
                )

                # Do not send an ACK.
                # Wait for the outbound worker to
                # encounter its acknowledgement timeout.

    except Exception as exc:

        print(
            "Synthetic gateway rejected message:",
            type(exc).__name__,
            str(exc),
            flush=True,
        )

    finally:

        writer.close()

        await writer.wait_closed()


async def main(args):

    evidence_path = Path(args.evidence_file)

    if evidence_path.exists():

        raise RuntimeError(
            "Evidence file already exists. "
            "Use a new test-specific file."
        )

    async def handler(reader, writer):

        await handle_connection(
            reader,
            writer,
            args.expected_control_id,
            evidence_path,
        )

    server = await asyncio.start_server(
        handler,
        HOST,
        PORT,
    )

    print(
        f"Synthetic application gateway on "
        f"{HOST}:{PORT}",
        flush=True,
    )

    async with server:

        await server.serve_forever()


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--expected-control-id",
        required=True,
    )

    parser.add_argument(
        "--evidence-file",
        required=True,
    )

    args = parser.parse_args()

    try:

        asyncio.run(main(args))

    except KeyboardInterrupt:

        pass