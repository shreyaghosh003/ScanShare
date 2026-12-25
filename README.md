# ScanShare — Scan. Connect. Share.

ScanShare is the general-purpose successor to PrintFlow. It preserves the original project's FastAPI backend, SQLite storage/queue, QR generation, real-time WebSockets and approval workflow, but **removes all printing, PDF conversion, printer drivers and Windows-only components**. Every device can act as a sender or receiver. The app ends at file delivery; printing, opening or processing a file is up to its recipient.

## What is included

- Mobile-responsive browser interface; no user account or mandatory phone app.
- Phone-to-phone, phone-to-laptop, laptop-to-phone and laptop-to-laptop workflows.
- Permanent QR links, temporary QR links (15 min, 60 min, 24h in UI), pause/resume, rotation and download of the QR image.
- Private, randomly generated receiver recovery key saved on the receiver browser; optional recovery on another browser.
- Sender submits name and file metadata; **actual file bytes are sent only after receiver approval**.
- Multiple simultaneous transfers, independent accept/decline/cancel controls, real-time queue notifications, per-file and aggregate transfer progress; polling fallback when WebSocket is unavailable.
- All original file types supported, without conversion. Preview common raster images and text; download other formats (including PDF and Office files) to open in suitable applications.
- Received and local sent-request history, byte-preserving downloads, retention cleanup.
- Self-hosted HTTP/HTTPS relay, optional WebRTC direct mode with SHA-256 verification and fallback to relay.
- Browser install/PWA manifest and service worker on HTTPS or localhost; no offline file transfers.
- Windows launcher, public HTTPS reverse proxy example, tests and setup guide.

## 1. Run on Windows (recommended first test)

1. Extract the ZIP. In VS Code open the **ScanShare** folder (the one containing app.py and start.ps1).
2. Install Python 3.12 or 3.13 from https://www.python.org/downloads/windows/ with the Python launcher. Confirm `py -3 --version` in PowerShell.
3. Connect both laptop and phone to the same trusted Wi-Fi network. Open the VS Code terminal (PowerShell), then execute:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

   This installs dependencies in a private virtual environment (first installation requires Internet), detects an IPv4 address, and starts FastAPI. No Node.js, printer or printer driver is needed. Keep the terminal running. The QR base URL is shown in the terminal.

4. On laptop open **http://localhost:8000**.
5. On the phone navigate to the displayed LAN address, e.g. **http://192.168.1.50:8000**. If auto detection chose a VPN/virtual adapter or localhost, run `ipconfig`, look for the Wi-Fi IPv4 Address, stop the server with Ctrl+C, and use the correct address explicitly:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1 -PublicUrl "http://192.168.1.50:8000"
   ```

   Replace the example IP with your actual laptop address. If Windows Firewall prompts, permit Python on **Private networks only**. If necessary create a private-profile inbound TCP 8000 rule limited to the local subnet. Disable guest AP isolation or use a trusted network that permits clients to reach the laptop. Do not open port 8000 to the public Internet.

6. If port 8000 is already used by PrintFlow, stop PrintFlow first, or use `-Port 8001` and set the corresponding URL/port.
7. To use a permanent displayed QR, reserve the laptop's LAN IP on your router or use a stable resolvable hostname. A permanent receiver keeps its QR path across server restarts; if the base host changes, old QR codes must be reprinted. Do not remove the `data` directory.

### Manual installation (Windows)
```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:SCANSHARE_PUBLIC_URL = "http://192.168.1.50:8000"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log
```

Linux/macOS can use `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements.txt` and the equivalent `SCANSHARE_PUBLIC_URL=http://your-lan-ip:8000 python -m uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log`.

**Use a single Uvicorn worker/process and one data directory.** Do not run multiple backends against the same database. If restarting, in-progress transfers return to approved status; if sender still has the page/files, use Retry transfer to resume uncompleted relay files. Otherwise cancel and submit a new request.

## 2. Send and receive on any combination of devices

**Laptop as receiver, phone as sender**
1. On laptop home page, click **Receive files**, enter a receiver name and select Permanent or Temporary QR.
2. Create the QR. The private receiver access credential is stored in the receiver's browser. In Settings, copy the recovery key and save it privately (e.g., password manager).
3. On phone, scan the QR using the normal phone Camera app/QR scanner. Tap the resulting link. Alternatively paste the shared QR link into the browser or ScanShare's Send Files panel.
4. Enter sender name, choose one or multiple files, and click **Request transfer**.
5. Laptop inbox shows the sender and file names/sizes. Click **Accept** or **Decline**.
6. The sender's upload begins only after approval. Leave both pages open until completion.
7. On laptop, open **Transfer history**, click **Save** beside each received file. Use Preview for common image/text formats. No automatic printing or file execution occurs.

