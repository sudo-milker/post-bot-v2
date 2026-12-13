# Local review on Windows

No Docker daemon or Facebook credential is needed. Use Python 3.13 and an empty local store.

```powershell
py -3.13 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock
.venv/Scripts/python.exe -m pip install --no-deps -e .
.venv/Scripts/python.exe -m pip install '.[dev]'
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check src tests
.venv/Scripts/python.exe -m post_bot_v2.cli create-api-key --output secrets/review-api-key
$env:POST_BOT_V2_API_KEY_FILE = (Resolve-Path secrets/review-api-key).Path
$env:POST_BOT_V2_DATA_ROOT = 'data/local-review'
.venv/Scripts/python.exe -m uvicorn post_bot_v2.api:create_app --factory --host 127.0.0.1 --port 8124 --no-access-log --log-level warning
```

In a second PowerShell:

```powershell
$reviewKey = (Get-Content -Raw secrets/review-api-key).Trim()
$headers = @{Authorization = "Bearer $reviewKey"}
Invoke-RestMethod http://127.0.0.1:8124/healthz
Invoke-RestMethod http://127.0.0.1:8124/readyz -Headers $headers
Invoke-RestMethod http://127.0.0.1:8124/v1/posts -Headers $headers
```

Expected: healthy, ready, zero posts. Never print/paste the key into chat, shell command
text, logs, or a browser. Close the server with Ctrl+C. Keys/data are Git-ignored. On
Windows apply a private directory ACL to `secrets`; POSIX permission checks apply on Linux.

Use authenticated `/v1/openapi.json` or the [API contract](API.md) for exploration.
Swagger pages are absent. Use only synthetic content and discard its isolated store later.
Native Python stays bound to loopback; no public or LAN listener is needed.

Docker review is optional. Provide existing isolated storage owned by UID 10001, a key
readable by that UID, and required Compose variables. Validate with `docker compose config
--quiet`. The ARM64 test image uses `Dockerfile.test` after the runtime image is tagged
`post-bot-v2:phase2-review`; all fixtures run under temporary storage.
