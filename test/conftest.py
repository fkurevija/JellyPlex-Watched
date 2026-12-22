import os
import sys
from typing import Any

import pytest

# getting the name of the directory
# where the this file is present.
current = os.path.dirname(os.path.realpath(__file__))

# Getting the parent directory name
# where the current directory is present.
parent = os.path.dirname(current)

# adding the parent directory to
# the sys.path.
sys.path.append(parent)


from src.legacy_settings import LEGACY_ENV_VARS
from src.settings import AppSettings

_CONFIGURATION_ENV_NAMES = {
    *AppSettings.model_fields,
    "ENV_FILE",
    "YAML_FILE",
}
_CONFIGURATION_ENV_NAMES_CASEFOLD = {
    name.casefold() for name in _CONFIGURATION_ENV_NAMES
}
_LEGACY_ENV_NAMES_CASEFOLD = {name.casefold() for name in LEGACY_ENV_VARS}


def _clear_configuration_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every environment spelling recognized by the settings loader."""
    for key in list(os.environ):
        key_casefold = key.casefold()
        if (
            key_casefold in _CONFIGURATION_ENV_NAMES_CASEFOLD
            or key_casefold in _LEGACY_ENV_NAMES_CASEFOLD
            or key_casefold.startswith("jpw_")
        ):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def controlled_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove configuration inputs outside the temporary test fixtures."""
    _clear_configuration_environment(monkeypatch)


def settings_override(**overrides) -> AppSettings:
    base: dict[str, Any] = {
        "plex": [
            {
                "name": "plex-main",
                "baseurl": "http://plex",
                "token": "x",
                "sync_to": ["jellyfin-main"],
            }
        ],
        "jellyfin": [
            {
                "name": "jellyfin-main",
                "baseurl": "http://jellyfin",
                "token": "x",
                "sync_to": ["plex-main"],
            }
        ],
    }
    base.update(overrides)
    return AppSettings(**base)
