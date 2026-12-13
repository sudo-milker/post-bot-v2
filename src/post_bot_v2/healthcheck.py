"""Authenticated readiness probe; credentials and errors are never printed."""
import sys
import urllib.request

from post_bot_v2.config import Config


def main():
    try:
        config = Config.from_env()
        request = urllib.request.Request('http://127.0.0.1:8080/readyz',
            headers={'Authorization': 'Bearer ' + config.api_key()})
        with urllib.request.urlopen(request, timeout=5) as response:
            return 0 if response.status == 200 else 1
    except Exception:
        return 1


if __name__ == '__main__':
    sys.exit(main())
