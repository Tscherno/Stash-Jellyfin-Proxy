"""Stash captions as Jellyfin subtitle streams.

Shared by the item mapper and PlaybackInfo so both advertise the same
tracks. `Index` is the MediaStreams position (0 video, 1 audio, then the
captions) and `DeliveryUrl` carries that same index, which is what
`endpoint_subtitle` maps back to a Stash caption.
"""
import re
from typing import Any, Dict, List

# Video and audio always come first; the audio entry is synthesized when
# the scene has none, so captions start at 2 in every payload.
FIRST_SUBTITLE_INDEX = 2

_LANG_NAMES = {
    "en": "English", "de": "German", "es": "Spanish",
    "fr": "French", "it": "Italian", "nl": "Dutch",
    "pt": "Portuguese", "ja": "Japanese", "ko": "Korean",
    "zh": "Chinese", "ru": "Russian", "und": "Unknown",
}

_VTT_TIMING = re.compile(
    r"^(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})[ \t]+-->[ \t]+(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})"
)


def caption_format(caption: Dict[str, Any]) -> str:
    """`srt` or `vtt`; anything else is offered as VTT."""
    caption_type = (caption.get("caption_type") or "").lower()
    return caption_type if caption_type in ("srt", "vtt") else "vtt"


def subtitle_streams(item_id: str, captions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    streams = []
    for idx, caption in enumerate(captions):
        index = FIRST_SUBTITLE_INDEX + idx
        ext = caption_format(caption)
        lang_code = caption.get("language_code") or "und"
        if lang_code == "00":  # Stash's marker for "no language in the file name"
            lang_code = "und"
        display_lang = _LANG_NAMES.get(lang_code, lang_code.upper())
        streams.append({
            "Index": index,
            "Type": "Subtitle",
            "Codec": "srt" if ext == "srt" else "webvtt",
            "Language": lang_code,
            "DisplayLanguage": display_lang,
            "DisplayTitle": f"{display_lang} ({ext.upper()})",
            "Title": display_lang,
            "IsDefault": idx == 0,
            "IsForced": False,
            "IsExternal": True,
            "IsTextSubtitleStream": True,
            "SupportsExternalStream": True,
            "DeliveryMethod": "External",
            "DeliveryUrl": f"/Videos/{item_id}/{item_id}/Subtitles/{index}/0/Stream.{ext}",
        })
    return streams


def vtt_to_srt(data: bytes) -> bytes:
    """Stash serves every caption as WebVTT, even when asked for SRT.
    Clients that were promised SRT get real SRT; other input is unchanged."""
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("WEBVTT"):
        return data
    cues = []
    for block in re.split(r"\n{2,}", text):
        lines = block.strip("\n").split("\n")
        for pos, line in enumerate(lines[:2]):
            match = _VTT_TIMING.match(line)
            if not match:
                continue
            h1, m1, s1, f1, h2, m2, s2, f2 = match.groups()
            timing = (f"{int(h1 or 0):02d}:{m1}:{s1},{f1} --> "
                      f"{int(h2 or 0):02d}:{m2}:{s2},{f2}")
            body = "\n".join(lines[pos + 1:]).strip()
            if body:
                cues.append(f"{len(cues) + 1}\n{timing}\n{body}\n")
            break
    return "\n".join(cues).encode("utf-8")
