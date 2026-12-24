"""Next Up: which episode is offered per series, and that the work does not
grow with the number of series studios."""
import asyncio
import re

import pytest

from stash_jellyfin_proxy import runtime
from stash_jellyfin_proxy.endpoints import views


def _scene(sid, studio, title, played=None, created="2024-01-01"):
    return {"id": sid, "title": title, "date": None, "created_at": created, "files": [], "tags": [],
            "performers": [], "play_count": 1 if played else 0, "last_played_at": played,
            "studio": {"id": studio, "name": f"S{studio}", "tags": [{"name": "Series"}]}}


@pytest.fixture
def stash(monkeypatch):
    """Answers the way Stash does: only the asked-for studios and scenes."""
    data = {"scenes": [], "studios": [], "calls": []}

    async def query(q, variables=None, retries=None):
        v = variables or {}
        data["calls"].append((q, v))
        if "findStudios" in q:
            return {"data": {"findStudios": {"studios": [{"id": s, "name": s} for s in data["studios"]]}}}
        single = re.findall(r"(\w+): findScene\(id: (\d+)\)", q)
        if single:
            by_id = {s["id"]: s for s in data["scenes"]}
            return {"data": {alias: by_id.get(i) for alias, i in single}}
        found = [s for s in data["scenes"] if s["studio"]["id"] in v["sid"]]
        if "play_count: {" in q:
            found = [s for s in found if s["play_count"]]
        return {"data": {"findScenes": {"scenes": found}}}

    async def tag(_name):
        return "882"

    monkeypatch.setattr(views, "stash_query", query)
    monkeypatch.setattr("stash_jellyfin_proxy.stash.tags.get_or_create_tag", tag)
    monkeypatch.setattr(runtime, "SERIES_TAG", "Series")
    monkeypatch.setattr(runtime, "SERIES_EPISODE_PATTERNS", r"S(\d+)E(\d+)")

    def load(*scenes):
        data["scenes"] = list(scenes)
        data["studios"] = sorted({s["studio"]["id"] for s in scenes})
        return data
    return load


def _next_up(limit=20):
    return [i["Id"] for i in asyncio.run(views._compute_nextup(limit))]


def test_offers_next_unplayed_episode_after_the_last_played(stash):
    stash(_scene("1", "1", "S1E1", "2025-01-02"), _scene("2", "1", "S1E2", "2025-01-01"),
          _scene("3", "1", "S1E3"), _scene("4", "1", "S2E1"))
    assert _next_up() == ["scene-3"]


def test_earlier_unplayed_episodes_are_not_offered(stash):
    stash(_scene("1", "1", "S1E1"), _scene("2", "1", "S1E2", "2025-01-01"), _scene("3", "1", "S2E1"))
    assert _next_up() == ["scene-3"]


def test_skips_series_that_are_untouched_or_caught_up(stash):
    stash(_scene("1", "1", "S1E1"), _scene("2", "2", "S1E1"), _scene("3", "2", "S1E2", "2025-01-01"))
    assert _next_up() == []


def test_unnumbered_episodes_follow_in_order_added(stash):
    stash(_scene("1", "1", "A", "2025-01-01", created="2024-01-01"),
          _scene("10", "1", "B", created="2024-03-01"), _scene("9", "1", "C", created="2024-02-01"))
    assert _next_up() == ["scene-9"]


def _library(studios):
    out = []
    for n in range(1, studios + 1):
        # Every other series is caught up; higher n was watched later.
        out.append(_scene(str(n * 10), str(n), "S1E1", f"2025-01-01T{n:06d}"))
        if n % 2:
            out.append(_scene(str(n * 10 + 1), str(n), "S1E2"))
    return out


def test_most_recent_first_and_filled_up_past_caught_up_series(stash):
    stash(*_library(200))
    assert _next_up(60) == [f"scene-{n * 10 + 1}" for n in range(199, 79, -2)]


def test_query_count_does_not_grow_with_the_library(stash):
    small = stash(*_library(100))
    _next_up()
    first = len(small["calls"])
    small["calls"].clear()
    stash(*_library(1000))
    _next_up()
    assert len(small["calls"]) == first <= 6


def test_scene_deleted_in_between_is_left_out(stash, monkeypatch):
    data = stash(_scene("1", "1", "S1E1", "2025-01-01"), _scene("2", "1", "S1E2"))
    query = views.stash_query

    async def deleting(q, variables=None, retries=None):
        if "findScene(id" in q:
            data["scenes"] = data["scenes"][:1]
        return await query(q, variables)
    monkeypatch.setattr(views, "stash_query", deleting)
    assert _next_up() == []
