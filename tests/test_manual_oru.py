
from pathlib import Path
from pprint import pprint

from app.integration.parser import parse_hl7_message


def main():
    file_path = Path("sample_messages/manual_oru_results.hl7")

    raw_message = file_path.read_text(encoding="utf-8").strip()

    parsed_data = parse_hl7_message(raw_message)

    if parsed_data is None:
        print("Failed to parse Mindray manual ORU message")
        return

    print("\n=== MESSAGE METADATA ===")
    pprint(parsed_data["metadata"])

    print("\n=== PATIENT INFORMATION ===")
    pprint(parsed_data["patient"])

    print("\n=== STRUCTURED PATIENT IDENTIFIER ===")
    pprint(parsed_data["patient"]["patient_identifier"])

    print("\n=== STRUCTURED PATIENT NAME ===")
    pprint(parsed_data["patient"]["patient_name_components"])

    print("\n=== STRUCTURED PATIENT LOCATION ===")
    pprint(parsed_data["patient"]["patient_location_components"])

    print("\n=== OBSERVATIONS ===")
    print(f"Total OBX records extracted: {len(parsed_data['observations'])}")

    print("\n=== OBSERVATION GROUP ===")
    pprint(parsed_data["observation_group"])

    print("\n=== FIRST OBSERVATION ===")
    pprint(parsed_data["observations"][0])

    print("\n=== FOURTH OBSERVATION ===")
    pprint(parsed_data["observations"][3])

    for observation in parsed_data["observations"]:
        pprint(observation)

    first_obx = parsed_data["observations"][0]

    print("Raw equipment identifier:")
    print(first_obx["equipment_identifier"])

    print("Parsed equipment identifier:")
    pprint(first_obx["equipment_identifier_components"])
    
    print("\n=== EQUIPMENT IDENTIFIER BY OBX ===")

    for observation in parsed_data["observations"]:
        components = observation.get("equipment_identifier_components") or {}

        print(
            f"OBX-{observation['set_id']}: "
            f"code={observation['observation_id_components'].get('identifier')}, "
            f"equipment={components.get('identifier_value')}, "
            f"type={components.get('identifier_type')}"
        )

    print("\n=== RESOLVED EQUIPMENT IDENTIFIERS ===")

    for observation in parsed_data["observations"]:
        print(
            f"OBX-{observation['set_id']}: "
            f"{observation['resolved_equipment_instance_id']}"
        )

if __name__ == "__main__":
    main()
