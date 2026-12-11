
"""Start the isolated, synthetic-data CIS UAT API."""

import os
import sys
from pathlib import Path

from dotenv import dotenv_values, load_dotenv


ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env.uat"


def main():
    if not ENV_FILE.is_file():
        raise SystemExit("Missing .env.uat")

    config = dotenv_values(str(ENV_FILE))

    required = {
        "DB_NAME": "cis_db_simrs_uat_v3",
        "SIMRS_SOURCE_SYSTEM": "SIMRS",
        "SIMRS_FACILITY_CODE": "1371010",
        "SIMRS_ASSIGNING_AUTHORITY": "1371010",
        "OUTBOUND_ENABLED": "false",
        "CIS_RECONCILIATION_ENABLED": "false",
        "HL7_LIBRARY_CACHE_ENABLED": "false",
        "OBSERVATION_API_ENABLED": "true",
        "HL7_HOST": "127.0.0.1",
    }

    for name, expected in required.items():
        if config.get(name) != expected:
            raise SystemExit(
                f"Unsafe or incorrect UAT setting: {name}"
            )

    if not config.get("SIMRS_API_KEY"):
        raise SystemExit("Missing UAT API key")

    os.chdir(str(ROOT))

    load_dotenv(
        dotenv_path=str(ENV_FILE),
        override=True,
    )

    for name, expected in required.items():
        if os.getenv(name) != expected:
            raise SystemExit(
                f"Effective configuration mismatch: {name}"
            )

    print("Starting CIS UAT API", flush=True)
    print("Database: cis_db_simrs_uat_v3", flush=True)
    print("Address: http://127.0.0.1:8001", flush=True)
    print("Outbound delivery: DISABLED", flush=True)
    print("Synthetic test data only", flush=True)

    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8001",
            "--no-access-log",
        ],
    )


if __name__ == "__main__":
    main()
