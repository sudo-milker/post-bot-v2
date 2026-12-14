"""One authenticated photo or explicitly image-free text publication; no retries."""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from post_bot_v2.config import EXPECTED_PAGE_ID
from post_bot_v2.facebook import FacebookVerifier
from post_bot_v2.media import sha


@dataclass(frozen=True)
class Result:
    status: str
    error: str | None = None
    facebook_id: str | None = None
    permalink: str | None = None
    cooldown: int = 0
    pause: bool = False
    published_at: str | None = None


class FacebookPublisher:
    def __init__(self, config, transport=None):
        self.config, self.transport = config, transport
        self.verifier = FacebookVerifier(config, transport)

    def preflight(self):
        if not self.config.live_enabled:
            return Result("failure", "live_publishing_disabled", pause=True)
        status = self.verifier.check()
        if status.get("rate_limited"):
            return Result("failure", "facebook_rate_limited", cooldown=status["retry_after_seconds"])
        if status.get("transient_failure"):
            return Result("failure", "facebook_preflight_unavailable", cooldown=60)
        if not status.get("connected") or status.get("page_id") != EXPECTED_PAGE_ID:
            return Result("failure", "facebook_identity_not_verified", pause=True)
        permissions = status.get("permissions")
        if permissions is not None:
            granted = {p["permission"] for p in permissions if p["status"] == "granted"}
            if not {"pages_manage_posts", "pages_read_engagement"} <= granted:
                return Result("failure", "facebook_publishing_permission_missing", pause=True)
        return None

    def publish(self, attempt, image):
        if not self.config.live_enabled:
            return Result("failure", "live_publishing_disabled", pause=True)
        text_only = attempt.get("image_sha256") is None
        if text_only:
            if (image is not None or attempt.get("image_id") is not None
                    or attempt.get("original_sha256") is not None):
                return Result("failure", "required_image_unavailable")
        elif not image or len(image) > 4 * 1024**2 or sha(image) != attempt["image_sha256"]:
            return Result("failure", "required_image_unavailable")
        if not attempt.get("caption", "").strip():
            return Result("failure", "caption_required")
        credential = self.verifier._credential()
        if not credential:
            return Result("failure", "facebook_credential_unavailable", pause=True)
        try:
            with httpx.Client(
                base_url="https://graph.facebook.com",
                transport=self.transport,
                headers={"Authorization": "Bearer " + credential["page_token"]},
                timeout=httpx.Timeout(20, connect=4, write=15, pool=3),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                if text_only:
                    response = client.post(
                        f"/{self.config.graph_version}/{EXPECTED_PAGE_ID}/feed",
                        data={"message": attempt["caption"], "published": "true"},
                    )
                else:
                    response = client.post(
                        f"/{self.config.graph_version}/{EXPECTED_PAGE_ID}/photos",
                        data={"caption": attempt["caption"], "published": "true"},
                        files={"source": ("post.jpg", image, "image/jpeg")},
                    )
                if len(response.content) > 65536:
                    return Result("uncertain", "facebook_response_unconfirmed", pause=True)
                try:
                    data = response.json()
                except ValueError:
                    data = {}
                if not isinstance(data, dict):
                    data = {}
                error = data.get("error") or {}
                code = error.get("code") if isinstance(error, dict) else None
                if response.status_code >= 500:
                    return Result("uncertain", "facebook_server_outcome_unconfirmed", pause=True)
                if response.status_code == 429 or code in {4, 17, 32, 613, 80001}:
                    wait = response.headers.get("retry-after", "")
                    seconds = min(86400, max(60, int(wait))) if wait.isdigit() else 3600
                    return Result("failure", "facebook_rate_limited", cooldown=seconds)
                if response.status_code >= 400 or error:
                    return Result("failure", "facebook_request_rejected", pause=code in {10, 190, 200})
                if text_only:
                    identifier = data.get("id")
                    if not isinstance(identifier, str) or not re.fullmatch(
                        EXPECTED_PAGE_ID + r"_[0-9]{1,40}", identifier
                    ):
                        return Result("uncertain", "facebook_response_unconfirmed", pause=True)
                else:
                    photo = data.get("id")
                    post = data.get("post_id")
                    if not isinstance(photo, str) or not re.fullmatch(r"[0-9]{1,40}", photo):
                        return Result("uncertain", "facebook_response_unconfirmed", pause=True)
                    if post is not None and (
                        not isinstance(post, str)
                        or not re.fullmatch(EXPECTED_PAGE_ID + r"_[0-9]{1,40}", post)
                    ):
                        return Result("uncertain", "facebook_response_unconfirmed", pause=True)
                    identifier = post or photo
                permalink = None
                published_at = None
                try:
                    lookup = client.get(
                        f"/{self.config.graph_version}/{identifier}",
                        params={"fields": "permalink_url,created_time"},
                    )
                    details = lookup.json() if lookup.status_code == 200 else {}
                    value = details.get("permalink_url")
                    created = details.get("created_time")
                    if isinstance(created, str) and len(created) <= 60:
                        parsed_time = datetime.fromisoformat(created)
                        if parsed_time.tzinfo and 2000 <= parsed_time.year <= 2100:
                            published_at = parsed_time.astimezone(timezone.utc).isoformat()
                    if (
                        isinstance(value, str)
                        and len(value) <= 1000
                        and credential["page_token"] not in value
                    ):
                        parsed = urlsplit(value)
                        if (
                            parsed.scheme == "https"
                            and parsed.hostname in {"www.facebook.com", "facebook.com"}
                            and not parsed.username
                            and not parsed.password
                            and not parsed.query
                        ):
                            permalink = value
                except (httpx.HTTPError, ValueError, AttributeError):
                    pass
                return Result(
                    "success", facebook_id=identifier, permalink=permalink, published_at=published_at
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return Result("failure", "facebook_connection_failed", cooldown=60)
        except (httpx.HTTPError, ValueError):
            return Result("uncertain", "facebook_transport_outcome_unconfirmed", pause=True)
