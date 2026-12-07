import argparse
import asyncio
import json
import os
import sys

from dotenv import load_dotenv

from app.database.connection import (
    connect_to_db,
    close_db_connection,
)

from app.outbound.reconciliation_service import (
    list_reconciliation_candidates,
    inspect_reconciliation_candidate,
    confirm_delivery_applied,
    authorize_delivery_retry,
    require_reconciliation_enabled,
    ReconciliationServiceError,
)

from app.repositories.reconciliation_repository import (
    ReconciliationRepositoryError,
)

from app.outbound.adt_validator import (
    ADTValidationError,
)


# =========================================================
# Configuration
# =========================================================

TEST_DATABASE = "cis_db_delivery_test"

RECONCILABLE_STATUSES = {
    "needs_reconciliation",
    "failed",
}

MUTATION_COMMANDS = {
    "confirm-applied",
    "authorize-retry",
}


# =========================================================
# CLI argument validation
# =========================================================

def positive_integer(value):

    try:

        number = int(value)

    except ValueError:

        raise argparse.ArgumentTypeError(
            "Value must be an integer"
        )

    if number < 1:

        raise argparse.ArgumentTypeError(
            "Value must be positive"
        )

    return number


def list_limit(value):

    number = positive_integer(value)

    if number > 200:

        raise argparse.ArgumentTypeError(
            "Limit must not exceed 200"
        )

    return number


# =========================================================
# Argument parser
# =========================================================

