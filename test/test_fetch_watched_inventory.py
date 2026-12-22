from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from conftest import settings_override
from plexapi.myplex import MyPlexUser

from src.emby import Emby
from src.jellyfin import Jellyfin
from src.plex import Plex
from src.sync_inventory import UserLibraries, fetch_watched_inventory
from src.watched import (
    LibraryData,
    MediaIdentifiers,
    MediaItem,
    UserData,
    WatchedStatus,
    cleanup_watched,
)


@pytest.mark.parametrize("adapter_type", [Jellyfin, Emby])
def test_fetch_uses_each_users_libraries_and_preserves_results_on_failure(adapter_type):
    server = object.__new__(adapter_type)
    server._env = {}
    alice = UserData(libraries={"Movies": LibraryData(title="Movies")})
    bob = UserData(libraries={"Shows": LibraryData(title="Shows")})
    server.get_watched = Mock(side_effect=[{"alice": alice}, {}, {"bob": bob}])
    result = fetch_watched_inventory(
        {
            server: [
                UserLibraries(("Alice", "a"), {"Movies": "movies"}),
                UserLibraries(("Failed", "f"), {"Movies": "movies"}),
                UserLibraries(("Bob", "b"), {"Shows": "tvshows"}),
                UserLibraries(("Empty", "e"), {}),
            ]
        }
    )
    assert set(result[server]) == {"alice", "bob"}
    assert result[server]["alice"].libraries["Movies"] == alice.libraries[
        "Movies"
    ].model_copy(update={"library_type": "movies"})
    assert result[server]["bob"].libraries["Shows"].library_type == "tvshows"
    assert alice.libraries["Movies"].library_type is None
    assert server.get_watched.call_count == 3
    assert server.get_watched.call_args_list[0].args == ({"Alice": "a"}, ["Movies"])
    assert server.get_watched.call_args_list[2].args == ({"Bob": "b"}, ["Shows"])
    assert server.get_watched.call_args_list[2].kwargs == {
        "library_types": {"Shows": "tvshows"}
    }


def test_fetch_keeps_servers_separate_and_preserves_plex_objects():
    first = object.__new__(Plex)
    first._env = {}
    second = object.__new__(Plex)
    second._env = {}
    user = Mock(spec=MyPlexUser, username="alice")
    first_data = UserData(libraries={"Movies": LibraryData(title="Movies")})
    second_data = UserData(libraries={"Movies": LibraryData(title="Movies")})
    first.get_watched = Mock(return_value={"alice": first_data})
    second.get_watched = Mock(return_value={"alice": second_data})
    entry = UserLibraries(user, {"Movies": "movie"})
    result = fetch_watched_inventory({first: [entry], second: [entry]})
    assert set(result) == {first, second}
    for server in (first, second):
        assert result[server]["alice"].libraries["Movies"].library_type == "movie"
    assert result[first]["alice"] is not result[second]["alice"]
    first.get_watched.assert_called_once_with([user], ["Movies"])
    second.get_watched.assert_called_once_with([user], ["Movies"])
    assert fetch_watched_inventory({}) == {}


@pytest.mark.parametrize(
    ("catalog_available", "size_available"),
    [(True, True), (False, True), (True, False)],
)
def test_fetch_uses_smallest_matching_library_as_catalog(
    catalog_available, size_available
):
    settings = settings_override(
        plex=[],
        jellyfin=[
            {
                "name": "jellyfin-small",
                "baseurl": "http://jellyfin-small",
                "token": "x",
                "sync_to": ["emby-large"],
            }
        ],
        emby=[
            {
                "name": "emby-large",
                "baseurl": "http://emby-large",
                "token": "x",
                "sync_to": ["jellyfin-small"],
            }
        ],
    )
    small = object.__new__(Jellyfin)
    small._env = {}
    small.server_settings = settings.jellyfin[0]
    large = object.__new__(Emby)
    large._env = {}
    large.server_settings = settings.emby[0]
    catalog = LibraryData(title="Movies")
    small.get_user_library_catalog = Mock(
        return_value=catalog if catalog_available else None
    )
    large.get_user_library_catalog = Mock(return_value=LibraryData(title="Movies"))
    empty = UserData(libraries={"Movies": LibraryData(title="Movies")})
    small.get_watched = Mock(return_value={"alice": empty})
    large.get_watched = Mock(return_value={"alice": empty})

    fetch_watched_inventory(
        {
            small: [
                UserLibraries(
                    ("alice", "small-id"),
                    {"Movies": "movies"},
                    {"Movies": 20} if size_available else None,
                )
            ],
            large: [
                UserLibraries(
                    ("alice", "large-id"),
                    {"Movies": "movies"},
                    {"Movies": 5000} if size_available else None,
                )
            ],
        },
        settings,
    )

    if size_available:
        small.get_user_library_catalog.assert_called_once_with(
            ("alice", "small-id"), "Movies", "movies"
        )
        large.get_user_library_catalog.assert_not_called()
    else:
        small.get_user_library_catalog.assert_not_called()
        large.get_user_library_catalog.assert_not_called()
    if catalog_available and size_available:
        assert small.get_watched.call_args.kwargs["catalogs"] == {"Movies": catalog}
        assert large.get_watched.call_args.kwargs["catalogs"] == {"Movies": catalog}
    else:
        small.get_watched.assert_not_called()
        large.get_watched.assert_not_called()


