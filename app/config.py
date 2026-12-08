import os
from dotenv import load_dotenv

load_dotenv()

# HL7 listener configuration
HL7_HOST = os.getenv("HL7_HOST", "127.0.0.1")
HL7_PORT = int(os.getenv("HL7_PORT", "2575"))

# PostgreSQL
DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "cis_db")
DB_USER = os.getenv("DB_USER", "")
DB_PASSWORD = os.getenv("DB_PASSWORD") or None

# SIMRS ADT API configuration
SIMRS_API_KEY = os.getenv("SIMRS_API_KEY", "")
SIMRS_SOURCE_SYSTEM = os.getenv("SIMRS_SOURCE_SYSTEM", "SIMRS")
SIMRS_FACILITY_CODE = os.getenv("SIMRS_FACILITY_CODE", "HOSPITAL01")
SIMRS_ASSIGNING_AUTHORITY = os.getenv("SIMRS_ASSIGNING_AUTHORITY", "HOSPITAL01")
SIMRS_IDENTIFIER_TYPE = os.getenv("SIMRS_IDENTIFIER_TYPE", "PI")

# Observation retrieval API
OBSERVATION_API_ENABLED = os.getenv(
    "OBSERVATION_API_ENABLED",
    "false",
).strip().lower() == "true"

OBSERVATION_SENDER_APPLICATION = os.getenv(
    "OBSERVATION_SENDER_APPLICATION",
    "",
).strip()

OBSERVATION_SENDER_FACILITY = os.getenv(
    "OBSERVATION_SENDER_FACILITY",
    "",
).strip()

OBSERVATION_HOSPITAL_TIMEZONE = os.getenv(
    "OBSERVATION_HOSPITAL_TIMEZONE",
    "Asia/Jakarta",
).strip()