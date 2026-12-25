# ScanShare verification report

Development environment: Linux, Python 3.12. Windows and physical phone hardware not available.

| Check | Status |
|---|---|
| Python compile / imports | PASS |
| JavaScript syntax (Node check, app.js, rtc.js, sw.js) | PASS |
| Automated API unittest (workflow, multiple assertions) | PASS |
| Create permanent and temporary receivers | PASS |
| Serve QR SVG and invite page | PASS — SVG evaluated, physical scanning not tested |
| Receiver private access isolation and sender access checks | PASS |
| Multiple arbitrary binary, text and zero-byte files | PASS |
| No upload before approval | PASS |
| Decline/cancel, pause/resume, rotation, expired temporary links | PASS |
| Real byte-for-byte relay upload and download + SHA-256 | PASS |
| Preview supported text file | PASS |
| Live notifications from authenticated WebSocket | PASS |
| Direct offer/answer signalling and direct-completion API | PASS (simulated signalling messages; no data-channel hardware/browser test) |
| Direct-to-relay state fallback, prevents late direct completion | PASS |
| Persistent room and history after restart | PASS |
| Server retention cleanup | PASS |
| Live Uvicorn HTTP + WebSocket, 280,000-byte binary round trip | PASS |
| Browser end-to-end (mobile viewport + desktop) | BLOCKED — Chromium executable absent; Playwright failed at launch |
| WebRTC direct binary data channel and IndexedDB in real browsers | NOT VERIFIED — browser smoke test could not launch |
| Windows PowerShell launcher and mobile device QR scan | NOT VERIFIED — physical devices required |
| Physical phone-to-phone, laptop-to-phone and two laptop sessions | NOT VERIFIED — backend supports independent rooms/sender requests; test actual devices |
| PWA installation | NOT VERIFIED — browser/HTTPS required |
| Public HTTPS/Caddy and cross-network transfer | NOT DEPLOYED OR VERIFIED |

The self-hosted relay backend is verified using real files (arbitrary bytes, no PDF conversion). The full browser UI and optional direct path are implemented but require browser testing before relying on them. The supplied browser smoke script can test both relay and direct mode as described in README.md. No real deployment or public sharing was performed. This is a working backend MVP with an included frontend, not a production-security-certified service.
