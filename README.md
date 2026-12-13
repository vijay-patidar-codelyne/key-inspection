# KeyInspect AI — runnable visual inspection POC
Version 1.0.0 | Local-first | Python / FastAPI / OpenCV / Tesseract / SQLite

## 1. Quick start (macOS)
Install Python 3.10–3.13 and Tesseract OCR (Homebrew example):

```sh
brew install python@3.12 tesseract
cd keyinspect_ai
bash run_mac_linux.sh
```
Open `http://localhost:8000` in your browser. The script creates a virtual environment and installs Python dependencies. The first startup generates random passwords for `admin`, `operator1`, `operator2`, `operator3` in `data/initial_credentials.txt`. Read them locally, sign in, change passwords and remove that file when no longer needed. Do not share it. No external AI API key or paid AI service is required.

## 2. Windows / Linux
Windows: install Python (with `py` launcher), install Tesseract OCR and add its installation directory to PATH. Double-click `run_windows.bat` or run it in Command Prompt. Linux: `sudo apt install python3 python3-venv tesseract-ocr tesseract-ocr-eng`, then `bash run_mac_linux.sh`.

Manual startup in an activated virtual environment: `pip install -r requirements.txt` and `python -m uvicorn app:app --host 0.0.0.0 --port 8000`.

## 3. Phone and server deployment
- On a trusted local Wi-Fi network, find the computer's LAN IP (e.g. `ipconfig getifaddr en0` on many Macs; `ipconfig` on Windows; `hostname -I` on Linux). Open `http://<LAN-IP>:8000` on the phone, allow port 8000 through the local firewall if needed. This is a private test only. The photo upload/native capture fallback is device/browser dependent; live in-page camera requires a secure context. Do not send real credentials over untrusted HTTP.
- For reliable mobile live camera, use an HTTPS hostname with a valid/trusted TLS certificate. Point a reverse proxy (Caddy/Nginx) at the application. Preserve the original Host header, forward the original HTTPS scheme and set a body limit consistent with the app (48 MB). Use `KEYINSPECT_SECURE_COOKIE=1` when served via HTTPS. Never expose the bare development HTTP port to the public internet. For a self-hosted LAN TLS deployment the phone must trust the certificate.
- Docker (server): `docker compose up -d --build`; view credentials with `docker compose exec keyinspect cat /app/data/initial_credentials.txt`. Compose binds to `127.0.0.1:8000`; place a TLS reverse proxy in front. Example Caddyfile (replace hostname, ensure DNS/ports/certificate prerequisites):

```caddyfile
inspection.example.com {
    reverse_proxy 127.0.0.1:8000
}
```
Start compose with `KEYINSPECT_SECURE_COOKIE=1 docker compose up -d --build` for HTTPS. Keep the named Docker volume. Use a private network/VPN or access gateway and backups. Docker packaging is supplied but was not built in the authoring environment.

## 4. Operator workflow
1. Sign in as an operator. From Overview, select **New inspection**.
2. Enter batch/lot ID and optionally production line. Capture the lock body and each of three keys **separately**. A physically missing object can be explicitly marked missing. Four guided positions are used instead of automatic multi-object detection.
3. Place a single key horizontally, head to the left, on a matte dark tray. Fixed camera position, even lighting, no overlap, no fingers and no glare. Keep entire key in frame and large enough (minimum detected width 220 px). Avoid tilted images. Use number close-ups if markings are small. Insecure browser contexts use the native capture/file picker where supported. JPEG/PNG supported; HEIC depends on the browser's image decoding.
4. Leave the marked number field blank for OCR; optional manual entry is preserved as manual. If OCR does not corroborate the manual number or is uncertain, QA review is required. A low-confidence mismatch is not treated as a confirmed number failure. Physically test the keys independently and enter the result if performed.
5. Select **Run image inspection & save**. The backend reads image pixels, compares the three key silhouettes and, if available, the administrator's approved reference. Results and evidence are stored with authenticated operator name, timestamp (UTC in database; local time in UI), batch, line and decision.
6. Check **History**, select a record to see the OCR candidates, similarity scores, evidence and decision reasons. Use **Reports** for operator summary, CSV (Excel compatible), and browser Print / Save as PDF. POC reports and dashboard are limited to the latest 1,000 rows per live/demo category; operator sees only their own rows; admin sees all.

