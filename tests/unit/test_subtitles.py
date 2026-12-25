"""Subtitle streams advertised to clients and the files behind them."""
import asyncio

import pytest
from starlette.requests import Request

from stash_jellyfin_proxy.endpoints import stream
from stash_jellyfin_proxy.mapping.subtitles import subtitle_streams, vtt_to_srt

CAPTIONS = [
    {"language_code": "de", "caption_type": "srt"},
    {"language_code": "en", "caption_type": "srt"},
    {"language_code": "00", "caption_type": "vtt"},
]

VTT = "WEBVTT\n\n1\n00:00:03.440 --> 00:00:03.900\nGrüße\n\n00:07.700 --> 01:00:14.420 align:start\nZwei\nZeilen\n".encode()
SRT = "1\n00:00:03,440 --> 00:00:03,900\nGrüße\n\n2\n00:00:07,700 --> 01:00:14,420\nZwei\nZeilen\n".encode()


def test_vtt_becomes_srt():
    assert vtt_to_srt(VTT) == SRT
    assert vtt_to_srt(VTT.replace(b"\n", b"\r\n")) == SRT


def test_real_srt_is_untouched():
    assert vtt_to_srt(SRT) == SRT


def test_unknown_language_marker():
    assert subtitle_streams("scene-7", CAPTIONS)[2]["Language"] == "und"


@pytest.mark.parametrize("pos,lang", [(0, "de"), (1, "en"), (2, "00")])
def test_delivery_url_leads_to_the_advertised_caption(monkeypatch, pos, lang):
    entry = subtitle_streams("scene-7", CAPTIONS)[pos]
    index = int(entry["DeliveryUrl"].split("/")[5])
    assert index == entry["Index"] == pos + 2
    asked = []

    async def query(*args, **kwargs):
        return {"data": {"findScene": {"captions": CAPTIONS}}}

    async def fetch(url, **kwargs):
        asked.append(url)
        return VTT, "text/vtt", {}

    monkeypatch.setattr(stream, "stash_query", query)
    monkeypatch.setattr(stream, "fetch_from_stash", fetch)
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b"",
                       "path_params": {"item_id": "scene-7", "subtitle_index": str(index)}})
    response = asyncio.run(stream.endpoint_subtitle(request))
    assert f"lang={lang}&" in asked[0]
    assert response.body == (SRT if pos < 2 else VTT)
