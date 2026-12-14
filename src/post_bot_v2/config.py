import ipaddress
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

EXPECTED_PAGE_ID = "1356314250905636"


def private_file(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("protected_file_unavailable")
    mode = path.stat().st_mode
    if os.name != "nt" and (not stat.S_ISREG(mode) or mode & 0o007 or mode & 0o020):
        raise ValueError("protected_file_permissions")
    if path.stat().st_size > 32768:
        raise ValueError("protected_file_too_large")
    return path.read_bytes()


@dataclass(frozen=True)
class Config:
    data_root: Path
    api_key_file: Path = field(repr=False)
    facebook_file: Path | None = field(default=None, repr=False)
    environment: str = "development"
    bind_ip: str = "127.0.0.1"
    graph_version: str = "v26.0"
    max_body_bytes: int = 32 * 1024 * 1024
    live_enabled: bool = False

    @property
    def database(self):
        return self.data_root / "content.sqlite3"

    @property
    def media_root(self):
        return self.data_root / "media"

    def api_key(self):
        value = private_file(self.api_key_file).decode("ascii").strip()
        if len(value) < 48 or len(value) > 256 or any(c.isspace() for c in value):
            raise ValueError("invalid_api_key")
        return value

    def validate(self):
        if self.environment not in {"development", "test", "production"}:
            raise ValueError("invalid_environment")
        ip = ipaddress.ip_address(self.bind_ip)
        if not (ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")):
            raise ValueError("bind_must_be_loopback_or_tailnet_ipv4")
        import re
        if not re.fullmatch(r"v\d{2}\.0", self.graph_version):
            raise ValueError("invalid_graph_version")
        self.api_key()
        for key in [self.api_key_file, self.facebook_file]:
            if key and key.resolve().is_relative_to(self.data_root.resolve()):
                raise ValueError("credentials_must_be_outside_data")
        if os.getenv('POST_BOT_V2_AUTOMATION_ENABLED', 'false').lower() != 'false':
            raise ValueError('automation_is_controlled_by_persistent_settings')
        if not isinstance(self.live_enabled, bool):
            raise ValueError('invalid_live_gate')

    @classmethod
    def from_env(cls):
        key = os.getenv("POST_BOT_V2_API_KEY_FILE")
        if not key:
            raise ValueError("api_key_file_required")
        facebook = os.getenv("POST_BOT_V2_FACEBOOK_CREDENTIAL_FILE")
        live = os.getenv('POST_BOT_V2_ENABLE_LIVE', 'false').lower()
        if live not in {'true', 'false'}:
            raise ValueError('invalid_live_gate')
        return cls(Path(os.getenv("POST_BOT_V2_DATA_ROOT", "data")), Path(key),
                   Path(facebook) if facebook else None,
                   os.getenv("POST_BOT_V2_ENVIRONMENT", "development"),
                   os.getenv("POST_BOT_V2_BIND_IP", "127.0.0.1"),
                   os.getenv("POST_BOT_V2_GRAPH_VERSION", "v26.0"), live_enabled=live == 'true')