**Phone as receiver, laptop as sender:** open the LAN URL on the phone, create receiver QR, copy/send its link to the laptop (or use laptop camera if available). Laptop opens the link and submits files. Phone approves and saves the files.

**Phone-to-phone:** both phones open the self-hosted ScanShare website. Phone A creates a receiver QR, Phone B scans, submits files, A approves and saves. The laptop only hosts the service; it does not need to participate as the sender or receiver. **The host must stay online**, unless you run ScanShare on a reachable always-on server. No Bluetooth or third-party messaging account is required.

**Laptop-to-laptop:** same flow; use QR scanning or paste the link.

On iOS/Android the browser may open a download sheet rather than saving directly into a chosen directory. Choose Save/Files/Downloads as offered by your OS. Browser permissions and supported file types vary. For a QR printed in a shop, choose permanent, keep the server address stable, and do not rotate the link. Pausing blocks new offers; existing accepted requests can finish. Temporary expiration blocks new offers, not already-submitted ones.

## 3. Direct WebRTC versus self-hosted relay

Default: **relay**. Bytes travel sender → your ScanShare host → receiver, stored unchanged for the retention period. Works on ordinary local HTTP and avoids third-party file services. HTTP does NOT encrypt traffic; use trusted Wi-Fi only, or HTTPS for sensitive material.

Optional: **direct WebRTC**. On a secure origin (HTTPS or localhost), enable **Try direct WebRTC** in receiver Settings before accepting. The direct path:
- Uses authenticated WebSocket messages to exchange WebRTC offer/answer through the ScanShare server.
- Uses ordered data-channel chunks, SHA-256 per file, receiver IndexedDB storage and acknowledgement before completion.
- Maximum direct request size 64 MiB; browsers must support WebRTC, WebCrypto and IndexedDB.
- Uses host ICE candidates by default, not a third-party STUN/TURN service. Some networks, NATs, browsers or restrictive firewalls will not permit a direct connection.
- If direct negotiation/save/verification fails, the sender automatically tries the self-hosted HTTP(S) relay. Receiver may inspect the transfer method in history.
- Direct files are stored on the **receiving browser**, not the host. The same receiver QR recovery key on another device does not recover those bytes. Download important files promptly; browsers can evict storage. Browser-local files are pruned on startup (or deleting the receiver), not in the background while closed.
- Direct WebRTC transports data via encrypted data channels; signalling requires trusted HTTPS. Relay HTTPS encrypts in transit but the host sees the file bytes; relay is not E2E encryption.

To optionally use a **self-operated** STUN/TURN server, set `SCANSHARE_ICE_SERVERS` to a JSON ICE server array before starting; e.g. your own STUN endpoint. This config is delivered to clients, so do not put long-lived private TURN credentials there; provision appropriate ephemeral credentials separately for production. No third-party file-sharing platform is invoked by default.

## 4. Internet mode (different Wi-Fi networks / mobile data)

You need one public HTTPS address for the ScanShare host, a stable DNS name, a reachable public IP and control of the router/firewall. If carrier-grade NAT prevents inbound traffic, ask your ISP about a public IP or deploy on your own reachable server. The app is not automatically hosted by publishing code to GitHub.