def test_custom_library_uses_discovered_type_and_only_selected_history_is_fetched():
    server = object.__new__(Jellyfin)
    server._env = {}
    server.server_type = "Jellyfin"
    server.query = Mock(
        return_value={
            "Items": [
                {"Name": "Custom", "Id": "c"},
                {"Name": "Unselected", "Id": "u", "CollectionType": "movies"},
            ]
        }
    )
    data = LibraryData(title="Custom")
    server.get_user_library_watched = Mock(return_value=data)
    result = fetch_watched_inventory(
        {
            server: [
                UserLibraries(("Alice", "a"), {"Custom": "tvshows"}),
            ]
        }
    )
    assert result[server]["alice"].libraries == {
        "Custom": data.model_copy(update={"library_type": "tvshows"})
    }
    server.get_user_library_watched.assert_called_once_with(
        "Alice", "a", "tvshows", "c", "Custom"
    )


@pytest.mark.parametrize("failure", [None, RuntimeError("read failed")])
def test_unknown_destination_is_skipped_but_empty_history_is_updated(failure):

    server = object.__new__(Jellyfin)
    server._env = {}
    server.server_type = "Jellyfin"
    server.query = Mock(
        return_value={
            "Items": [{"Name": "Movies", "Id": "m", "CollectionType": "movies"}]
        }
    )
    server.get_user_library_watched = Mock(
        side_effect=[failure, LibraryData(title="Movies")]
    )
    fetched = fetch_watched_inventory(
        {
            server: [
                UserLibraries(("failed", "f"), {"Movies": "movies"}),
                UserLibraries(("healthy", "h"), {"Movies": "movies"}),
            ]
        }
    )[server]
    assert set(fetched) == {"healthy"}
    movie = MediaItem(
        identifiers=MediaIdentifiers(title="Movie"),
        status=WatchedStatus(
            completed=True,
            time=0,
            viewed_date=datetime(2026, 1, 1, tzinfo=UTC),
        ),
    )
    source = {
        name: UserData(
            libraries={"Movies": LibraryData(title="Movies", movies=[movie])}
        )
        for name in ["failed", "healthy"]
    }
    pending = cleanup_watched(
        source,
        fetched,
        "plex-main",
        "jellyfin-main",
        settings_override(),
        0.0,
        require_destination_scope=True,
    )
    assert [update.target_user for update in pending] == ["healthy"]


@pytest.mark.parametrize("response", [None, {}, {"Items": []}])
def test_jellyfin_empty_history_is_distinct_from_invalid_response(response):
    server = object.__new__(Jellyfin)
    server._env = {}
    server.server_type = "Jellyfin"
    server.server_settings = SimpleNamespace(name="jellyfin-test")
    server.query = Mock(return_value=response)
    result = server.get_user_library_watched("alice", "a", "movies", "m", "Movies")
    if response == {"Items": []}:
        assert result == LibraryData(title="Movies")
    else:
        assert result is None


def test_plex_failed_library_read_is_not_an_empty_history():
    server = object.__new__(Plex)
    server._env = {}
    server.server_settings = SimpleNamespace(name="plex-test")
    user_plex = Mock()
    library = Mock(title="Movies", type="movie")
    user_plex.library.section.side_effect = RuntimeError("read failed")
    assert server.get_user_library_watched("alice", user_plex, library) is None


def test_missing_selected_library_excludes_incomplete_user():
    server = object.__new__(Jellyfin)
    server._env = {}
    server.get_watched = Mock(
        return_value={
            "alice": UserData(libraries={"Movies": LibraryData(title="Movies")}),
        }
    )
    assert fetch_watched_inventory(
        {
            server: [
                UserLibraries(("alice", "a"), {"Movies": "movies", "Shows": "tvshows"}),
            ]
        }
    ) == {server: {}}
