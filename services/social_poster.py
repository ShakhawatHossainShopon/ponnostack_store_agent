"""Multi-Photo Facebook Page Auto-Publisher for PonnoStack Store Agent (:5070).

Polls ZelloMarket (`api/social.php?action=agent_poll`) for due in-stock scheduled posts,
downloads all selected product catalog images locally (bypassing supplier CDN blocks against FB crawlers),
uploads each photo as unpublished (`published=false`) to Facebook Graph API v21.0,
and publishes them together as ONE Multi-Photo post via `/{page_id}/feed` (`attached_media[]`).
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from core.config import (
    FB_PAGE_ACCESS_TOKEN,
    FB_PAGE_ID,
    PONNOSTACK_STORE_API_KEY,
    PONNOSTACK_STORE_CATALOG_PUSH_URL,
    SOCIAL_API_URL,
)

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"

_poll_lock = threading.Lock()
_social_stats: dict[str, Any] = {
    "enabled": True,
    "social_api_url": "",
    "last_poll_ts": None,
    "last_publish_ok": None,
    "last_error": "",
    "published_session_count": 0,
}


def resolve_social_api_url() -> str:
    if SOCIAL_API_URL:
        return SOCIAL_API_URL
    cat_url = (PONNOSTACK_STORE_CATALOG_PUSH_URL or "").strip()
    if cat_url.endswith("/api/sync_catalog.php"):
        return cat_url.replace("/api/sync_catalog.php", "/api/social.php")
    return ""


def get_social_status() -> dict[str, Any]:
    out = dict(_social_stats)
    out["social_api_url"] = resolve_social_api_url()
    return out


def _download_image_bytes(client: httpx.Client, url: str) -> tuple[bytes, str, str] | None:
    """Download product image bytes with browser headers so supplier CDNs return full HD JPEG/PNG/WEBP."""
    try:
        parsed = urlparse(url)
        referer = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
        hdrs = {
            "User-Agent": BROWSER_UA,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        }
        if referer:
            hdrs["Referer"] = referer
        r = client.get(url, headers=hdrs, follow_redirects=True, timeout=20.0)
        if r.status_code != 200 or not r.content or len(r.content) < 512:
            return None
        ctype = (r.headers.get("content-type") or "image/jpeg").split(";")[0].strip().lower()
        if not ctype.startswith("image/"):
            ctype = "image/jpeg"
        ext = "jpg"
        if "png" in ctype:
            ext = "png"
        elif "webp" in ctype:
            ext = "webp"
        elif "gif" in ctype:
            ext = "gif"
        return r.content, f"product_photo.{ext}", ctype
    except Exception:
        return None


def _upload_photo_node(
    client: httpx.Client,
    page_id: str,
    token: str,
    image_url: str,
    published: bool,
    caption: str = "",
) -> tuple[str | None, str]:
    """Upload one photo to /{page_id}/photos (multipart bytes first, URL fallback)."""
    endpoint = f"{GRAPH_API_BASE}/{page_id}/photos"
    data: dict[str, str] = {
        "access_token": token,
        "published": "true" if published else "false",
    }
    if published and caption:
        data["caption"] = caption

    dl = _download_image_bytes(client, image_url)
    try:
        if dl is not None:
            raw_bytes, filename, mime = dl
            resp = client.post(
                endpoint,
                data=data,
                files={"source": (filename, raw_bytes, mime)},
                timeout=45.0,
            )
        else:
            data["url"] = image_url
            resp = client.post(endpoint, data=data, timeout=40.0)

        body = resp.json() if resp.content else {}
        if resp.is_success and isinstance(body, dict) and body.get("id"):
            return str(body["id"]), ""
        err_msg = (
            (body.get("error") or {}).get("message")
            if isinstance(body, dict)
            else ""
        ) or f"HTTP {resp.status_code}"
        return None, str(err_msg)
    except Exception as exc:
        return None, str(exc)


def publish_multi_photo_post(
    page_id: str,
    token: str,
    caption: str,
    images: list[str],
) -> dict[str, Any]:
    """Publish a single or multi-photo (all catalog images) Facebook Page post."""
    page_id = (page_id or "").strip()
    token = (token or "").strip()
    if not page_id or not token:
        return {"ok": False, "error": "FB_PAGE_ID or FB_PAGE_ACCESS_TOKEN is not configured."}

    clean_imgs = [str(u).strip() for u in (images or []) if str(u).strip().startswith(("http://", "https://"))][:10]

    with httpx.Client(timeout=45.0) as client:
        # Case 1: Text-only fallback
        if not clean_imgs:
            try:
                resp = client.post(
                    f"{GRAPH_API_BASE}/{page_id}/feed",
                    data={"message": caption, "access_token": token},
                    timeout=30.0,
                )
                body = resp.json() if resp.content else {}
                if resp.is_success and body.get("id"):
                    fb_id = str(body["id"])
                    return {"ok": True, "fb_post_id": fb_id, "fb_permalink": f"https://www.facebook.com/{fb_id}"}
                err = (body.get("error") or {}).get("message") if isinstance(body, dict) else resp.text[:250]
                return {"ok": False, "error": f"Facebook API error ({resp.status_code}): {err}"}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        # Case 2: Single photo post
        if len(clean_imgs) == 1:
            photo_id, err = _upload_photo_node(client, page_id, token, clean_imgs[0], published=True, caption=caption)
            if photo_id:
                return {
                    "ok": True,
                    "fb_post_id": photo_id,
                    "fb_permalink": f"https://www.facebook.com/{photo_id}",
                }
            return {"ok": False, "error": f"Facebook photo upload error: {err}"}

        # Case 3: Multi-photo catalog post (all product images in ONE Facebook post!)
        media_fbids: list[str] = []
        last_err = ""
        for img_url in clean_imgs:
            pid, err = _upload_photo_node(client, page_id, token, img_url, published=False)
            if pid:
                media_fbids.append(pid)
            else:
                last_err = err

        if not media_fbids:
            return {"ok": False, "error": f"Could not upload any product catalog photos: {last_err}"}

        if len(media_fbids) == 1:
            # Only 1 photo succeeded — publish via feed with that single attached_media
            attached = {"attached_media[0]": json.dumps({"media_fbid": media_fbids[0]})}
        else:
            attached = {
                f"attached_media[{idx}]": json.dumps({"media_fbid": mid})
                for idx, mid in enumerate(media_fbids)
            }

        payload = {"message": caption, "access_token": token, **attached}
        try:
            resp = client.post(f"{GRAPH_API_BASE}/{page_id}/feed", data=payload, timeout=45.0)
            body = resp.json() if resp.content else {}
            if resp.is_success and isinstance(body, dict) and body.get("id"):
                fb_id = str(body["id"])
                return {
                    "ok": True,
                    "fb_post_id": fb_id,
                    "fb_permalink": f"https://www.facebook.com/{fb_id}",
                    "photos_published": len(media_fbids),
                }
            err = (body.get("error") or {}).get("message") if isinstance(body, dict) else resp.text[:250]
            return {"ok": False, "error": f"Facebook multi-photo feed error ({resp.status_code}): {err}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def poll_and_publish_due_posts() -> dict[str, Any]:
    """Poll ZelloMarket social API for due posts and publish them to Facebook."""
    social_url = resolve_social_api_url()
    if not social_url:
        return {"ok": False, "skipped": True, "reason": "SOCIAL_API_URL not resolved"}

    if not _poll_lock.acquire(blocking=False):
        return {"ok": True, "skipped": True, "reason": "already_polling"}

    try:
        _social_stats["last_poll_ts"] = int(time.time())
        headers = {
            "User-Agent": BROWSER_UA,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if PONNOSTACK_STORE_API_KEY:
            headers["X-API-Key"] = PONNOSTACK_STORE_API_KEY

        with httpx.Client(timeout=20.0) as client:
            resp = client.post(f"{social_url}?action=agent_poll", json={}, headers=headers)
            if not resp.is_success:
                _social_stats["last_error"] = f"Poll HTTP {resp.status_code}"
                return {"ok": False, "status_code": resp.status_code}

            data = resp.json() if resp.content else {}
            due_posts = data.get("due_posts") or []
            if not due_posts:
                return {"ok": True, "due": 0}

            page_id = str(data.get("fb_page_id") or FB_PAGE_ID or "").strip()
            token = str(data.get("fb_page_access_token") or FB_PAGE_ACCESS_TOKEN or "").strip()

            published_cnt = 0
            for post in due_posts:
                post_id = int(post.get("id") or 0)
                caption = str(post.get("caption") or "")
                images = post.get("images") or []

                pub_res = publish_multi_photo_post(page_id, token, caption, images)
                _social_stats["last_publish_ok"] = bool(pub_res.get("ok"))
                if pub_res.get("ok"):
                    published_cnt += 1
                    _social_stats["published_session_count"] = int(_social_stats["published_session_count"]) + 1
                    _social_stats["last_error"] = ""
                else:
                    _social_stats["last_error"] = str(pub_res.get("error") or "Publish error")

                # Report result back so server auto-cleans queue & permanently locks duplicate history
                try:
                    client.post(
                        f"{social_url}?action=publish_result",
                        json={
                            "post_id": post_id,
                            "ok": bool(pub_res.get("ok")),
                            "fb_post_id": pub_res.get("fb_post_id") or "",
                            "fb_permalink": pub_res.get("fb_permalink") or "",
                            "error": pub_res.get("error") or "",
                        },
                        headers=headers,
                        timeout=15.0,
                    )
                except Exception:
                    pass

            return {"ok": True, "due": len(due_posts), "published": published_cnt}
    except Exception as exc:
        _social_stats["last_error"] = str(exc)
        return {"ok": False, "error": str(exc)}
    finally:
        _poll_lock.release()
