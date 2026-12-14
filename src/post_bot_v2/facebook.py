import json
from contextlib import closing

import httpx

from post_bot_v2.config import EXPECTED_PAGE_ID, private_file
from post_bot_v2.db import connect, transaction
from post_bot_v2.store import now


class FacebookVerifier:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport

    def status(self):
        with closing(connect(self.config.database)) as db:
            last = db.execute("SELECT result_json FROM connection_checks ORDER BY id DESC LIMIT 1").fetchone()
            success = db.execute("SELECT checked_at FROM connection_checks WHERE connected=1 "
                                 "ORDER BY id DESC LIMIT 1").fetchone()
        result = json.loads(last[0]) if last else {"status": "not_checked", "checked_at": None}
        result["last_successful_check"] = success[0] if success else None
        result["credential_available"] = self._credential() is not None
        result['publishing_enabled'] = self.config.live_enabled
        if not result["credential_available"]:
            result.update(status="credential_unavailable", connected=False)
        return result

    def _credential(self):
        try:
            if not self.config.facebook_file:
                return None
            value = json.loads(private_file(self.config.facebook_file))
            if (not isinstance(value, dict) or value.get("page_id") != EXPECTED_PAGE_ID
                    or not isinstance(value.get("page_token"), str) or not value["page_token"]
                    or any(c.isspace() for c in value["page_token"])):
                return None
            return value
        except (OSError, ValueError, UnicodeError):
            return None

    def check(self):
        credential = self._credential()
        result = {"credential_available": bool(credential), "checked_at": now(),
                  "status": "credential_unavailable", "connected": False,
                  "page_id": None, "page_name": None, "permissions": None,
                  "permissions_status": "unavailable", "expires_at": None,
                  "data_access_expires_at": None, "error": None,
                  "rate_limited": False, "transient_failure": False,
                  "retry_after_seconds": None,
                  "metadata_limitations": ["token_expiry_requires_app_debug_authorization"],
                  "publishing_enabled": self.config.live_enabled}
        if credential:
            try:
                with httpx.Client(base_url="https://graph.facebook.com", transport=self.transport,
                                  timeout=httpx.Timeout(10, connect=4),
                                  follow_redirects=False, trust_env=False,
                                  headers={"Authorization": "Bearer " + credential["page_token"]}) as client:
                    response = client.get(f"/{self.config.graph_version}/me", params={"fields": "id,name"})
                    data = response.json()
                    error = data.get('error') if isinstance(data, dict) else None
                    code = error.get('code') if isinstance(error, dict) else None
                    rate = response.status_code == 429 or (
                        isinstance(code, int) and code in {4, 17, 32, 613, 80001})
                    if rate:
                        wait = response.headers.get('retry-after', '')
                        result.update(rate_limited=True, retry_after_seconds=(
                            min(86400, max(60, int(wait))) if wait.isdigit() and len(wait) < 8 else 3600))
                    result['transient_failure'] = response.status_code >= 500
                    if response.status_code != 200 or not isinstance(data, dict):
                        result.update(status="connection_failed", error="facebook_request_rejected")
                    elif data.get("id") != EXPECTED_PAGE_ID:
                        result.update(status="identity_mismatch", error="unexpected_facebook_page")
                    elif not isinstance(data.get("name"), str):
                        result.update(status="connection_failed", error="invalid_facebook_response")
                    else:
                        safe_name = data["name"].replace(credential["page_token"], "[redacted]")[:200]
                        result.update(status="connected", connected=True,
                                      page_id=EXPECTED_PAGE_ID,
                                      page_name=safe_name)
                        try:
                            permissions = client.get(f"/{self.config.graph_version}/me/permissions")
                            rows = permissions.json().get("data")
                            if permissions.status_code == 200 and isinstance(rows, list):
                                allowed = {"pages_manage_posts", "pages_read_engagement",
                                           "pages_show_list", "business_management"}
                                result["permissions"] = [
                                    {"permission": row["permission"], "status": row["status"]}
                                    for row in rows if isinstance(row, dict)
                                    and row.get("permission") in allowed
                                    and row.get("status") in {"granted", "declined", "expired"}]
                                result["permissions_status"] = "reported_by_graph"
                        except (httpx.HTTPError, ValueError, AttributeError):
                            pass
            except (httpx.HTTPError, ValueError, TypeError):
                result.update(status="connection_failed", error="facebook_connection_or_response_failed",
                              transient_failure=True)
        else:
            result["error"] = "facebook_credential_missing_invalid_or_unreadable"
        # Store only our allowlisted summary, never provider errors, headers, or credential data.
        with transaction(self.config.database) as db:
            db.execute("INSERT INTO connection_checks(checked_at,connected,result_json) VALUES(?,?,?)",
                       (result["checked_at"], int(result["connected"]), json.dumps(result)))
            db.execute("DELETE FROM connection_checks WHERE id NOT IN "
                       "(SELECT id FROM connection_checks ORDER BY id DESC LIMIT 100) "
                       "AND id != COALESCE((SELECT MAX(id) FROM connection_checks WHERE connected=1),-1)")
        return self.status()
