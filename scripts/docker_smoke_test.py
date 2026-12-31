import socket
import time
from datetime import datetime, timezone
from uuid import uuid4


def main():
    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d%H%M%S+0000"
    )
    token = uuid4().hex[:12]
    control_id = f"DOCKER-{token}"

    message = "\r".join([
        f"MSH|^~\\&|MINDRAY|HOSPITAL01|CIS|HOSPITAL01|{timestamp}||ORU^R01|{control_id}|P|2.5",
        f"PID|1||DOCKER-MRN-{token}^^^HOSPITAL01^PI||DOCKER^TEST",
        "PV1|1|I|ICU^ROOM1^BED1^HOSPITAL01",
        f"OBR|1||DOCKER-ORDER-{token}|VITALS^Vital Signs^L|||{timestamp}",
        "OBX|1|NM|147842^MDC_ECG_HEART_RATE^MDC||80|264864^MDC_DIM_BEAT_PER_MIN^MDC|||||F",
    ]) + "\r"

    payload = b"\x0b" + message.encode("utf-8") + b"\x1c\x0d"

    deadline = time.monotonic() + 30

    while True:
        try:
            sock = socket.create_connection(
                ("127.0.0.1", 12575), timeout=5
            )
            break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)

    with sock:
        sock.settimeout(10)
        sock.sendall(payload)

        response = b""

        while b"\x1c\x0d" not in response:
            chunk = sock.recv(4096)
            if not chunk:
                break
            response += chunk

    if b"\x1c\x0d" not in response:
        raise RuntimeError("Incomplete HL7 acknowledgment")

    ack = response.decode("utf-8", errors="replace")

    if f"MSA|AA|{control_id}" not in ack:
        raise RuntimeError(f"Unexpected acknowledgment: {ack!r}")

    print(f"HL7 smoke test passed: {control_id}")


if __name__ == "__main__":
    main()