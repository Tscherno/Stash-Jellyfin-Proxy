"""Profile switch year_episode_numbers: scenes grouped into year seasons can be
sent without season/episode numbers (Infuse prints them as "S2024 E1")."""
import asyncio
import json
from dataclasses import replace

import pytest
from starlette.requests import Request

from stash_jellyfin_proxy import runtime
from stash_jellyfin_proxy.endpoints import folder_series as fs, views
from stash_jellyfin_proxy.mapping import series_numbering as sn
from stash_jellyfin_proxy.mapping.scene import format_jellyfin_item
from stash_jellyfin_proxy.players import matcher
from stash_jellyfin_proxy.players.profiles import hardcoded_default, load_profiles

NUMBERS = ("ParentIndexNumber", "IndexNumber")


def _scene(sid, studio, title, tag="Series"):
    return {"id": sid, "title": title, "date": "2024-05-01", "files": [], "tags": [], "performers": [],
            "studio": {"id": studio, "name": "S", "tags": [{"name": tag}]}}


BY_DATE, TITLED = _scene("10", "1", "Plain"), _scene("20", "2", "X S3E4")


@pytest.fixture
def index(monkeypatch):
    monkeypatch.setattr(runtime, "SERIES_TAG", "Series")
    monkeypatch.setattr(runtime, "SERIES_EPISODE_PATTERNS", r"S(\d+)E(\d+)")
    monkeypatch.setattr(runtime, "SERIES_NUMBER_BY_DATE", True)
    monkeypatch.setattr(sn, "_index", sn._build([BY_DATE, TITLED], sn._settings_key()))


@pytest.fixture
def use():
    tokens = []

    def _use(on):
        tokens.append(matcher.set_current_profile(replace(hardcoded_default(), year_episode_numbers=on)))
    yield _use
    for t in reversed(tokens):
        matcher.reset_current_profile(t)


def test_on_by_default_and_configurable():
    p = {x.name: x.year_episode_numbers for x in load_profiles({
        "player.infuse": {}, "player.a": {"year_episode_numbers": "false"}, "player.default": {}})}
    assert p == {"infuse": True, "a": False, "default": True}


def test_series_scene_numbered_by_date(index, use):
    use(True)
    on = format_jellyfin_item(BY_DATE)
    assert [on[k] for k in NUMBERS] == [2024, 1]
    use(False)
    off = format_jellyfin_item(BY_DATE)
    assert not any(k in off for k in NUMBERS)
    assert (off["Type"], off["SeasonId"], off["SeasonName"]) == ("Episode", "season-1-2024", "2024")
    assert off["Etag"] != on["Etag"]


def test_numbers_from_titles_stay(index, use):
    use(False)
    assert [format_jellyfin_item(TITLED)[k] for k in NUMBERS] == [3, 4]


@pytest.mark.parametrize("on", [True, False])
def test_studio_folder_episodes(monkeypatch, use, on):
    async def query(q, variables=None, retries=None):
        if "findScenes" in q:
            return {"data": {"findScenes": {"scenes": [_scene("1", "5", "A", "x"), _scene("2", "5", "B", "x")]}}}
        return {"data": {"findStudio": {"name": "S"}}}

    async def names():
        return None
    monkeypatch.setattr(fs, "stash_query", query)
    monkeypatch.setattr("stash_jellyfin_proxy.mapping.genre.genre_allowed_names", names)
    use(on)
    items = asyncio.run(fs.folder_series_episodes("studio-5"))["Items"]
    assert [i["Id"] for i in items] == ["scene-1", "scene-2"]
    assert [tuple(i.get(k) for k in NUMBERS) for i in items] == (
        [(2024, 1), (2024, 2)] if on else [(None, None)] * 2)


def test_next_up_cache_is_not_shared_between_settings(monkeypatch, use):
    async def compute(limit):
        return [{"Id": str(matcher.current_profile().year_episode_numbers)}]

    async def warm():
        return None
    monkeypatch.setattr(views, "_compute_nextup", compute)
    monkeypatch.setattr(views, "_warm_genre_snapshot", warm)
    monkeypatch.setattr(runtime, "WATCH_STATE_READ_NEXTUP", True)
    monkeypatch.setattr(views, "_NEXTUP_CACHE", {"payload": None, "expires": 0.0})
    req = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})
    for on in (True, False):
        use(on)
        assert json.loads(asyncio.run(views.endpoint_shows_nextup(req)).body)["Items"] == [{"Id": str(on)}]


def test_web_ui_knows_the_switch():
    from stash_jellyfin_proxy.ui import api
    assert api._profile_dict(replace(hardcoded_default(), year_episode_numbers=False))["yearEpisodeNumbers"] is False
