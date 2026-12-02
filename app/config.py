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