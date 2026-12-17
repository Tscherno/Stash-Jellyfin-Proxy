"""Favorites rails for Infuse's per-type IsFavorite probes (Series,
Episode, BoxSet) and the matching favorite toggles."""
import asyncio

import pytest

from stash_jellyfin_proxy import runtime
from stash_jellyfin_proxy.endpoints import favorite_rails, user_actions


def test_rail_kind_only_for_single_supported_type():
    assert favorite_rails.favorite_rail_kind(["series"]) == "series"
    assert favorite_rails.favorite_rail_kind(["episode"]) == "episode"
    assert favorite_rails.favorite_rail_kind(["boxset"]) == "boxset"
    assert favorite_rails.favorite_rail_kind(["movie"]) is None
    assert favorite_rails.favorite_rail_kind(["series", "movie"]) is None
    assert favorite_rails.favorite_rail_kind([]) is None


@pytest.fixture
def plumbing(monkeypatch):
    monkeypatch.setattr(runtime, "SERIES_TAG", "SERIES")
    monkeypatch.setattr(runtime, "FAVORITE_TAG", "Favorites")
    monkeypatch.setattr(runtime, "TAG_GROUPS", ["Watchlist"])


def test_boxset_rail_drops_plumbing_tags_and_pages(monkeypatch, plumbing):
    tags = [{"id": str(i), "name": n, "scene_count": i}
            for i, n in enumerate(["favorites", "Beach", "Series", "Watchlist", "Pool", "Gym"])]

    async def fake_query(q, v=None):
        return {"data": {"findTags": {"tags": tags}}}

    monkeypatch.setattr(favorite_rails, "stash_query", fake_query)
    items, total = asyncio.run(favorite_rails.favorite_rail(
        "boxset", 1, 1, scene_fields="", sort_field="", sort_direction="ASC",
        folder_sort="name", folder_dir="ASC"))
    assert total == 3
    assert [i["Name"] for i in items] == ["Pool"]
    assert items[0]["Id"] == "tagitem-4"
    assert items[0]["IsFolder"] is True and items[0]["Type"] == "BoxSet"
    assert items[0]["UserData"]["IsFavorite"] is True


def test_series_exclusion_empty_without_series_studios(monkeypatch, plumbing):
    async def no_ids():
        return []
    monkeypatch.setattr(favorite_rails, "series_studio_ids", no_ids)
    assert asyncio.run(favorite_rails.series_studio_exclusion()) == (None, {})


def _call(endpoint, item_id):
    class Req:
        path_params = {"item_id": item_id}
    return asyncio.run(endpoint(Req()))


def test_series_and_tag_toggles_write_native_flags(monkeypatch):
    calls = []

    async def fake_query(q, v=None):
        calls.append((q, v))
        return {"data": {}}

    monkeypatch.setattr(user_actions, "stash_query", fake_query)
    _call(user_actions.endpoint_user_item_favorite, "series-42")
    _call(user_actions.endpoint_user_item_unfavorite, "tagitem-7")
    assert "studioUpdate" in calls[0][0]
    assert calls[0][1] == {"input": {"id": "42", "favorite": True}}
    assert "tagUpdate" in calls[1][0]
    assert calls[1][1] == {"input": {"id": "7", "favorite": False}}


# --- Series = SERIES-tagged studios plus their sub-studios ------------------

from stash_jellyfin_proxy.stash import series_studios


def test_network_studio_expands_to_sub_studios_with_inherited_favorite(monkeypatch):
    monkeypatch.setattr(runtime, "SERIES_TAG", "Series")
    series_studios.invalidate()

    async def fake_tag(name):
        return "882"

    async def fake_query(q, v=None):
        if "TaggedSeriesStudios" in q:
            return {"data": {"findStudios": {"studios": [
                {"id": "1", "name": "Network", "scene_count": 0, "favorite": True},
                {"id": "2", "name": "Plain Show", "scene_count": 5, "favorite": False},
            ]}}}
        pids = set(v["pids"])
        kids = [
            {"id": "10", "name": "Sub B", "scene_count": 3, "favorite": False, "parent_studio": {"id": "1"}},
            {"id": "11", "name": "sub a", "scene_count": 4, "favorite": False, "parent_studio": {"id": "1"}},
            {"id": "12", "name": "Empty", "scene_count": 0, "favorite": False, "parent_studio": {"id": "1"}},
        ]
        return {"data": {"findStudios": {"studios": [dict(k) for k in kids if k["parent_studio"]["id"] in pids]}}}

    monkeypatch.setattr(series_studios, "get_or_create_tag", fake_tag)
    monkeypatch.setattr(series_studios, "stash_query", fake_query)
    out = asyncio.run(series_studios.effective_series_studios())
    series_studios.invalidate()
    assert [s["name"] for s in out] == ["Plain Show", "sub a", "Sub B"]
    assert {s["id"]: s["favorite"] for s in out} == {"2": False, "11": True, "10": True}
