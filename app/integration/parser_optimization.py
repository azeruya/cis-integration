
"""Optional, version-gated HL7 library lookup optimization."""

import logging
import os
from functools import lru_cache
from importlib.metadata import version
from threading import Lock

import hl7apy
import hl7apy.core as core


logger = logging.getLogger(__name__)

SUPPORTED_VERSION = "1.3.5"
CACHE_MAXSIZE = 32

_install_lock = Lock()
_installed = False


def configure_parser_optimization() -> bool:
    """Enable the tested library lookup cache at process startup."""

    global _installed

    enabled = os.getenv(
        "HL7_LIBRARY_CACHE_ENABLED", "false"
    ).strip().lower() == "true"

    with _install_lock:
        if _installed:
            return True

        if not enabled:
            return False

        installed_version = version("hl7apy")

        if installed_version != SUPPORTED_VERSION:
            logger.warning(
                "HL7 library cache disabled: unsupported version %s",
                installed_version,
            )
            return False

        original = core.load_library

        if original is not hl7apy.load_library:
            logger.warning(
                "HL7 library cache disabled: unexpected function reference"
            )
            return False

        cached = lru_cache(maxsize=CACHE_MAXSIZE)(original)

        def lookup(*args, **kwargs):
            values = (*args, *kwargs.values())

            if all(
                isinstance(value, (str, type(None)))
                for value in values
            ):
                return cached(*args, **kwargs)

            return original(*args, **kwargs)

        core.load_library = lookup
        _installed = True

        logger.info(
            "HL7 library cache enabled: hl7apy=%s, maxsize=%d",
            installed_version,
            CACHE_MAXSIZE,
        )

        return True
