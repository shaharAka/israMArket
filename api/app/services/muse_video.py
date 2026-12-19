"""One Meta job per reservation. A failed poll never authorizes a new job."""
import hashlib
import re
import time

import httpx

from app.config import get_settings

MODEL = "muse-video-2.0"
RATE = 80_000  # micro-USD per input or output second
DOWNLOAD_LIMIT = 48 * 1024 * 1024


class Rejected(Exception):
    """Submission was refused before any job was created."""

    def __init__(self, allow_fallback):
        super().__init__()
        self.allow_fallback = allow_fallback


def render(inputs, seconds, user_id):
    settings = get_settings()
    url = settings.meta_model_base_url.rstrip("/") + "/videos"
    data = {
        "model": MODEL, "duration": seconds, "ratio": "9:16", "resolution": "720p",
        "safety_identifier": hashlib.sha256(f"isramarket:{user_id}".encode()).hexdigest(),
        "prompt": inputs[-1]["text"],
    }
    ref = inputs[0]
    if ref["type"] in {"image", "video"}:
        kind = ref["type"]
        data[f"reference_{kind}s"] = [{kind + "_url": f"data:{ref['mime_type']};base64,{ref['data']}"}]
        tag = "Edit @Video1. " if kind == "video" else "Use @Image1 as the visual reference. "
        data["prompt"] = tag + data["prompt"]
    with httpx.Client(headers={"Authorization": "Bearer " + settings.meta_model_api_key},
                      timeout=60, follow_redirects=False, transport=httpx.HTTPTransport(retries=0)) as client:
        response = client.post(url, json=data)
        if response.status_code in {400, 401, 402, 403, 404, 422, 429}:
            if any(term in response.text.lower() for term in ("moderation", "safety", "policy", "content_filter")):
                raise Rejected(False)
            raise Rejected(True)
        response.raise_for_status()
        job = response.json()
        ident = job["id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", ident):
            raise ValueError("Invalid video identifier")
        url += "/" + ident
        deadline = time.monotonic() + 420
        while job.get("status") != "completed":
            if job.get("status") in {"failed", "cancelled", "canceled", "expired"} or time.monotonic() >= deadline:
                raise ValueError("Unconfirmed video job")
            time.sleep(10)
            try:
                response = client.get(url)
            except httpx.TransportError:
                continue
            if response.status_code >= 500 or response.status_code == 429:
                continue
            job = response.raise_for_status().json()
        if int(job["seconds"]) != seconds or job.get("id", ident) != ident:
            raise ValueError("Unexpected video result")
        result = bytearray()
        with client.stream("GET", url + "/content") as download:
            download.raise_for_status()
            for chunk in download.iter_bytes(65536):
                if len(result) + len(chunk) > DOWNLOAD_LIMIT:
                    raise ValueError("Video exceeds download limit")
                result.extend(chunk)
        return bytes(result), ident
