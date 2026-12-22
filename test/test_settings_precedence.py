from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import settings_override
from loguru import logger
from pydantic import ValidationError
from pydantic_settings import SettingsError
from test_settings_loading import (
    _base_yaml,
    _full_yaml,
    _load_yaml,
    _write_env,
    _write_yaml,
)

from src.legacy_settings import legacy_env_to_field_dict, resolve_legacy_env
from src.settings import _SettingsLoader, load_settings


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", True),
        ("true", True),
        ("yes", True),
        ("on", True),
        ("t", True),
        ("y", True),
        ("0", False),
        ("false", False),
        ("no", False),
        ("off", False),
        ("f", False),
        ("n", False),
        ("  Y  ", True),
        ("  n  ", False),
    ],
)
def test_r08_legacy_boolean_aliases_are_preserved(
    tmp_path: Path,
    controlled_environment: None,
    raw: str,
    expected: bool,
) -> None:
    settings = load_settings(
        env_file=_write_env(tmp_path, {"DRYRUN": raw}),
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.dryrun is expected


@pytest.mark.parametrize("raw", [None, "", "  "])
def test_r08_empty_legacy_boolean_is_unset(raw: str | None) -> None:
    translated = legacy_env_to_field_dict({"DRYRUN": raw})

    assert "dryrun" not in translated


@pytest.mark.parametrize("raw", ["tru", "maybe", "2", "not-a-bool"])
def test_r08_invalid_legacy_boolean_fails_before_loading_settings(
    tmp_path: Path,
    controlled_environment: None,
    raw: str,
) -> None:
    with pytest.raises(ValueError, match="invalid boolean value for DRYRUN") as error:
        load_settings(
            env_file=_write_env(tmp_path, {"DRYRUN": raw}),
            yaml_file=_write_yaml(tmp_path, _base_yaml()),
            auto_migrate=False,
        )

    assert raw not in str(error.value)


def test_c01_legacy_csv_isolated_from_new_environment_parsing(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WHITELIST_USERS", "alice,bob")

    settings = _load_yaml(tmp_path, _base_yaml())

    assert settings.whitelist_users == ["alice", "bob"]


def test_c01_prefixed_process_accepts_json_lists(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_WHITELIST_USERS", '["alice", "bob"]')

    settings = _load_yaml(tmp_path, _base_yaml())

    assert settings.whitelist_users == ["alice", "bob"]


def test_c02_process_legacy_values_override_selected_dotenv(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"PLEX_BASEURL": "http://legacy-plex", "PLEX_TOKEN": "file-token"},
    )
    monkeypatch.setenv("PLEX_TOKEN", "process-token")

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.plex[0].token is not None
    assert settings.plex[0].token.get_secret_value() == "process-token"


def test_c02_legacy_translation_uses_only_supplied_values(
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLEX_TOKEN", "process-token")

    translated = legacy_env_to_field_dict(
        {"PLEX_BASEURL": "http://legacy-plex", "PLEX_TOKEN": "file-token"}
    )

    assert translated["plex"][0]["token"] == "file-token"


def test_c02_process_presence_wins_even_when_empty_or_valueless() -> None:
    assert resolve_legacy_env({"PLEX_TOKEN": "file-token"}, {"PLEX_TOKEN": ""}) == {
        "PLEX_TOKEN": ""
    }
    assert resolve_legacy_env({"PLEX_TOKEN": "file-token"}, {"PLEX_TOKEN": None}) == {
        "PLEX_TOKEN": None
    }
    assert resolve_legacy_env({"PLEX_TOKEN": None}, {}) == {"PLEX_TOKEN": None}


def test_c02_legacy_file_values_override_yaml_values(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    settings = load_settings(
        env_file=_write_env(tmp_path, {"WHITELIST_USERS": "legacy-file"}),
        yaml_file=_write_yaml(
            tmp_path,
            {**_base_yaml(), "whitelist_users": ["yaml-value"]},
        ),
        auto_migrate=False,
    )

    assert settings.whitelist_users == ["legacy-file"]


def test_c02_empty_legacy_process_value_does_not_fall_back_to_file(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WHITELIST_USERS", "")

    settings = load_settings(
        env_file=_write_env(tmp_path, {"WHITELIST_USERS": "legacy-file"}),
        yaml_file=_write_yaml(
            tmp_path,
            {**_base_yaml(), "whitelist_users": ["yaml-value"]},
        ),
        auto_migrate=False,
    )

    assert settings.whitelist_users == ["yaml-value"]


def test_c02_process_aliases_beat_file_aliases_as_a_group(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOGFILE", "process.log")
    monkeypatch.setenv("MARKFILE", "process.mark")
    monkeypatch.setenv("DEBUG", "true")

    settings = load_settings(
        env_file=_write_env(
            tmp_path,
            {
                "LOG_FILE": "file.log",
                "MARK_FILE": "file.mark",
                "DEBUG_LEVEL": "TRACE",
            },
        ),
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.log_file == Path("process.log")
    assert settings.mark_file == Path("process.mark")
    assert settings.debug_level == "DEBUG"


@pytest.mark.parametrize(
    ("process_key", "file_key", "yaml_field", "yaml_value"),
    [
        ("LOG_FILE", "LOGFILE", "log_file", "yaml.log"),
        ("MARK_FILE", "MARKFILE", "mark_file", "yaml.mark"),
        ("DEBUG_LEVEL", "DEBUG", "debug_level", "TRACE"),
    ],
)
def test_c02_empty_process_alias_does_not_fall_back_to_file_alias(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    process_key: str,
    file_key: str,
    yaml_field: str,
    yaml_value: str,
) -> None:
    monkeypatch.setenv(process_key, "")

    settings = load_settings(
        env_file=_write_env(tmp_path, {file_key: "file-value"}),
        yaml_file=_write_yaml(
            tmp_path,
            {**_base_yaml(), yaml_field: yaml_value},
        ),
        auto_migrate=False,
    )

    assert getattr(settings, yaml_field) == (
        Path(yaml_value) if yaml_field != "debug_level" else yaml_value
    )


def test_c03_selected_dotenv_loads_prefixed_new_fields(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"JPW_BLACKLIST_LIBRARIES": "'[\"Movies\"]'"},
    )

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == ["Movies"]


def test_c03_selected_dotenv_partitions_new_and_legacy_values(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(
        tmp_path,
        {
            "JPW_BLACKLIST_LIBRARIES": "'[\"Movies\"]'",
            "WHITELIST_USERS": "alice,bob",
        },
    )

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == ["Movies"]
    assert settings.whitelist_users == ["alice", "bob"]


def test_c03_empty_prefixed_list_overrides_yaml(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    config = _base_yaml()
    config["blacklist_libraries"] = ["YAML Movies"]
    env_path = _write_env(
        tmp_path,
        {"JPW_BLACKLIST_LIBRARIES": "'[]'"},
    )

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, config),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == []


def test_c03_empty_prefixed_process_value_is_unset(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_BLACKLIST_LIBRARIES", "")

    settings = _load_yaml(
        tmp_path,
        {**_base_yaml(), "blacklist_libraries": ["YAML Movies"]},
    )

    assert settings.blacklist_libraries == ["YAML Movies"]


def test_c03_empty_prefixed_dotenv_value_is_unset(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(tmp_path, {"JPW_BLACKLIST_LIBRARIES": ""})

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(
            tmp_path,
            {**_base_yaml(), "blacklist_libraries": ["YAML Movies"]},
        ),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == ["YAML Movies"]


def test_c03_valueless_prefixed_dotenv_value_is_unset(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = tmp_path / "settings.env"
    env_path.write_text("JPW_BLACKLIST_LIBRARIES\n", encoding="utf-8")

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(
            tmp_path,
            {**_base_yaml(), "blacklist_libraries": ["YAML Movies"]},
        ),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == ["YAML Movies"]


def test_c03_constructor_values_override_prefixed_process_values(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_BLACKLIST_LIBRARIES", '["process"]')
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "JPW_UNKNOWN_SETTING=local-only\n",
        encoding="utf-8",
    )

    constructor_options: dict[str, Any] = {
        **_base_yaml(),
        "blacklist_libraries": ["constructor"],
        "_env_file": None,
    }
    settings = _SettingsLoader(**constructor_options)

    assert settings.blacklist_libraries == ["constructor"]


def test_c03_constructor_source_options_are_preserved(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = _write_env(tmp_path, {"OTHER_DRYRUN": "false"})
    monkeypatch.setenv("JPW_DRYRUN", "true")

    constructor_options: dict[str, Any] = {
        **_base_yaml(),
        "_env_file": env_path,
        "_env_prefix": "OTHER_",
    }
    settings = _SettingsLoader(**constructor_options)

    assert settings.dryrun is False


def test_c03_constructor_encoding_is_preserved_for_legacy_source(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = tmp_path / "settings-latin1.env"
    env_path.write_text(
        "JPW_WHITELIST_USERS='[\"café\"]'\n",
        encoding="latin-1",
    )
    constructor_options: dict[str, Any] = {
        **_base_yaml(),
        "_env_file": env_path,
        "_env_file_encoding": "latin-1",
    }
    settings = _SettingsLoader(**constructor_options)

    assert settings.whitelist_users == ["café"]


def test_c03_prefixed_process_wins_over_prefixed_dotenv(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = _write_env(tmp_path, {"JPW_DRYRUN": "false"})
    monkeypatch.setenv("JPW_DRYRUN", "true")

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.dryrun is True


def test_c03_prefixed_dotenv_wins_over_legacy_process(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"JPW_BLACKLIST_LIBRARIES": "'[\"dotenv\"]'"},
    )
    monkeypatch.setenv("BLACKLIST_LIBRARY", "legacy-process")

    settings = load_settings(
        env_file=env_path,
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.blacklist_libraries == ["dotenv"]


def test_c03_malformed_prefixed_dotenv_value_reports_field_without_value(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"JPW_BLACKLIST_LIBRARIES": "not-json"},
    )

    with pytest.raises(SettingsError) as error:
        load_settings(
            env_file=env_path,
            yaml_file=_write_yaml(tmp_path, _base_yaml()),
            auto_migrate=False,
        )

    assert "blacklist_libraries" in str(error.value)
    assert "not-json" not in str(error.value)


def test_c03_unknown_prefixed_dotenv_field_is_rejected_without_value(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"JPW_UNKNOWN_SETTING": "synthetic-secret"},
    )

    with pytest.raises(ValidationError) as error:
        load_settings(
            env_file=env_path,
            yaml_file=_write_yaml(tmp_path, _base_yaml()),
            auto_migrate=False,
        )

    assert "unknown_setting" in str(error.value)
    assert "synthetic-secret" not in str(error.value)


def test_c03_unknown_prefixed_process_field_is_rejected_without_value(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("jPw_UNKNOWN_SETTING", "synthetic-secret")

    with pytest.raises(SettingsError) as error:
        load_settings(
            env_file=tmp_path / "missing.env",
            yaml_file=_write_yaml(tmp_path, _base_yaml()),
            auto_migrate=False,
        )

    assert "unknown_setting" in str(error.value).lower()
    assert "synthetic-secret" not in str(error.value)


def test_c03_unprefixed_new_dotenv_field_emits_migration_warning(
    tmp_path: Path,
    controlled_environment: None,
) -> None:
    env_path = _write_env(
        tmp_path,
        {"BLACKLIST_LIBRARIES": "'[\"Movies\"]'"},
    )
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        settings = load_settings(
            env_file=env_path,
            yaml_file=_write_yaml(tmp_path, _base_yaml()),
            auto_migrate=False,
        )
    finally:
        logger.remove(sink_id)

    assert settings.blacklist_libraries == []
    assert any(
        "unprefixed new-style setting" in message
        and "JPW_BLACKLIST_LIBRARIES" in message
        for message in messages
    )


def test_c04_single_legacy_token_can_override_one_yaml_server(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLEX_TOKEN", "process-only-token")

    settings = load_settings(
        env_file=tmp_path / "missing.env",
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.plex[0].token is not None
    assert settings.plex[0].token.get_secret_value() == "process-only-token"


def test_c04_named_server_token_override_preserves_server_metadata(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = _load_yaml(tmp_path, _full_yaml())
    monkeypatch.setenv(
        "JPW_SERVER_TOKENS",
        '{"plex-account":"replacement-plex-token",'
        '"jellyfin-main":"replacement-jellyfin-token"}',
    )

    settings = _load_yaml(tmp_path, _full_yaml())

    plex = next(server for server in settings.plex if server.name == "plex-account")
    jellyfin = next(
        server for server in settings.jellyfin if server.name == "jellyfin-main"
    )

    assert plex.baseurl == "http://plex-account"
    assert plex.sync_to == []
    assert plex.token is not None
    assert plex.token.get_secret_value() == "replacement-plex-token"
    assert plex.username is None
    assert plex.password is None
    assert plex.servername is None
    assert jellyfin.baseurl == "http://jellyfin-main"
    assert jellyfin.sync_to == ["plex-main"]
    assert jellyfin.token.get_secret_value() == "replacement-jellyfin-token"
    assert settings.user_mappings == baseline.user_mappings
    assert settings.library_mappings == baseline.library_mappings
    assert settings.user_sync_rules == baseline.user_sync_rules
    assert settings.library_sync_rules == baseline.library_sync_rules


def test_c04_process_named_server_token_map_replaces_dotenv_map(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_SERVER_TOKENS", '{"jellyfin-main":"process-token"}')

    settings = load_settings(
        env_file=_write_env(
            tmp_path,
            {"JPW_SERVER_TOKENS": '{"plex-main":"dotenv-token"}'},
        ),
        yaml_file=_write_yaml(tmp_path, _base_yaml()),
        auto_migrate=False,
    )

    assert settings.plex[0].token is not None
    assert settings.plex[0].token.get_secret_value() == "yaml-token"
    assert settings.jellyfin[0].token.get_secret_value() == "process-token"


@pytest.mark.parametrize(
    "override_value",
    [
        "not-json",
        '{"plex-main":""}',
    ],
)
def test_c04_malformed_named_token_override_is_redacted(
    tmp_path: Path,
    controlled_environment: None,
    override_value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_SERVER_TOKENS", override_value)

    with pytest.raises(SettingsError) as error:
        _load_yaml(tmp_path, _base_yaml())

    assert "server_tokens" in str(error.value)
    assert override_value not in str(error.value)


def test_c04_unknown_named_token_override_is_redacted(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JPW_SERVER_TOKENS", '{"missing":"synthetic-secret"}')

    with pytest.raises(ValidationError) as error:
        _load_yaml(tmp_path, _base_yaml())

    assert "unknown server name" in str(error.value)
    assert "synthetic-secret" not in str(error.value)


def test_c04_legacy_token_only_requires_one_plex_target(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLEX_TOKEN", "synthetic-secret")

    with pytest.raises(ValidationError) as error:
        load_settings(
            env_file=tmp_path / "missing.env",
            yaml_file=_write_yaml(
                tmp_path,
                {
                    "jellyfin": [
                        {
                            "name": "jellyfin-main",
                            "baseurl": "http://jellyfin",
                            "token": "jellyfin-token",
                            "sync_to": ["emby-main"],
                        }
                    ],
                    "emby": [
                        {
                            "name": "emby-main",
                            "baseurl": "http://emby",
                            "token": "emby-token",
                            "sync_to": ["jellyfin-main"],
                        }
                    ],
                },
            ),
            auto_migrate=False,
        )

    assert "exactly one" in str(error.value)
    assert "synthetic-secret" not in str(error.value)


def test_c04_legacy_token_only_rejects_multiple_plex_targets(
    tmp_path: Path,
    controlled_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLEX_TOKEN", "synthetic-secret")

    with pytest.raises(ValidationError) as error:
        _load_yaml(tmp_path, _full_yaml())

    assert "exactly one" in str(error.value)
    assert "synthetic-secret" not in str(error.value)


def test_c05_wildcard_rule_applies_to_unmapped_users(
    controlled_environment: None,
) -> None:
    settings = settings_override(
        plex=[
            {
                "name": "plex-main",
                "baseurl": "http://plex",
                "token": "x",
                "sync_to": [],
            }
        ],
        jellyfin=[
            {
                "name": "jellyfin-main",
                "baseurl": "http://jellyfin",
                "token": "x",
                "sync_to": [],
            }
        ],
        user_sync_rules=[{"users": ["*"], "from": "plex-main", "to": "jellyfin-main"}],
        library_sync_rules=[
            {"libraries": ["*"], "from": "plex-main", "to": "jellyfin-main"}
        ],
    )

    assert settings.should_sync_server("plex-main", "jellyfin-main") is True
    assert settings.should_sync_server("jellyfin-main", "plex-main") is False
    assert settings.should_sync_user("alice", "plex-main", "jellyfin-main") is True
    assert settings.should_sync_user("alice", "jellyfin-main", "plex-main") is False
    assert settings.should_sync_library("Movies", "plex-main", "jellyfin-main") is True
    assert settings.should_sync_library("Movies", "jellyfin-main", "plex-main") is False


def test_c05_wildcards_skip_partial_and_unrelated_mappings(
    controlled_environment: None,
) -> None:
    """Wildcards do not require every mapped identity on both servers."""
    settings = settings_override(
        plex=[
            {
                "name": "plex-main",
                "baseurl": "http://plex",
                "token": "x",
                "sync_to": [],
            }
        ],
        jellyfin=[
            {
                "name": "jellyfin-main",
                "baseurl": "http://jellyfin",
                "token": "x",
                "sync_to": [],
            }
        ],
        emby=[
            {
                "name": "emby-main",
                "baseurl": "http://emby",
                "token": "x",
                "sync_to": [],
            }
        ],
        user_mappings=[
            {
                "canonical": "partial",
                "aliases": [
                    {"server": "plex-main", "username": "partial"},
                ],
            },
            {
                "canonical": "unrelated",
                "aliases": [
                    {"server": "emby-main", "username": "elsewhere"},
                ],
            },
        ],
        library_mappings=[
            {
                "canonical": "partial-library",
                "aliases": [
                    {"server": "plex-main", "library": "Partial"},
                ],
            },
            {
                "canonical": "unrelated-library",
                "aliases": [
                    {"server": "emby-main", "library": "Elsewhere"},
                ],
            },
        ],
        user_sync_rules=[{"users": ["*"], "from": "plex-main", "to": "jellyfin-main"}],
        library_sync_rules=[
            {
                "libraries": ["*"],
                "from": "plex-main",
                "to": "jellyfin-main",
            }
        ],
    )

    assert settings.should_sync_user("partial", "plex-main", "jellyfin-main")
    assert settings.sync_targets_for_user("plex-main", "partial", "jellyfin-main") == []
    assert settings.should_sync_user("implicit", "plex-main", "jellyfin-main")
    assert settings.sync_targets_for_user("plex-main", "implicit", "jellyfin-main") == [
        "implicit"
    ]

    assert settings.should_sync_library("Partial", "plex-main", "jellyfin-main")
    assert (
        settings.sync_targets_for_library("plex-main", "Partial", "jellyfin-main") == []
    )
    assert settings.should_sync_library("Implicit", "plex-main", "jellyfin-main")
    assert settings.sync_targets_for_library(
        "plex-main", "Implicit", "jellyfin-main"
    ) == ["Implicit"]


def test_r06_explicit_target_ownership_blocks_implicit_fallback(
    controlled_environment: None,
) -> None:
    settings = settings_override(
        user_mappings=[
            {
                "canonical": "owner",
                "aliases": [
                    {"server": "plex-main", "username": "owner"},
                    {"server": "jellyfin-main", "username": "shared"},
                ],
            }
        ],
        library_mappings=[
            {
                "canonical": "owned-library",
                "aliases": [
                    {"server": "plex-main", "library": "Owned"},
                    {"server": "jellyfin-main", "library": "Shared"},
                ],
            }
        ],
    )

    assert settings.sync_targets_for_user("plex-main", "shared", "jellyfin-main") == []
    assert (
        settings.sync_targets_for_library("plex-main", "Shared", "jellyfin-main") == []
    )
    assert settings.sync_targets_for_user("jellyfin-main", "shared", "plex-main") == [
        "owner"
    ]
    assert settings.sync_targets_for_library(
        "jellyfin-main", "Shared", "plex-main"
    ) == ["Owned"]

    # An unowned name still uses the ordinary same-name fallback.
    assert settings.sync_targets_for_user("plex-main", "unmapped", "jellyfin-main") == [
        "unmapped"
    ]
    assert settings.sync_targets_for_library(
        "plex-main", "Unmapped", "jellyfin-main"
    ) == ["Unmapped"]


@pytest.mark.parametrize(
    ("field", "rule"),
    [
        ("user_sync_rules", {"users": ["*", "alice"]}),
        ("library_sync_rules", {"libraries": ["*", "Movies"]}),
    ],
)
def test_c05_wildcard_rule_must_not_mix_literal_entries(
    controlled_environment: None,
    field: str,
    rule: dict[str, list[str]],
) -> None:
    with pytest.raises(ValidationError, match="must be the only entry"):
        settings_override(
            **{
                field: [
                    {
                        **rule,
                        "from": "plex-main",
                        "to": "jellyfin-main",
                    }
                ]
            }
        )


def test_phase3_casefolds_identity_validation_indexes_and_lookups(
    controlled_environment: None,
) -> None:
    settings = settings_override(
        plex=[
            {
                "name": "plex-main",
                "baseurl": "http://plex",
                "token": "x",
                "sync_to": [],
            }
        ],
        jellyfin=[
            {
                "name": "jellyfin-main",
                "baseurl": "http://jellyfin",
                "token": "x",
                "sync_to": [],
            }
        ],
        user_mappings=[
            {
                "canonical": "Person",
                "aliases": [
                    {"server": "plex-main", "username": "Straße"},
                    {"server": "jellyfin-main", "username": "target-user"},
                ],
            }
        ],
        library_mappings=[
            {
                "canonical": "Library",
                "aliases": [
                    {"server": "plex-main", "library": "Straße"},
                    {"server": "jellyfin-main", "library": "target-library"},
                ],
            }
        ],
        user_sync_rules=[
            {"users": ["PERSON"], "from": "plex-main", "to": "jellyfin-main"}
        ],
        library_sync_rules=[
            {
                "libraries": ["LIBRARY"],
                "from": "plex-main",
                "to": "jellyfin-main",
            }
        ],
    )

    assert settings.lookup_user("plex-main", "STRASSE") == "person"
    assert settings.lookup_library("plex-main", "STRASSE") == "library"
    assert settings.sync_targets_for_user("plex-main", "STRASSE", "jellyfin-main") == [
        "target-user"
    ]
    assert settings.sync_targets_for_library(
        "plex-main", "STRASSE", "jellyfin-main"
    ) == ["target-library"]
    assert settings.should_sync_user("STRASSE", "plex-main", "jellyfin-main") is True
    assert settings.should_sync_library("STRASSE", "plex-main", "jellyfin-main") is True
    assert settings.should_sync_user("STRASSE", "jellyfin-main", "plex-main") is False
    assert (
        settings.should_sync_library("STRASSE", "jellyfin-main", "plex-main") is False
    )


def test_c06_user_filters_keep_same_name_identities_separate(
    controlled_environment: None,
) -> None:
    settings = settings_override(
        user_mappings=[
            {
                "canonical": "first",
                "aliases": [
                    {"server": "plex-main", "username": "shared"},
                    {"server": "jellyfin-main", "username": "first-jf"},
                ],
            },
            {
                "canonical": "second",
                "aliases": [
                    {"server": "plex-main", "username": "second-plex"},
                    {"server": "jellyfin-main", "username": "shared"},
                ],
            },
        ],
        whitelist_users=["first"],
    )

    assert settings.should_sync_user("shared", "plex-main", "jellyfin-main") is True
    assert settings.should_sync_user("shared", "jellyfin-main", "plex-main") is False
    assert settings.is_user_allowed("shared", "plex-main") is True
    assert settings.is_user_allowed("shared", "jellyfin-main") is False


def test_c07_library_whitelist_takes_precedence_over_blacklist(
    controlled_environment: None,
) -> None:
    settings = settings_override(
        blacklist_libraries=["Movies"],
        whitelist_libraries=["Movies"],
    )

    assert settings.should_sync_library("Movies", "plex-main", "jellyfin-main") is True
