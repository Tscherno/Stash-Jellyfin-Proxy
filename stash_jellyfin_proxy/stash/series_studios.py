"""Which studios act as a Series.

A scene is an Episode when its studio *or any ancestor* carries SERIES_TAG
(mapping.scene.is_series_scene), and the episode's SeriesId points at its
direct studio. Tagging a network studio (e.g. a parent that only groups
sub-sites) therefore turns every sub-studio into a show. The Series views
used to list only the tagged studios themselves, so a network showed up as
an empty series while its episodes pointed at series nobody listed.

`effective_series_studios()` resolves the tag the same way episodes do:
the tagged studios plus all their descendants, keeping only studios that
own scenes directly. A studio counts as favorite when it or any ancestor
up to the tagged studio has Stash's `favorite` flag.
"""
import logging
import random
import time
from typing import Any, Dict, List

from stash_jellyfin_proxy import runtime
from stash_jellyfin_proxy.stash.client import stash_query
from stash_jellyfin_proxy.stash.tags import get_or_create_tag

logger = logging.getLogger("stash-jellyfin-proxy")

_TTL_SECONDS = 60.0
_MAX_DEPTH = 6
_cache: Dict[str, Any] = {"key": None, "expires": 0.0, "value": []}

_FIELDS = "id name scene_count favorite created_at"


def invalidate() -> None:
    _cache["expires"] = 0.0


async def effective_series_studios() -> List[Dict[str, Any]]:
    """Return [{id, name, scene_count, favorite, created_at}] for every
    studio that shows up as a Series. Cached for a minute."""
    if not runtime.SERIES_TAG:
        return []
    now = time.time()
    if _cache["key"] == runtime.SERIES_TAG and _cache["expires"] > now:
        return _cache["value"]

    tag_id = await get_or_create_tag(runtime.SERIES_TAG)
    if not tag_id:
        return []
    res = await stash_query(
        f"""query TaggedSeriesStudios($tid: [ID!]) {{
            findStudios(studio_filter: {{tags: {{value: $tid, modifier: INCLUDES}}}}, filter: {{per_page: -1}}) {{
                studios {{ {_FIELDS} }}
            }}
        }}""",
        {"tid": [tag_id]},
    )
    level = ((res or {}).get("data") or {}).get("findStudios", {}).get("studios", []) or []
    for s in level:
        s["favorite"] = bool(s.get("favorite"))

    seen: Dict[str, Dict[str, Any]] = {}
    depth = 0
    while level and depth < _MAX_DEPTH:
        fresh = [s for s in level if s["id"] not in seen]
        for s in fresh:
            seen[s["id"]] = s
        if not fresh:
            break
        fav_by_id = {s["id"]: s["favorite"] for s in fresh}
        res = await stash_query(
            f"""query ChildStudios($pids: [ID!]) {{
                findStudios(studio_filter: {{parents: {{value: $pids, modifier: INCLUDES}}}}, filter: {{per_page: -1}}) {{
                    studios {{ {_FIELDS} parent_studio {{ id }} }}
                }}
            }}""",
            {"pids": list(fav_by_id)},
        )
        children = ((res or {}).get("data") or {}).get("findStudios", {}).get("studios", []) or []
        for c in children:
            parent_id = (c.pop("parent_studio", None) or {}).get("id")
            c["favorite"] = bool(c.get("favorite")) or fav_by_id.get(parent_id, False)
        level = children
        depth += 1

    value = [s for s in seen.values() if (s.get("scene_count") or 0) > 0]
    value.sort(key=lambda s: (s.get("name") or "").lower())
    _cache.update(key=runtime.SERIES_TAG, expires=now + _TTL_SECONDS, value=value)
    logger.debug(f"Effective series studios: {len(value)}")
    return value


def sort_studios(studios: List[Dict[str, Any]], sort: str, direction: str) -> List[Dict[str, Any]]:
    """Apply a folder sort (as returned by get_stash_sort_params) in Python."""
    out = list(studios)
    if sort == "random":
        random.shuffle(out)
        return out
    if sort == "created_at":
        key = lambda s: s.get("created_at") or ""
    elif sort in ("scenes_count", "scene_count"):
        key = lambda s: s.get("scene_count") or 0
    else:
        key = lambda s: (s.get("name") or "").lower()
    out.sort(key=key, reverse=(str(direction).upper() == "DESC"))
    return out
