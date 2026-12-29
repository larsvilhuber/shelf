"""Identify a record from a photo of its cover (local patch, not upstream).

Intake → "Record cover" (/intake/cover): the phone camera takes a picture, Shelf posts it
to the cover bridge on the host (`SHELF_COVER_BRIDGE_URL`, a small service
that runs the `claude` command line there), and lists the releases the model
proposes. Each proposal links to the ordinary MusicBrainz search on /music,
where the exact pressing is picked and added as usual: the model only
suggests, MusicBrainz decides what exists, and nothing is written here.

The photo is not stored, by Shelf or by the bridge.
"""

from __future__ import annotations

import logging
import os
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, File, Request, UploadFile

from app import i18n
from app.auth import require_role
from app.config import HTTP_TIMEOUT, MEDIA_TYPES, MUSIC_MEDIA_TYPES
from app.database import get_db
from app.routers.music import _infer_media_type
from app.features import require_feature
from app.services import musicbrainz

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_PHOTO_BYTES = 20 * 1024 * 1024
BRIDGE_TIMEOUT = 180.0
CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}
PROBE_CANDIDATES = 3
PROBE_CALLS = 8
SHOWN_RELEASES = 5


def bridge_url() -> str:
    return (os.environ.get("SHELF_COVER_BRIDGE_URL") or "").rstrip("/")


def enabled() -> bool:
    return bool(bridge_url())


def _search_links(c: dict) -> list[dict]:
    """The /music searches worth offering for one candidate, strictest first."""
    links = []
    seen = set()
    title, artist, catno = c.get("title") or "", c.get("artist") or "", c.get("catalog_number") or ""

    def add(label: str, **params):
        params = {k: v for k, v in params.items() if v}
        key = tuple(sorted(params.items()))
        if params and key not in seen:
            seen.add(key)
            links.append({"label": label, "params": params, "hits": None,
                          "href": "/music?" + urlencode(params)})

    if catno:
        add(i18n.gettext("Catalogue number"), catalog_number=catno, artist=artist)
    add(i18n.gettext("Title and artist"), q=title, artist=artist)
    add(i18n.gettext("Title only"), q=title)
    if catno:
        add(i18n.gettext("Catalogue number only"), catalog_number=catno)
    # MusicBrainz searches whole phrases, so "Bob Dylan at Budokan" misses "At Budokan".
    if artist and title.lower().startswith(artist.lower() + " "):
        add(i18n.gettext("Title without the artist"), q=title[len(artist):].strip(), artist=artist)
    if artist and not artist.lower().startswith("various"):
        add(i18n.gettext("Artist only"), artist=artist)
    return links


async def _probe(candidates: list[dict]) -> None:
    """Run the searches for the likeliest candidates, strictest first, and stop
    at the first that finds releases, so the page says which button works.
    MusicBrainz allows one request a second (throttled in `musicbrainz`), so at
    most PROBE_CALLS requests are made."""
    calls = 0
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        for c in candidates[:PROBE_CANDIDATES]:
            for link in c["links"]:
                if calls >= PROBE_CALLS:
                    return
                p = link["params"]
                calls += 1
                result = await musicbrainz.search_releases(
                    p.get("q", ""), client, artist=p.get("artist"),
                    catalog_number=p.get("catalog_number"), limit=20)
                if not result.found and result.outcome != "no_match":
                    logger.info("MusicBrainz probe stopped: %s", result.outcome)
                    return  # down or rate-limited: leave the counts unknown
                link["hits"] = len(result.payload or []) if result.found else 0
                if link["hits"]:
                    c["best"] = link
                    # Shown with an Add form, so the pressing needs no second search.
                    releases = []
                    for r in (result.payload or [])[:SHOWN_RELEASES]:
                        r = dict(r)
                        mt = _infer_media_type(r)
                        r["shelf_media_type"] = mt
                        r["shelf_media_label"] = i18n.gettext(MEDIA_TYPES[mt]) if mt else i18n.gettext("Choose format")
                        releases.append(r)
                    c["releases"] = releases
                    break


def _render(request: Request, **context):
    with get_db() as db:
        locations = db.execute(
            "SELECT id, name FROM locations_live ORDER BY sort_order, name").fetchall()
    base = {"candidates": [], "seen_text": "", "error": None, "meta": None,
            "locations": locations,
            "music_media_types": {k: MEDIA_TYPES[k] for k in MEDIA_TYPES if k in MUSIC_MEDIA_TYPES}}
    base.update(context)
    return request.app.state.templates.TemplateResponse(request, "music_photo.html", base)


@router.get("/intake/cover")
async def music_photo_page(
    request: Request,
    _=Depends(require_role("editor")),
    __=Depends(require_feature("music")),
):
    return _render(request)


@router.post("/intake/cover")
async def music_photo_identify(
    request: Request,
    photo: UploadFile = File(...),
    _=Depends(require_role("editor")),
    __=Depends(require_feature("music")),
):
    if not enabled():
        return _render(request, error=i18n.gettext(
            "Cover recognition is not set up on this server (SHELF_COVER_BRIDGE_URL)."))
    mime = (photo.content_type or "").lower()
    if not mime.startswith("image/"):
        return _render(request, error=i18n.gettext("Please choose a photo."))
    data = await photo.read(MAX_PHOTO_BYTES + 1)
    if not data:
        return _render(request, error=i18n.gettext("Empty upload"))
    if len(data) > MAX_PHOTO_BYTES:
        return _render(request, error=i18n.gettext("Photo is too large (max 20 MB)"))

    token = os.environ.get("SHELF_COVER_BRIDGE_TOKEN", "")
    try:
        async with httpx.AsyncClient(timeout=BRIDGE_TIMEOUT) as client:
            resp = await client.post(
                f"{bridge_url()}/identify",
                content=data,
                headers={"Content-Type": mime, "Authorization": f"Bearer {token}"},
            )
        answer = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("cover bridge unreachable: %s", e)
        return _render(request, error=i18n.gettext(
            "The cover recognition service did not answer. Try again in a moment."))
    if not answer.get("ok"):
        logger.warning("cover bridge refused (%s): %s", resp.status_code, answer.get("error"))
        return _render(request, error=i18n.gettext("Cover recognition failed: %(why)s")
                       % {"why": answer.get("error") or resp.status_code})

    candidates = [c for c in answer.get("candidates") or [] if isinstance(c, dict)]
    candidates.sort(key=lambda c: CONFIDENCE_ORDER.get(c.get("confidence"), 3))
    for c in candidates:
        c["links"] = _search_links(c)
    try:
        await _probe(candidates)
    except httpx.HTTPError as e:  # the links still work; only the counts are missing
        logger.info("MusicBrainz probe failed: %s", e)
    logger.info("cover photo: %d candidate(s) in %ss", len(candidates), answer.get("seconds"))
    return _render(
        request,
        candidates=candidates,
        seen_text=answer.get("seen_text") or "",
        meta={"model": answer.get("model"), "seconds": answer.get("seconds")},
        error=None if candidates else i18n.gettext(
            "No release was recognised in this photo. Try a straighter, closer photo of the front cover."),
    )