def build_parser():

    parser = argparse.ArgumentParser(
        description=(
            "CIS administrative outbound reconciliation"
        ),
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    # -----------------------------------------------------
    # List unresolved deliveries
    # -----------------------------------------------------

    list_parser = commands.add_parser(
        "list",
        help="List unresolved outbound deliveries",
    )

    list_parser.add_argument(
        "--limit",
        type=list_limit,
        default=50,
    )

    # -----------------------------------------------------
    # Inspect individual delivery
    # -----------------------------------------------------

    inspect_parser = commands.add_parser(
        "inspect",
        help="Inspect delivery and reconciliation history",
    )

    inspect_parser.add_argument(
        "delivery_sequence",
        type=positive_integer,
    )

    # -----------------------------------------------------
    # Administrative mutations
    # -----------------------------------------------------

    for command, help_text in (
        (
            "confirm-applied",
            "Confirm verified gateway application",
        ),
        (
            "authorize-retry",
            "Authorize controlled retransmission",
        ),
    ):

        mutation_parser = commands.add_parser(
            command,
            help=help_text,
        )

        mutation_parser.add_argument(
            "delivery_sequence",
            type=positive_integer,
        )

        mutation_parser.add_argument(
            "--reason",
            required=True,
        )

        mutation_parser.add_argument(
            "--evidence",
            required=True,
        )

        mutation_parser.add_argument(
            "--evidence-verified",
            action="store_true",
            help=(
                "Attest that the supporting evidence "
                "has been independently verified"
            ),
        )

    return parser


# =========================================================
# Output helpers
# =========================================================

def print_json(data):

    print(
        json.dumps(
            data,
            indent=2,
            default=str,
            ensure_ascii=False,
        )
    )


def print_candidate_list(records):

    if not records:

        print("No reconciliation candidates found.")

        return

    print()

    print(
        f"{'Sequence':<12}"
        f"{'Message':<14}"
        f"{'Status':<25}"
        f"{'Attempts':<10}"
    )

    print("-" * 61)

    for record in records:

        print(
            f"{record['delivery_sequence']:<12}"
            f"{record['message_type']:<14}"
            f"{record['status']:<25}"
            f"{record['attempt_count']:<10}"
        )

    print()

    print(
        f"Candidates returned: {len(records)}"
    )


# =========================================================
# Execution safety gates
# =========================================================

def validate_cli_environment(args):

    if os.environ.get("DB_NAME") != TEST_DATABASE:

        raise ReconciliationServiceError(
            "CLI requires "
            "DB_NAME=cis_db_delivery_test"
        )

    if args.command in MUTATION_COMMANDS:

        require_reconciliation_enabled()

        if args.evidence_verified is not True:

            raise ReconciliationServiceError(
                "Mutation requires "
                "--evidence-verified"
            )


# =========================================================
# Interactive confirmation
# =========================================================

def request_confirmation(args, delivery):

    print("\nAdministrative reconciliation decision")

    print("-" * 45)

    print(
        "Delivery sequence:",
        delivery["delivery_sequence"],
    )

    print(
        "Message type:",
        delivery["message_type"],
    )

    print(
        "Current status:",
        delivery["status"],
    )

    print(
        "Attempt count:",
        delivery["attempt_count"],
    )

    print(
        "Message control ID:",
        delivery["message_control_id"],
    )

    print(
        "Payload fingerprint:",
        delivery["payload_fingerprint"],
    )

    print("Decision:", args.command)

    print("Reason:", args.reason)

    print("Evidence:", args.evidence)

    if args.command == "confirm-applied":

        print(
            "\nWARNING: This operation marks the "
            "delivery as manually resolved and "
            "allows subsequent deliveries to proceed."
        )

        confirmation = (
            f"CONFIRM APPLIED "
            f"{args.delivery_sequence}"
        )

    else:

        print(
            "\nWARNING: This operation authorizes "
            "retransmission of the original HL7 message "
            "when the worker next processes it."
        )

        confirmation = (
            f"AUTHORIZE RETRY "
            f"{args.delivery_sequence}"
        )

    print(
        "\nProceed only if the gateway outcome "
        "has been investigated and the selected "
        "decision is supported by verified evidence."
    )

    print(
        f"\nType exactly: {confirmation}"
    )

    try:

        response = input("> ")

    except EOFError:

        return False

    return response == confirmation


# =========================================================
# Administrative mutation
# =========================================================

async def execute_mutation(args):

    result = await inspect_reconciliation_candidate(
        args.delivery_sequence
    )

    delivery = result["delivery"]

    if delivery["status"] not in RECONCILABLE_STATUSES:

        raise ReconciliationServiceError(
            "Delivery is not in a reconcilable state"
        )

    if not delivery["payload_available"]:

        raise ReconciliationServiceError(
            "Original HL7 payload is unavailable"
        )

    if not delivery["payload_fingerprint"]:

        raise ReconciliationServiceError(
            "Payload fingerprint is unavailable"
        )

    if delivery["attempt_count"] < 1:

        raise ReconciliationServiceError(
            "Delivery has no recorded attempts"
        )

    if not request_confirmation(args, delivery):

        print(
            "\nReconciliation cancelled. "
            "No changes were made."
        )

        return 1

    arguments = {
        "delivery_sequence": (
            delivery["delivery_sequence"]
        ),
        "expected_status": delivery["status"],
        "expected_attempt_count": (
            delivery["attempt_count"]
        ),
        "expected_control_id": (
            delivery["message_control_id"]
        ),
        "expected_payload_fingerprint": (
            delivery["payload_fingerprint"]
        ),
        "reason": args.reason,
        "evidence_reference": args.evidence,
        "evidence_verified": (
            args.evidence_verified
        ),
    }

    # The service rechecks all expected values
    # under a database row lock before committing.

    if args.command == "confirm-applied":

        outcome = await confirm_delivery_applied(
            **arguments
        )

    elif args.command == "authorize-retry":

        outcome = await authorize_delivery_retry(
            **arguments
        )

    else:

        raise ReconciliationServiceError(
            "Unsupported mutation command"
        )

    print("\nReconciliation committed successfully.")

    print_json(outcome)

    return 0


# =========================================================
# Command dispatch
# =========================================================

async def execute_command(args):

    if args.command == "list":

        records = (
            await list_reconciliation_candidates(
                limit=args.limit,
            )
        )

        print_candidate_list(records)

        return 0

    if args.command == "inspect":

        result = (
            await inspect_reconciliation_candidate(
                args.delivery_sequence
            )
        )

        print_json(result)

        return 0

    if args.command in MUTATION_COMMANDS:

        return await execute_mutation(args)

    raise ReconciliationServiceError(
        "Unsupported command"
    )


# =========================================================
# Database lifecycle
# =========================================================

async def run_cli(args):

    validate_cli_environment(args)

    try:

        await connect_to_db()

        return await execute_command(args)

    finally:

        await close_db_connection()


# =========================================================
# CLI entry point
# =========================================================

def main(argv=None):

    load_dotenv()

    parser = build_parser()

    args = parser.parse_args(argv)

    try:

        return asyncio.run(
            run_cli(args)
        )

    except KeyboardInterrupt:

        print(
            "\nOperation interrupted. "
            "Inspect the delivery before trying again.",
            file=sys.stderr,
        )

        return 130

    except ADTValidationError:

        print(
            "Reconciliation rejected: "
            "Stored HL7 validation failed.",
            file=sys.stderr,
        )

        return 1

    except (
        ReconciliationServiceError,
        ReconciliationRepositoryError,
        ValueError,
    ) as exc:

        print(
            f"Reconciliation rejected: {exc}",
            file=sys.stderr,
        )

        return 1

    except Exception:

        print(
            "Reconciliation operation failed. "
            "Inspect the delivery and audit history "
            "before attempting another operation.",
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":

    sys.exit(main())