**Example with Caddy:**
1. Set your real DNS hostname, e.g. share.yourdomain.com, to the host's public IP.
2. Start ScanShare bound to loopback only:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1 -Network internet -PublicUrl "https://share.yourdomain.com"
   ```

3. Install Caddy locally from https://caddyserver.com/download, copy Caddyfile.example to Caddyfile, replace the example domain, and run `caddy run --config Caddyfile` in that folder.
4. Configure router/firewall port forwarding for TCP 80/443 to the host and allow only necessary traffic. Never forward port 8000. Caddy terminates HTTPS, forwards WebSocket and uploads, and uses your DNS/TLS infrastructure.
5. Test the public HTTPS address from a phone using mobile data (Wi-Fi off), and generate the QR code using the public address. Test file send, approval, download, and HTTPS before sharing.
6. On supported secure browsers, the webpage can be installed via browser menu **Install app / Add to Home Screen**. Installation behavior varies; normal browser use is always supported when reachable.

This is deployment guidance, not a deployed or independently security-audited public service. Use a dedicated host/account and proxy-layer abuse controls, quotas, monitoring and rate limits before exposure. Public uploads are untrusted: never execute received files. Review deployment policy and local privacy requirements. Keep the app and dependencies updated.

## 5. Settings and limits

| Environment variable | Default | Meaning |
|---|---|---|
| SCANSHARE_PUBLIC_URL | http://localhost:8000 | Stable public QR origin |
| SCANSHARE_DATA | ./data | Private storage and SQLite database |
| SCANSHARE_RETENTION_HOURS | 24 | Server terminal history and files retained for this many hours, minimum 1 |
| SCANSHARE_ICE_SERVERS | [] | Optional self-managed ICE configuration |

Limits: 20 files per offer, 100 MiB per file, 250 MiB per transfer, 64 MiB for direct mode, 30 active jobs per receiver, 200 rooms and 5 GiB reserved relay storage across the server (offer sizes reserve quota), 5,000 history entries. Four concurrent relay uploads, basic per-IP room/offer rate limits. Idle unresolved transfers expire after one hour; non-completed file bytes are removed at cleanup; terminal history and completed files expire after configured retention. Server cleanup runs every 30 seconds. Disk use outside these managed files, download/spool/browser copies and backups is not covered. Retention deletion is not forensic erasure.

## 6. Security design and boundaries

- Public QR contains invite slug only. Receiver and sender private keys are random 256-bit capabilities, stored as hashes on server. Client recovery key grants full receiver access; keep it secret. Browser local storage is not safe against local account compromise.
- Different receiver rooms are isolated, all private endpoints require bearer authentication, and only approved jobs may transfer file bytes. Download tickets expire after 90 seconds and provide only one file (bearer link; don't share). Access logs disabled by supplied launcher, avoid logging private download links in reverse proxy.
- Filenames are normalized and never used as storage paths. Binary uploads use exact length/size restrictions and SHA-256. Download is attachment/octet-stream. Preview supports common image and text types; no server-side untrusted document parsing, auto-opening or executing.
- Sender and receiver do not require sign-up. However, anyone with a valid public QR can request a job, and anyone with the site address can create a receiver. This is intentional for local use but means public deployment needs abuse controls and monitoring. There is no malware scan, business account system, multi-worker clustering or guaranteed persistent peer connection. Limit use to trusted recipients and trusted file types. Never run as administrator.

## 7. Test instructions

Run automated backend tests:
```powershell
.\.venv\Scripts\python.exe -m pip install httpx
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Optional browser smoke test: install Playwright, then its Chromium browser:
```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
```
Start a fresh **test** server in a separate terminal with:
```powershell
$env:SCANSHARE_DATA = "$PWD\data-browser-test"
$env:SCANSHARE_PUBLIC_URL = "http://127.0.0.1:8765"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8765
```
Then run:
```powershell
.\.venv\Scripts\python.exe tests\browser_smoke.py
$env:TEST_MODE = "direct"
.\.venv\Scripts\python.exe tests\browser_smoke.py
```
The relay test requires two browser pages; direct test requires actual browser WebRTC capabilities and may fail if peer connections are blocked. It explicitly checks that the direct path did not fall back. See TEST_RESULTS.md.

## 8. Add to GitHub (optional)
Create a new repository named ScanShare (do not initialize README on GitHub). Open the project folder:
```bash
git init
git add .
git commit -m "Initial release of ScanShare"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/ScanShare.git
git push -u origin main
```
The .gitignore excludes local data, generated private keys in storage, virtual environments, and Caddyfile. Do not add private files or credentials yourself. ScanShare is intentionally delivered separately so your original PrintFlow remains intact.

## Source tree
- app.py — FastAPI API, SQLite room/transfer queues, upload, download, QR, WebSocket signalling.
- static/index.html, styles.css, app.js — responsive sender/receiver interfaces and relay client.
- static/rtc.js — peer data-channel transport, local blob store, hash verification.
- static/manifest.webmanifest, sw.js, icons — PWA metadata.
- start.ps1 — Windows launcher; Caddyfile.example — HTTPS example.
- tests/test_app.py, tests/browser_smoke.py — API and optional browser checks.
- TEST_RESULTS.md — tested vs untested results.
