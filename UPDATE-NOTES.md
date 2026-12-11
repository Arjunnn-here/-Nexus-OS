# NEXUS OS — preview and reliability update

## Changes
- Same-HTTPS capability gateway for Docker preview; no additional public port.
- Random 256-bit session token, opaque-origin sandbox, scoped CSP, limited request size, no credential forwarding, token expiry tied to runtime.
- Root-relative HTML assets and common fetch calls rewritten into preview scope. External requests, WebSockets, redirects, complex SPA routing and arbitrary absolute URLs are not supported by this gateway.
- Live preview external link now targets running preview rather than raw HTML.
- Cross-site workspace API and WebSocket origin checks; generation prompt improved for safe DOM rendering, Pydantic type names, error handling, analytics refresh and accessibility.
- Existing design, database and project features retained. Existing generated projects are not rewritten.

## Verification
Nine targeted tests passed in the review environment. Existing end-to-end generated-project execution test timed out in the guarded runtime; Docker is unavailable here. Full regression run did not complete. Frontend dependency cache was incomplete; source updated and existing compiled bundle patched directly, not rebuilt. Browser/Azure end-to-end verification remains required. This is not a multi-user security certification. Keep Nginx Basic Auth and Docker-only execution for the workspace.

## Azure update
Extract this archive into a separate directory on the VM, then run `bash deploy/update-azure.sh` from that directory. The script backs up code and data, preserves the existing .env and virtual environment, updates the existing Nginx HTTPS site and restarts the service. It attempts rollback on update errors. Keep the backup. Verify `systemctl status nexus-os`, then sign in and restart StudyFlow live preview. Capability links are temporary bearer secrets; do not share them. The gateway location intentionally bypasses Basic Auth only for token-protected preview requests. Keep the main workspace protected.

For a clean frontend build when npm registry is available: `cd frontend && npm ci && npm run build`. For backend tests: `cd backend && .venv/bin/python -m pytest -q` on the existing VM. The Azure update script uses the supplied patched build to avoid requiring npm during deployment.
