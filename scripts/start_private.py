"""Host entrypoint from an immutable source release; no host pip installation required."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from post_bot_v2.host_startup import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