## 5. Admin workflow
Sign in as admin, open **Admin**. Add operator accounts, rename operator display names, reset passwords and enable/disable operator access. Old inspections retain historical operator name. Under **Approved master reference**, enter the marked lock number and capture a quality-approved sample in the same orientation. Physically verify independently and check the approval box. A master is required for an automatic visual PASS. Admin approval is a human assertion, not AI verification. Replacing the master affects future scans only; existing decisions retain reference approval metadata. Current references are indexed by number; use unique numbers in the POC.

## 6. Try four built-in synthetic cases
From Inspect, choose Matching set, Profile mismatch, Number mismatch, or Missing key. Then run inspection. The software processes generated images with the same algorithms, not prewritten results. The synthetic cases use a demo-only master. Switch Overview/History/Reports from Live records to Synthetic demo records to see those results. Real photos and demo records must remain separate. Synthetic cases do not validate real production accuracy. 

## 7. Decision logic and limitations
- `PASS` means configured visual checks passed, not that the lock functions or meets dimensional tolerance. A physically reported failure always produces FAIL.
- `FAIL`: confirmed OCR-number conflict, marked missing object, visible profile score below reject threshold, or reported failed physical test.
- `REVIEW`: missing capture, low-quality segmentation, unclear OCR, manual number not corroborated, near-threshold overlap, duplicate capture, missing approved master, or other unresolved checks.
- Profile comparison: isolated bright silhouette on dark background, scale-normalized whole-object and right-hand visible region overlap. Score is the lower of two IoU values, not an accuracy probability. This is not a trained key recognition model, not a calibrated dimensional measurement, and cannot certify cut depth, internal grooves, hidden faces, material, or functioning. Normalization can conceal absolute size errors; fixed orientation and setup are essential. Marked number OCR is not guaranteed to read engraved/reflective markings and can confidently misread. No automatic object counting or lock classification in this guided POC; operator confirms quantity and object identity. One visible face is assessed per key; other sides require an independent inspection. The app stores sensitive inspection photos locally; restrict access and establish a retention policy. It does not generate or export key geometry/cutting instructions.
- Provisional defaults (change environment variables before server startup): `KEYINSPECT_PASS_SCORE=98.5`, `KEYINSPECT_FAIL_SCORE=95.0`, `KEYINSPECT_OCR_MIN=75`. These are engineering starting points, **not validated acceptance limits**. A confidence number is a Tesseract engine score, not probability of correctness. Before production: validate on representative lock families, known-good and deliberately wrong sets, small defects, multiple operators, light variation and different devices. Measure false acceptance/rejection, repeatability, throughput, and tune thresholds. Establish a fixed fixture and calibrated imaging if dimensions matter. Keep functional test and manual QA until validated.

## 8. Storage, security, maintenance
SQLite DB and private JPEG evidence under `data/`; `KEYINSPECT_DATA` overrides location. Back up the entire folder with the app stopped (or use a consistent SQLite backup procedure). Password hashes use PBKDF2; sessions use random tokens in HttpOnly same-site cookies, role checks, same-origin mutation header, basic login rate limit and private evidence endpoints. This is a single-instance POC, not a security-audited production application. Use HTTPS, private network, firewall, secrets handling, dependency patching, logging/monitoring, storage limits/retention, anti-replay capture controls, audited reference versioning, and a security review before wider rollout. The POC does not enforce secure hardware capture or prevent users from photographing the same physical object repeatedly. Do not use for autonomous release of security-critical products.

## 9. Developer files
- `app.py`: API, authentication, SQLite, operator administration, reference approval, reports
- `vision.py`: actual OpenCV and Tesseract processing
- `demo.py`: synthetic example images only
- `static/`: responsive UI (no external CDN)
- `tests/test_poc.py`: automated synthetic vision and API integration tests
- `Dockerfile`, `compose.yaml`, `run_mac_linux.sh`, `run_windows.bat`: deployment

Run tests in your environment with `pip install pytest httpx` then `PYTHONPATH=. pytest -q -s tests/test_poc.py` (Tesseract required). No production data is included in the distribution. API tests generate a temporary isolated database.

Reference docs: https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia ; https://tesseract-ocr.github.io/tessdoc/Installation.html
