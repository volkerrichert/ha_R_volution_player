"""Tests for the media search."""

import pytest
from homeassistant.components.media_player import (
    MediaClass,
    MediaPlayerEntityFeature,
    SearchError,
    SearchMediaQuery,
)
from homeassistant.core import HomeAssistant

from custom_components.r_volution_player.media_player import (
    MAX_SEARCH_RESULTS,
    RVolutionPlayer,
)

from .common import API_URL, FakeHttp, FakePlayer, fingerprint_mismatch

AUTH_URL = f"{API_URL}Auth"
MENU_URL = f"{API_URL}Menu"


def item(kind: str, title: str) -> dict[str, str]:
    """Return a menu item whose id is derived from its title."""
    return {"Id": title.lower().replace(" ", "-"), "Type": kind, "Text": title}


MENUS = {
    "All": [
        item("Movie", "The Return of Example"),
        item("Movie", "Example"),
        item("TVShow", "Example"),
        item("Movie", "Example Two"),
        item("CustomGroup", "Example Series"),
        item("Movie", "Éxämple: Straße, Part 3"),
        item("Movie", "Something Else"),
    ],
    # Repeats single movies and adds those that are part of a series.
    "TopMovies": [item("Movie", "Example"), item("Movie", "Example Series 1")],
}


def menu(kwargs: dict) -> dict:
    """Answer a menu request by name; folders opened by id have one child."""
    body = kwargs["json"]
    buttons = MENUS.get(body.get("ByName"), [item("Movie", "Example Inside")])
    return {"Menu": {"Name": "x", "Buttons": buttons}}


@pytest.fixture
async def searcher(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup, entity_id
) -> RVolutionPlayer:
    """Return the media player with a collection."""
    cloud.on("POST", MENU_URL, menu)
    entry = await setup(collection=True)
    found = entity_id("media_player", f"{entry.entry_id}_media_player")
    entity = hass.data["entity_components"]["media_player"].get_entity(found)
    assert entity.supported_features & MediaPlayerEntityFeature.SEARCH_MEDIA
    return entity


async def search(entity: RVolutionPlayer, text: str, **kwargs) -> list[str]:
    """Return the titles found."""
    result = await entity.async_search_media(
        SearchMediaQuery(search_query=text, **kwargs)
    )
    return [found.title for found in result.result]


def menus_requested(cloud: FakeHttp) -> list[tuple[str, str | None]]:
    """Return collection and name (or id) of the requested menus."""
    bodies = [request["json"] for request in cloud.requests(MENU_URL)]
    return [(b["Collection"], b.get("ByName") or b["ById"]) for b in bodies]


async def test_best_match_first(searcher: RVolutionPlayer) -> None:
    """Exact and playable matches come first, and nothing twice."""
    assert await search(searcher, "example") == [
        "Example",  # the movie
        "Example",  # the show
        "Example Series 1",
        "Éxämple: Straße, Part 3",
        "Example Two",
        "The Return of Example",
        "Example Series",
    ]
    result = await searcher.async_search_media(SearchMediaQuery(search_query="example"))
    assert [found.can_play for found in result.result[:2]] == [True, False]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("EXAMPLE strasse", ["Éxämple: Straße, Part 3"]),
        ("3 part", ["Éxämple: Straße, Part 3"]),
        ("some", ["Something Else"]),
        ("example missing", []),
        ("", []),
        (" ?! ", []),
    ],
)
async def test_words(searcher: RVolutionPlayer, text: str, expected: list[str]) -> None:
    """All words must occur; case, accents, punctuation and order do not matter."""
    assert await search(searcher, text) == expected


async def test_filter(searcher: RVolutionPlayer) -> None:
    """Results can be limited to media classes."""
    assert await search(
        searcher, "example", media_filter_classes=[MediaClass.TV_SHOW]
    ) == ["Example"]


async def test_result_limit(searcher: RVolutionPlayer, cloud: FakeHttp) -> None:
    """The number of results is limited."""
    buttons = [item("Movie", f"Example {n}") for n in range(MAX_SEARCH_RESULTS + 5)]
    cloud.on("POST", MENU_URL, {"Menu": {"Buttons": buttons}})
    assert len(await search(searcher, "example")) == MAX_SEARCH_RESULTS


WHOLE = [("col1", "All"), ("col1", "TopMovies")]


@pytest.mark.parametrize(
    ("kind", "media_id", "expected"),
    [
        (None, None, WHOLE),
        ("channels", "root", WHOLE),
        ("video", "media-source://x/y", WHOLE),
        ("app", "col1", WHOLE),
        ("channels", "StartMenuByName/col1/All", WHOLE),
        (
            "channels",
            "StartMenuByName/col1/Movies",
            [("col1", "Movies"), ("col1", "TopMovies")],
        ),
        ("channels", "StartMenuByName/col1/TVShows", [("col1", "TVShows")]),
        ("playlist", "CustomGroup/col1/series", [("col1", "series")]),
        ("genre", "Category/col1/drama", [("col1", "drama")]),
    ],
)
async def test_searched_folders(
    searcher: RVolutionPlayer, cloud: FakeHttp, kind, media_id, expected
) -> None:
    """The opened folder is searched, or the whole collection."""
    found = await search(
        searcher, "example", media_content_type=kind, media_content_id=media_id
    )
    assert found
    assert sorted(menus_requested(cloud)) == sorted(expected)


async def test_all_collections(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup, entity_id
) -> None:
    """Without a folder every collection is searched."""
    infos = [{"Collection": c, "Alias": c} for c in ("col1", "col2")]
    cloud.on("POST", AUTH_URL, {"Key": "auth", "CollectionInfos": infos})
    cloud.on("POST", MENU_URL, menu)
    entry = await setup(collection=True)
    found = entity_id("media_player", f"{entry.entry_id}_media_player")
    entity = hass.data["entity_components"]["media_player"].get_entity(found)
    assert (await search(entity, "something")) == ["Something Else"] * 2
    assert sorted(menus_requested(cloud)) == sorted(
        [*WHOLE, ("col2", "All"), ("col2", "TopMovies")]
    )


@pytest.mark.parametrize("answer", [TimeoutError(), {}, fingerprint_mismatch()])
@pytest.mark.parametrize("failing", ["All", "TopMovies"])
async def test_request_failed(
    searcher: RVolutionPlayer, cloud: FakeHttp, answer, failing: str
) -> None:
    """If one of the requests fails, the search reports an error."""
    cloud.on(
        "POST",
        MENU_URL,
        lambda kw: answer if kw["json"]["ByName"] == failing else menu(kw),
    )
    with pytest.raises(SearchError) as err:
        await search(searcher, "example")
    assert err.value.translation_key == "collection_request_failed"


@pytest.mark.parametrize(
    ("kind", "media_id", "error"),
    [
        ("music", "a/b/c", "unsupported_media_type"),
        ("channels", "non/sense", "unknown_media"),
        ("channels", "Other/col1/a", "unknown_media"),
        ("genre", "Category/other/a", "collection_not_found"),
    ],
)
async def test_unknown_folder(
    searcher: RVolutionPlayer, kind: str, media_id: str, error: str
) -> None:
    """An unknown folder is reported as a search error with its details."""
    with pytest.raises(SearchError) as err:
        await search(
            searcher, "example", media_content_type=kind, media_content_id=media_id
        )
    assert err.value.translation_key == error
    assert err.value.translation_placeholders
