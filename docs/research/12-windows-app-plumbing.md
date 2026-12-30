# 12 — Windows app plumbing: install, start, update, background, audio, secrets, localhost security, diagnostics, testing, LLM cost

Scope: making a local Python + Node app dependable for a non-programmer on Windows 11 with Smart App Control (SAC) on.

How to read the verification labels:
- **verified** = I opened the repo/doc page in this session and read the stated fact there.
- GitHub pages fetched here did not render release dates or language bars, so "last activity" is **not shown** unless stated. Star counts are as shown on the day (2026-12-30).
- **unverified** = from a search snippet or my background knowledge, not read on the primary page.
- "Inference" marks my own reasoning.

## 0. What I found in Producer's own code (read first)

These come from reading `start.bat`, `producer/updater.py`, `producer/costs.py`, `producer/server.py`, `producer/__main__.py`, `producer/vision.py`, `producer/brain.py`, `producer/obs.py`, `requirements*.txt`.

1. **`server.py` accepts state-changing requests that carry no `Origin` header.** `is_local()` returns True when `Host` is allowed and `Origin` is missing. Host check (blocks DNS rebinding) and exact-match Origin set (correctly rejects `Origin: null`, the bug behind ComfyUI CVE-2026-6589) are both right. The gap is only the "no Origin" branch on POST routes, and that `request.json()` parses any content type. Fix is small (section D4).
2. **Dependencies are unpinned** (`fastapi>=0.115`, `numpy>=1.26`, `faster-whisper>=1.1`, …). Every fresh install or changed requirements file pulls whatever is newest that day. Under SAC this matters more than usual: unsigned native files (`.pyd`, `.dll`, Node `.node`) run only if Microsoft's cloud already knows that exact file. A wheel released yesterday may not be known yet.
3. **The updater installs the tip of a branch with no signature or hash check** beyond "it is a ZIP from GitHub over HTTPS and every `.py` compiles". The swap is file-by-file, so a crash or a locked file midway leaves a mixed version. A copy of replaced files is kept, but nothing restores it automatically, and `data/` is not backed up or versioned.
4. **Nothing is logged to a file.** uvicorn runs at `log_level="warning"` to the console only. A "copy diagnostics" button has only the Activity list to draw on.
5. **No single-instance guard.** A second `start.bat` fails at port bind and shows "Producer has stopped".
6. **`costs.py` matches Anthropic's current price page** (Haiku 5.5 $0.10/$0.50, Sonnet 5.6 $2/$10, Opus 5.6 $4/$20; cache read 0.1x Haiku, 0.05x Sonnet/Opus; writes 1.25x/2x). Two things it does not model: Haiku 5.5's higher price above 100,000 prompt tokens, and the 50% batch discount.
7. **The watcher's cached prefix may be under the minimum.** `WATCH_SYSTEM` is about 1,400 characters plus one tool. Haiku 5.5's minimum cacheable prefix is 512 tokens; below it the API silently does not cache. Check `usage.cache_read_input_tokens` on the second look. Inference: it is borderline.
8. **The watcher skips a look only when the new JPEG is byte-identical to the last one** (`image == self._last_image`). Live video is never byte-identical, so in practice it never skips.

## A. Top picks

### A1. uv — https://github.com/astral-sh/uv — 94.1k stars / Apache-2.0 or MIT / Rust / last release not shown (verified)
- **What it is:** one executable that installs Python itself, creates the environment, and installs locked dependencies.
- **How it works:** `pyproject.toml` + `uv.lock` + `.python-version`. `uv run` checks lock and environment before every start and syncs if needed. `--locked` errors if the lockfile is stale instead of changing it; `--frozen` uses the lockfile without checking. Managed CPython comes from Astral's `python-build-standalone`; it downloads automatically when no suitable Python exists (`python-downloads`, `python-preference=only-managed`, `UV_PYTHON_INSTALL_DIR`). Installer: `UV_INSTALL_DIR` chooses the folder, `UV_UNMANAGED_INSTALL` installs without touching PATH or profiles. All of that is read from uv's docs. That `uv.lock` records per-file hashes and uv checks them is my background knowledge (unverified here).
- **Lesson for Producer:** replace "install Python 3.12, tick Add to PATH, venv, pip" with: `start.bat` → bundled `uv.exe` → `uv run --locked -m producer`. Fixes: no manual Python install, exact reproducible versions, first-run speed, and an update that changes dependencies cannot half-apply.
- **Use as:** (a) dependency (a single exe kept in the Producer folder).
- **Caveats (important):** I could not confirm that python-build-standalone's `python.exe`/`.pyd` are Authenticode-signed; its repo page does not mention signing. python.org's installer is signed by the PSF (background knowledge). An open issue on another project (https://github.com/fathah/hermes-desktop/issues/536, verified) shows a bootstrap-created venv `python.exe` blocked by SAC with "An Application Control policy has blocked this file (os error 4551)", five users affected, one after an auto-update. So **keep python.org Python as the interpreter unless a test on the owner's PC shows uv-managed Python runs under SAC**; uv works equally well with an existing system Python.

### A2. Anki's uv-based launcher — https://github.com/ankitects/anki — 33.8k stars / license not named on page (AGPL per background knowledge) / Rust+Python (verified repo; mechanism from forum logs, partly unverified)
- **What it is:** the closest large precedent: a mainstream Python desktop app that replaced its frozen installer with a small launcher that drives uv.
- **How it works (from user logs on forums.ankiweb.net, via search):** the launcher keeps `uv.exe`, a `pyproject.toml`, a managed CPython and a `.venv` under `%LOCALAPPDATA%\AnkiProgramFiles`; it runs `uv run --no-project versions.py` to list versions and syncs the chosen one. A fix was needed to keep uv's cache inside the app folder.
- **Lesson:** the pattern works at scale, and its failure modes are documented: VPN/antivirus breaking downloads, cache location, and **SAC blocking `.pyd` files** (search result: "Anki 26.09.3 crashes on Windows 11 – Smart App Control blocks .pyd files", event 3077, `anki_rsbridge.pyd`; I could not open the thread, so unverified detail).
- **Use as:** (b) pattern. **Caveats:** AGPL — study, do not copy code.

### A3. InvokeAI Launcher — https://github.com/invoke-ai/launcher — 59 stars / Apache-2.0 (verified)
- **How it works:** a desktop launcher that bundles uv, uses it to install Python, create the venv and run the app; offers stable/prerelease, a "Repair Mode" checkbox and `uv cache clean`; checks for its own update once at startup and asks first. Windows production builds are signed in a `build-and-sign.yml` workflow.
- **Lesson:** "Repair" as a first-class button (delete env, resync) is cheap and removes most support cases. Producer equivalent: a `repair.bat` that deletes `.venv` and markers and re-runs setup.
- **Use as:** (b) pattern; Apache-2.0 so code can be read freely.

### A4. Comfy Desktop (archived repo) — https://github.com/Comfy-Org/desktop — 2.4k stars / GPL-3.0 / archived, superseded by Comfy-Org/Comfy-Desktop (verified)
- **How it works:** Electron shell bundling uv; on startup uv installs Python deps and starts the Python server. Signed and auto-updated through ToDesktop. User data in `%APPDATA%\ComfyUI`, model paths in `config.json`; logs split into `main.log` (shell) and `comfyui_<date>.log` (server) under `%AppData%\<app>\logs`.
- **Lesson:** separate program files, user data and dated logs; one log per process. The project now tells regular users to use the signed desktop app rather than the portable ZIP (ComfyUI installation doc, verified) — the ZIP route's documented failure is "if extraction fails, right-click → Properties → Unblock".
- **Use as:** (d) reference (GPL).

### A5. SignPath Foundation — https://signpath.org/terms (page marked draft; verified)
- **What it is:** free code signing for open-source projects; the certificate is issued to "SignPath Foundation", which appears as publisher.
- **Conditions read on the page:** OSI-approved licence for all components, no proprietary code, actively maintained, already released, documented; signing team owns the repo; MFA; named Authors/Reviewers/Approvers; a "Code signing policy" section on the project page; builds verified against the source repo; manual approval per release; can be revoked at their discretion.
- **Lesson:** the only no-cost route to a signature SAC accepts. It signs **Producer's own binaries only** (an installer or launcher exe). Unsigned upstream binaries "may be included in packages", but SAC still judges each of those on its own.
- **Blockers today:** Producer has no licence file, no release, and SignPath expects an established project. Realistic as a later step.
- **Use as:** (c) service. Related action: https://github.com/signpath/github-action-submit-signing-request (16 stars, verified).

### A6. Azure Artifact Signing (formerly Trusted Signing) — Microsoft docs (verified)
- Microsoft's Smart App Control signing page calls it "the preferred way to sign your app". Search snippets (unverified): Basic plan $9.99/month for 5,000 signatures; individual developers limited to USA and Canada.
- **Lesson:** the cheapest paid route if the owner is in the US/Canada. Decision for the owner, not needed now.

### A7. Velopack — https://github.com/velopack/velopack — 2.6k stars / MIT / Rust core (verified); Python SDK listed as ready on https://docs.velopack.io (verified)
- **What it is:** installer + auto-update framework: one command produces installer, full and delta packages and a self-updating portable build; migrates from Squirrel; hosts on any static file host including GitHub Releases.
- **Lesson:** the maintained successor to Squirrel.Windows (8.0k stars, MIT, "Contributors Needed" notice, verified). If Producer ever ships a real installer, use this rather than inventing one. Needs signing to be pleasant under SAC.
- **Use as:** (a) later, together with A5/A6. Internal details (install path, rollback) were not on the pages I read.

### A8. tufup — https://github.com/dennisvang/tufup — 149 stars / MIT (verified)
- **How it works:** wraps python-tuf (https://github.com/theupdateframework/python-tuf, 1.7k stars, MIT/Apache-2.0, verified). The app ships a trusted `root.json`; the client checks signed metadata, tries binary patches first and falls back to the full archive, extracts to a temp folder, then an install script copies into the app folder from a new process while the app exits. Works for "any type of application bundle, even plain python scripts". Channels for pre-releases.
- **Lesson:** the reference design for a signed updater in Python. For a one-user app the full TUF role set is heavier than needed; the part to adopt is "the app carries a public key; an update installs only if its manifest is signed by the matching private key that never sits on GitHub's servers".
- **Use as:** (b) pattern, or (a) if several people ever install Producer.

### A9. GitHub release integrity features (docs, verified via search + docs page)
- Release assets expose SHA-256 digests in the REST API (June 2025). Immutable releases (GA 28 Oct 2025) lock assets and tags and attach a signed attestation, checked with `gh release verify-asset`. Artifact attestations: `actions/attest@v4`, verify with `gh attestation verify`.
- **Lesson:** moving the updater from "branch tip" to "latest published immutable release, digest checked" costs nothing and removes two real risks: installing a half-pushed commit, and a moved tag.

### A10. Home Assistant diagnostics — https://contributors.home-assistant.io/core/integrations/diagnostics/ (verified)
- **How it works:** each integration returns a dict; `async_redact_data(data, TO_REDACT)` replaces values of listed keys with `**REDACTED**` through nested dicts and lists, leaving `None`/empty values visible so "unset" can be seen. Users download one JSON file from a menu. The docs state redaction "does not catch everything" and require a manual review; names, emails, coordinates are excluded as well as keys.
- **Lesson:** the exact model for Producer's "Copy diagnostics" (section D7).
- **Use as:** (b) pattern (Apache-2.0 project).

### A11. Syncthing — support bundle and host check — docs.syncthing.net (verified)
- `GET /rest/debug/support` returns a ZIP; GUI credentials and API key are redacted automatically; the docs still tell users to review it. Since 0.14.6, when the GUI is bound to localhost Syncthing rejects requests whose `Host` is not localhost/127.0.0.1/[::1] to stop DNS rebinding (FAQ via search).
- **Lesson:** two independent confirmations of what Producer already does (Host check) and should add (redacted bundle).

### A12. OBS itself as the only audio path — obs-websocket protocol (verified in the protocol document)
- `SaveReplayBuffer` → event `ReplayBufferSaved{savedReplayPath}` (or `GetLastReplayBufferReplay`) → `SetInputSettings` on a Media Source → `TriggerMediaInputAction` (`…RESTART`) → `MediaInputPlaybackEnded`. Monitoring: `SetInputAudioMonitorEnabled`/`GetInputAudioMonitorEnabled` (added 5.8.0); the older `SetInputAudioMonitorType` with `OBS_MONITORING_TYPE_NONE | MONITOR_ONLY | MONITOR_AND_OUTPUT` is marked deprecated. `GetStats` gives dropped/skipped frames and CPU for the planned stream-health helper.
- **Lesson:** answers open question 5 without any driver (section D5).

### A13. Anthropic docs: prompt caching, vision, batches, token counting, pricing — platform.claude.com (all verified this session)
See section D6 for the numbers and what they mean for Producer.

### A14. Windows toast libraries
- **win11toast** — https://github.com/GitHub30/win11toast — 337 stars / MIT (verified). WinRT; `audio={'silent': 'true'}` is documented; `notify()` non-blocking, `toast_async()` awaitable; buttons return a result. 30 open issues; a callback example shows a truncated argument.
- **Windows-Toasts** — https://github.com/DatGuy1/Windows-Toasts — 145 stars / Apache-2.0 (verified). WinRT; `on_activated` callback. Silent-audio and app-identity registration are in its readthedocs, which I did not read (unverified).
- **Lesson:** for the planned "silent pop-up when something waits for approval": send a toast with silent audio whose click opens the panel. Both pull in WinRT native wheels — more unsigned `.pyd` files for SAC to judge, so pin and test.
- **Use as:** (a), optional.

### A15. pytest-recording + VCR.py — https://github.com/kiwicom/pytest-recording (618 stars, MIT) / https://github.com/kevin1024/vcrpy (3.0k stars, MIT) (verified)
- `@pytest.mark.vcr`; default record mode `none` (no surprise network); `--block-network`; `vcr_config` fixture with `filter_headers` to strip `authorization`.
- **Caveat:** the Anthropic Python SDK 1.x is built on `httpx2`, not `httpx` (stated in the SDK README bundled with my tooling). VCR.py and respx (https://github.com/lundberg/respx, 847 stars, BSD-3, "requires HTTPX 0.25+") patch `httpx`; I found no statement that either intercepts `httpx2`. Inference: keep Producer's existing injected fake client, and for recorded real responses point `base_url` at a tiny local fake server, which works whatever the HTTP library is.

## B. Also worth knowing

Distribution
- **pyapp** — https://github.com/ofek/pyapp — 2.0k / Apache-2.0 or MIT / Rust (verified). A Rust stub that installs Python + your package at first run, with optional self-update commands. Building needs Rust; the resulting exe is unsigned unless you sign it, so under SAC it is worse than a `.bat`.
- **PyInstaller** — https://github.com/pyinstaller/pyinstaller — 13.2k (verified; licence not named on page). Freezes to a folder or one exe. One-file mode unpacks DLLs to temp on each run (background knowledge) — every unpacked unsigned DLL is judged by SAC.
- **Nuitka** — https://github.com/Nuitka/Nuitka — 15.3k / AGPL-3.0 with runtime exception (verified). README says default Windows builds may be flagged as malware and that avoiding it is supported only in Nuitka commercial.
- **Briefcase** — https://github.com/beeware/briefcase — 3.4k / BSD-3 (verified). MSI packaging with signing support per its docs (not read).
- **constructor** — https://github.com/conda/constructor — 501 stars (verified). Builds the Miniconda-style `.exe`/`.msi` installers.
- **pixi** — https://github.com/prefix-dev/pixi — 8.1k / BSD-3 (verified). Conda-based lockfile manager; could pin Python and Node together (Node support not confirmed on the page). `winget install prefix-dev.pixi`.
- **WinPython** — https://github.com/winpython/winpython — 2.3k / MIT (verified). Portable Python folder.
- **text-generation-webui** — https://github.com/oobabooga/text-generation-webui — 47.8k / AGPL-3.0 (verified). Two tiers: a portable ZIP ("unzip, double-click") and `start_windows.bat` that installs Miniforge into `installer_files/`; `update_wizard_windows.bat`; all user content in `user_data/`; "delete `installer_files` and run start again" as the reset. Closest in spirit to Producer today.
- **AUTOMATIC1111** — 165.5k / AGPL-3.0 (verified). `sd.webui.zip` with `update.bat` + `run.bat`.
- **Stability Matrix** — https://github.com/LykosAI/StabilityMatrix — 9.2k / AGPL-3.0 source, separate EULA for binaries (verified). Embedded Git and Python; "fully portable — move the Data directory".
- **Pinokio** — https://github.com/pinokiocomputer/pinokio — 8.5k / MIT (verified). JSON install scripts (`shell.run`, `venv`), own Conda/Pip/NPM under `~/pinokio`.
- **Open WebUI** — 162.5k / own licence with branding clause (verified). `pip`, `uvx --python 3.12 open-webui@latest serve` with `DATA_DIR`, Docker, desktop app.
- **Jan** — https://github.com/janhq/jan — 47.0k / Apache-2.0 / Tauri (verified).
- **Tauri** — 114.4k / Apache-2.0 or MIT (verified): tray, built-in updater. **pywebview** — 6.2k / BSD-3 (verified). **flaskwebgui** — 784 / MIT (verified): opens Chrome in `--app` mode on a local FastAPI server. **NiceGUI** — 16.4k / MIT (verified).
- **Mix It Up** (stream bot, MIT per its site; unverified): its FAQ says Windows may show a SmartScreen prompt for unsigned executables — i.e. comparable streamer tools mostly ship unsigned and accept the warning, which SAC does not allow.
- **Firebot** — https://github.com/crowbartools/Firebot — 494 / GPL-3.0 (verified).

Updating
- **WinSparkle** — https://github.com/vslavik/winsparkle — 1.5k / MIT (verified). Appcast feed; updates signed with Ed25519, public key embedded in the app; `pywinsparkle` binding.
- **minisign** — https://github.com/jedisct1/minisign — 3.0k / ISC (verified). Tiny file signing; Ed25519 keys supported (page says SLH-DSA is now the default format); `py-minisign` exists.
- **PyUpdater** — archived 26 Sep 2022 (verified). Do not use.

Background / processes
- **pystray** — https://github.com/moses-palmer/pystray — 578 / LGPL-3.0 (verified). Tray icon. LGPL is fine as an installed dependency.
- **WinSW** — https://github.com/winsw/winsw — 14.6k / MIT (verified). Runs any exe as a Windows service. Wrong tool here: services run in session 0 and cannot use the mic, hotkeys or tray.
- **psutil** — 11.4k / BSD-3 (verified).

Logging / errors
- **structlog** — 5.0k / Apache-2.0 or MIT (verified). **loguru** — 24.2k / MIT (verified): one-line rotation/retention/zip; README warns `diagnose=True` is the default and "may leak sensitive data in prod".
- **Bugsink** — https://github.com/bugsink/bugsink — 2.3k (verified; licence not named on page). Sentry-SDK-compatible, single container. **GlitchTip** — MIT (verified on GitLab). Both need a server; overkill for one user.
- **gitleaks** — 32.3k / MIT (verified). Secret scanner with pre-commit hook and GitHub Action.

Resilience
- **tenacity** — 8.9k / Apache-2.0 (verified). **stamina** — 1.5k / MIT (verified): tenacity with safe defaults (jitter, caps on attempts and total time, async, test mode that disables retries). Note the Anthropic SDK already retries twice by default.

LLM observability
- **LiteLLM** — 66.4k (verified; licence not named on page; has a commercial-licence enterprise tier). Its `model_prices_and_context_window.json` is the community price table.
- **tokencost** — https://github.com/AgentOps-AI/tokencost — 2.0k / MIT (verified).
- **Langfuse** — 39.2k / MIT except `ee` (verified); self-host is Docker Compose. **Helicone** — 6.3k / Apache-2.0 (verified); six services. **Phoenix** — 12.9k / Elastic License 2.0 (verified); `pip install arize-phoenix`, `phoenix serve`, SQLite. **OpenLLMetry** — 7.6k / Apache-2.0 (verified); instruments the Anthropic SDK via OpenTelemetry.
- **GPTCache** — 8.2k / MIT (verified). README says no new model/API support is being added and warns of false cache hits.

Audio / testing
- **obs-browser** — 921 stars (verified). `window.obsstudio` with control levels 0–5; `saveReplayBuffer` needs level BASIC.
- **SoundCard** — 770 / BSD-3; **python-sounddevice** — 1.3k / MIT (verified).
- **playwright-python** — 15.2k / Apache-2.0 (verified).

## C. Looked at and rejected

- **Virtual-Audio-Driver** — https://github.com/VirtualDrivers/Virtual-Audio-Driver (461, MIT) — README: "in beta and requires test signing to be enabled". Not acceptable on this PC.
- **Scream** — https://github.com/duncanthrax/scream (2.0k, MS-PL) — Windows 11 install needs Secure Boot off and test mode.
- **VB-Cable / VoiceMeeter** — closed-source donationware; not needed (D5).
- **win-capture-audio** — https://github.com/bozbez/win-capture-audio (4.0k, GPL-2.0) — beta plugin; OBS has per-application audio capture built in (background knowledge).
- **obs-replay-source** — https://github.com/exeldro/obs-replay-source (180, GPL-2.0) — in-memory slow-motion replays; an extra unsigned plugin DLL inside OBS, and hotkey-driven. The plain replay-buffer + Media Source route needs nothing installed.
- **PyOxidizer** (6.2k, MPL-2.0) — no recent-activity evidence on the page; complex.
- **PyUpdater** — archived.
- **WinSW / NSSM services** — wrong session for mic/hotkeys.
- **Langfuse / Helicone self-hosted** — Docker stacks for a one-person app whose own cost meter already does the job.
- **GPTCache / semantic caching** — Producer's calls are commands and screenshots; a "similar enough" cached answer would be a wrong action.
- **Sentry-style crash servers (Bugsink, GlitchTip)** — need hosting; a local log + diagnostics button covers it.
- **winotify** — https://github.com/versa-syahptr/winotify (94, MIT) — needs PowerShell; no silent option documented.
- **obsws-python** — page showed 2 stars / GPL-3.0; no mock server. No reusable obs-websocket v5 mock exists as a package; Producer's own `tests/fake_obs.py` is the normal approach.
- **Electron shell for Producer** — adds a large unsigned binary to solve a problem the browser/OBS dock already solves.

## D. Cross-cutting findings and answers

### D1. Smart App Control: what gets blocked, and what successful projects do (open question 1)

Read from Microsoft's docs and from Eric Lawrence's April 2026 write-up (he works on this at Microsoft; https://textslashplain.com/2026/04/28/smart-app-control/):
- SAC judges **every code module** loaded — exe, DLL, MSI — not only the program you clicked. Signed code passes if the certificate chains to Microsoft's Trusted Root Program (SHA-256; RSA advised; self-added roots do not count). Unsigned code runs only if Microsoft's cloud knows that exact file as good. Unknown + unsigned = blocked, with no "run anyway".
- Separately, a fixed list of file types is refused outright **if the file carries Mark of the Web**: includes `.bat`, `.cmd`, `.ps1`, `.js`, `.vbs`, `.lnk`, `.reg`, `.dll`, `.iso`, `.hta`, `.appx`. No override in the dialog.
- "A signed stub installer that drops unsigned code isn't enough."
- Since Windows Security app v1000.29554 (April 2026) SAC can be turned back on after being turned off. (The owner's rule stands; this only means older "it's irreversible" advice is out of date.)
- Elastic's analysis (verified) adds that a file can gain a good reputation label within hours and that script hosts with good reputation (it names Node.js and AutoHotkey) are trusted.

What that means for Producer today (inference, consistent with it working on the owner's PC):
- `start.bat` runs because it has **no** Mark of the Web once the ZIP was unblocked, or because the updater wrote it (programs that write files themselves do not add the mark — the updater's docstring is right).
- `python.exe` (PSF-signed) and `node.exe` (signed) pass. `.py` and `.mjs` files are data to those interpreters, not modules SAC judges.
- The exposed part is **unsigned native files inside packages**: numpy, ctranslate2/faster-whisper, pydantic-core, PortAudio DLL in sounddevice, pynput's dependencies, and Node addons for Discord voice (opus/sodium `.node` files). They load only because those exact builds are widely used and known. Reports of this failing for less common packages: pywin32 `win32api.pyd` (python-win32 list, 2023), MetaTrader5 `_core.pyd`, Anki `anki_rsbridge.pyd`, Antigravity `conpty.node` (all via search, unverified detail).

What successful projects do:
1. Ship a **signed installer and signed own binaries** (InvokeAI launcher, Comfy Desktop, Anki). This is the only complete answer.
2. Otherwise ship a ZIP and tell users to Unblock it (ComfyUI portable, text-generation-webui, Producer). Works with SAC only because the mark is removed before extraction.
3. Keep third-party native code to mainstream, older builds.

Smoothest path for Producer, in order of effort:
- **Now (free):** pin every dependency to exact versions with hashes, chosen from builds that have been public for weeks; never auto-upgrade them outside a Producer update. Add a start-up self-check that imports each native module separately and, on `ImportError`/WinError 4551, says in plain words "Windows blocked part X" instead of dying. Treat any new native dependency as a decision needing a test on the owner's PC first.
- **First-install without the Unblock step (free):** offer `git clone` (inference: git does not add the mark; not confirmed by a source) or keep the README's Unblock step. A PowerShell one-liner is another route but I did not verify its behaviour under SAC.
- **Later (free, with conditions):** SignPath Foundation for a small signed `Producer.exe` launcher/installer. Needs a licence, releases and an established project.
- **Later (paid/accounts):** Artifact Signing (~$10/month, US/Canada individuals), Certum open-source certificate (about €49–69 plus hardware or cloud option; issued to the person's name with an "Open Source Developer" prefix; search snippets), or Microsoft Store MSIX (Microsoft signs MSIX for Store distribution; individual registration listed as free on the current page, an older page says ~$19; search snippets).

### D2. Should Producer move off "venv + start.bat"? (open question 2)

Recommendation: **keep `start.bat` as the visible entry point, replace pip + unpinned requirements with uv + a committed lockfile, keep python.org Python for now.**
- Fixes: reproducible installs; an update's dependency change is all-or-nothing; faster first run; `uv run --locked` detects a stale environment by itself, so the `fc /b … .installed` marker logic goes away; a "Repair" path becomes one command.
- Does not fix: SAC (nothing but signing does); Node (still separate — `npm ci` with the lockfile is already the right call).
- Optional later step: let uv supply Python too and drop the manual Python install — only after confirming on the owner's PC that uv-managed Python and its `.pyd` files load under SAC.
- Not recommended: freezing with PyInstaller/Nuitka. It produces a brand-new unsigned exe on every build, which is the worst case for SAC, and it conflicts with "updates are plain files from my repo".

### D3. Safest updater design (open question 3)

What comparable projects agree on (tufup/TUF, WinSparkle, Tauri, Velopack, Squirrel, GitHub immutable releases):
1. Update to a **named release**, never a moving branch.
2. **Verify before touching anything:** at least a SHA-256 from a second channel; better, a signature made with a key that is not stored on the download host.
3. **Stage, then switch:** unpack the whole new version beside the old one; switch with one rename; keep the old version.
4. **Prove the new version starts**, else switch back automatically.
5. **Back up user data** before a version that changes its format; give data a version number.
6. Ask first; never mid-session (Producer already refuses while live).

Applied to Producer's existing updater (which already has good parts: size/count caps, path checks, protected folders, compile check, "not while live", previous copy kept):
- Follow `releases/latest` of an immutable release; compare the asset's API `digest`.
- Embed an Ed25519 public key in `updater.py`; the release carries `manifest.json` (path → sha256) plus its signature; refuse on mismatch. The private key stays on the owner's side or in a CI secret. This closes "someone with repo write access, or a compromised GitHub token, pushes code to my PC".
- Unpack into `app-<version>/`; `start.bat` reads a one-line `current.txt`. Switching is one atomic file replace; rollback is writing the old name back.
- After restart the new version writes `data/update/healthy-<version>` once the server is up and OBS code has loaded; if `start.bat` sees a crash before that marker, it points `current.txt` back and says so.
- Before first start of a new version: zip `data/` (minus caches) to `data/backups/`, keep the last three; add `schema` integers to the JSON stores with small forward-only migration functions.
- Run dependency sync for the new version **before** the switch, so a failed download leaves the old version running.

### D4. How a 127.0.0.1 server gets attacked from a web page, and the checklist (open question 4)

The attacks, with cases:
- **DNS rebinding** — attacker's domain re-resolves to 127.0.0.1 so the browser treats your server as "their" origin and can read responses. Ollama CVE-2024-28224 (fixed 0.1.29 with a Host check); MCP Python SDK CVE-2025-66416 (no rebinding protection by default until 1.23.0); Jupyter MCP Server CVE-2026-77359 (one route skipped the check).
- **Cross-site request forgery** — any page can *send* a request to localhost even if it cannot read the answer. "Simple" POSTs (form or `text/plain` bodies) skip the CORS preflight. ComfyUI CVE-2026-6589: origin check bypassed with `Origin: null` from a sandboxed iframe.
- **Cross-site WebSocket hijacking** — WebSockets ignore same-origin policy; the server must check `Origin`. Vite CVE-2025-24010 (also `Access-Control-Allow-Origin: *`); Claude Code IDE extensions CVE-2025-52882 (fixed 1.0.24).
- **0.0.0.0-day** (Oligo) — browsers allowed requests to `0.0.0.0`, reaching local services; browsers have since blocked it.
- **Permissive CORS** — `*` lets any site read responses.
- **Stored HTML shown in the trusted page** — the ComfyUI chain used stored content to run script in the app's own origin.
- **Port squatting / other local programs** — anything on the PC can call the API or pretend to be the panel.
- Browser-side help: Chrome 142 shipped a "Local Network Access" permission prompt for public sites contacting local or loopback addresses; at the time of that post WebSockets were not yet covered. Treat it as a bonus, not a defence.

Checklist (✔ = Producer already does it):
1. ✔ Bind `127.0.0.1` only.
2. ✔ Exact `Host` allow-list on every HTTP route and WebSocket.
3. ✔ Exact `Origin` allow-list; `null` rejected.
4. ✘ **Require proof of same-origin on every non-GET:** `Origin` present and allowed, or `Sec-Fetch-Site: same-origin`. Reject when both are absent.
5. ✘ **Require `Content-Type: application/json`** on POST (forces a preflight for cross-site callers, which then fails).
6. ✔ No CORS headers at all.
7. ✘ **Per-start secret token** for the panel: generated at launch, embedded in `/panel`, sent in a header on POST and as the first WebSocket message. Stops other local programs and stale tabs. Jupyter's token model is the precedent.
8. ✔ No state change on GET (keep it so).
9. ✔ Secrets never returned by any endpoint.
10. ✘ **Response headers on the panel:** `Content-Security-Policy` (`default-src 'self'; frame-ancestors 'self'; media-src 'none'; object-src 'none'`), `X-Frame-Options`/`frame-ancestors` so no site can frame the panel and trick clicks on Confirm, `Referrer-Policy: no-referrer`. (OBS's dock and Browser Source load the pages directly, not in a frame; confirm in a test.)
11. ✔ Generated widgets run in a sandboxed frame without same-origin; keep them unable to reach `/api` (their requests carry `Origin: null`).
12. ✘ Split privileges: the overlay page never needs POST routes; give the panel token only to `/panel`.
13. ✘ On start, if the port is taken, say so and stop (never fall back silently to another port the user then pastes a key into).
14. ✘ A test for each attack: wrong Host, missing Origin POST, `Origin: null`, cross-origin WebSocket, `text/plain` POST.

### D5. Guaranteeing no app sound reaches the default speakers (open question 5)

Cleanest design: **Producer's processes never open an audio output device at all; every sound is an OBS source.**
- Python: use `sounddevice` input streams only; add a test that fails if any output stream API is imported or called. The Node helper already never plays.
- Overlay Browser Source: tick **"Control audio via OBS"**. With it ticked OBS takes the page's audio into its mixer and you hear nothing unless monitoring is switched on; unticked, it plays through desktop audio (OBS forum reports; consistent across threads; not from official docs). Producer can read the source's settings over the WebSocket at start and warn if the box is off (the setting's key name is, from memory, `reroute_audio` — unverified).
- Replays and alerts: a Media Source fed with the file path from `ReplayBufferSaved`, with monitoring off (`SetInputAudioMonitorEnabled false`, or the older monitor type `…NONE`). It then exists only in the stream/recording mix. Check the state at start and before each replay; refuse to play if monitoring is on.
- Control panel (normal browser or OBS dock): no `<audio>`/`<video>`, and `media-src 'none'` in its CSP so a future mistake cannot make sound.
- Toasts: silent audio flag (win11toast `audio={'silent':'true'}`).
- Generated widgets: already sandboxed without sound.
- A virtual audio cable is **not** needed. The open-source ones require test-signing (rejected above); the usable ones are closed-source.
- Known OBS quirk: several forum threads report glitches with "Control audio via OBS" when the monitoring device is "Default". Not relevant while monitoring is off.

### D6. Highest-impact Claude cost reductions for frequent small calls with images (open question 6)

Facts from Anthropic's current docs (read this session):
- **Image cost** = ⌈width/28⌉ × ⌈height/28⌉ tokens. Haiku 5.5 is a "Claude 4.7 and later" model, so it is in the high-resolution tier: up to 2,576 px long edge / 4,784 tokens, no automatic downscale below that. A 1920×1080 frame costs 2,691 tokens; 960×540 (Producer's watcher) costs 35×20 = 700; 640×360 costs 23×13 = 299. "If you don't need the additional fidelity… downsample images before sending."
- **Prompt caching:** minimum prefix 512 tokens on Haiku 5.5 / Sonnet 5.6 / Opus 5.6; below it nothing is cached and no error is raised. Order is tools → system → messages. Writes 1.25x (5 min) or 2x (1 h); reads 0.1x on Haiku 5.5, 0.05x on Sonnet/Opus 5.6. A read refreshes the timer for free. Adding or removing images invalidates only the *messages* part of the cache, not tools/system. A cache entry is usable only after the first response starts. A `max_tokens: 0` request can pre-warm.
- **Batches:** 50% off input and output, stacks with caching; most finish within an hour, hard expiry 24 h; results kept 29 days; vision supported.
- **Token counting** endpoint accepts system, tools and base64 images; result is an estimate.
- **Tool overhead:** having any tool adds about 286 tokens of hidden system prompt on Haiku 5.5.
- **Haiku 5.5 price jumps 5x** for a request whose prompt exceeds 100,000 tokens.
- Thinking is on by default on Haiku 5.5 and is billed as output; default effort is `medium`.

Ranked for Producer (arithmetic is mine, at Haiku 5.5 prices):
1. **Send fewer watcher looks** (largest lever). One look ≈ 1,700 input tokens ($0.00017) plus output. At one look every 5 s that is ~720 looks/hour. Replace the byte-equality test with a cheap local change measure (downscale the frame to ~32×18 grey, compare with the last *sent* frame; skip under a threshold; back off the interval while still or not live — already planned as "watching more cleverly"). Halving looks halves the cost.
2. **Keep output small.** Output costs 5x input per token. Keep `effort: low`, ask for the one-line note and tool call only, and check how many output tokens the looks really use (thinking included) from `usage.output_tokens`.
3. **Right-size the image.** 640×360 instead of 960×540 saves ~400 tokens per look (about a quarter of input) if widget overlap is still judged correctly — test on recorded frames. For the designer's self-check on Opus 5.6, crop to the widget rather than sending 1920×1080 (2,691 tokens → a few hundred).
4. **Make sure the watcher prefix actually caches** (finding 0.7). If tools + system is under 512 tokens, caching is silently off. Either accept it (saving is small: ~800 tokens × 90% per look) or move stable guidance into the system prompt until it clears the minimum. Verify with `cache_read_input_tokens > 0`.
5. **Brain requests: the 1-hour TTL already chosen is the right one** for requests that arrive minutes apart (docs: 5–60 minute gaps are the only window where the 2x write pays). Keep tools and system byte-stable; put notes, memory, widget list and the picture in the user turn (changing notes inside `SYSTEM` would rewrite the cache). Optional: a `max_tokens: 0` warm-up when the stream goes live so the first spoken request is fast.
6. **Batch API for anything nobody waits for:** end-of-stream learning and the recap. Half price, but these already cost 1–3 cents, so do it only if it is a few lines.
7. **Do not add a model cascade for the watcher.** Haiku is already the cheapest tier and each model has its own cache. The existing "Fast/Smarter" switch is the cascade for requests.
8. **Meter accuracy:** add the >100k-token Haiku tier and a batch flag to `costs.py`; record cache-read share per feature so a silent cache break shows up in the Spending box.

Not worth it: LiteLLM/Langfuse/Helicone (Producer's meter reads the same `usage` fields), semantic caching (wrong-action risk), tokencost (prices are three numbers already checked against the pricing page).

### D7. A "Copy diagnostics" button (open question 7)

Pattern (Home Assistant + Syncthing + Tailscale's bug-report idea):
- One button in Settings → builds a text block → shows it in a box → **Copy**. The user sees exactly what will be pasted. Nothing is uploaded.
- Build it from an **allow-list**, not by scrubbing a dump: Producer version/commit and update channel; Windows build; Python and Node versions; pinned package versions; which features are on; OBS connected yes/no and its version; scene and source *counts*; mic device name; talk key; speech model; last 200 log lines; last 30 Activity lines; last error with traceback; cost totals; cache hit share; results of the start-up self-checks (native modules loaded, port free, overlay audio box ticked).
- Then scrub anyway, in one function used by both the log writer and the bundle: any value from `.env`; regexes for `sk-ant-…`, Discord token shape (already in `server.py`), long base64/hex strings; the Windows user name inside paths (`C:\Users\<name>` → `%USERPROFILE%`); Discord user IDs and friends' names (replace with Person 1/2); tickers and trade lines (replace with counts); memory contents (counts only).
- Needs a real log first: Python `logging` with a rotating file in `data/logs/` (5 files × 1 MB), INFO level, one line per request/action/error with a short request id; tracebacks **without local variable values** (loguru's default `diagnose=True` would leak them — avoid or turn off). The Node helper logs to its own file.
- Add a unit test that feeds fake secrets through the scrubber and asserts none survive, and run gitleaks in CI on the repo.

### D8. Techniques several projects agree on
- Program files, user data and logs live in three separate places; "portable" means the data folder can be moved (ComfyUI, Stability Matrix, text-generation-webui `user_data/`).
- A visible **Repair/Reset** path that rebuilds the environment without touching data (InvokeAI, text-generation-webui).
- Launchers bundle uv rather than asking for Python (Anki, InvokeAI, Comfy Desktop).
- Updates are opt-in, checked at start, never mid-session.
- Localhost servers check `Host` and `Origin` and still add a token (Syncthing, Jupyter, MCP SDK after its CVE).
- Diagnostics are redacted by key list and still reviewed by the user before sharing.

### D9. Pitfalls others hit
- Auto-update that breaks under SAC weeks after a working install (hermes-desktop issue).
- Origin checks that treat an unparseable or `null` origin as "no origin, allow" (ComfyUI).
- Host checks that exist on the main route but not on a helper route (Jupyter MCP).
- Loguru-style rich tracebacks and debug logs leaking secrets.
- Caches that silently stop hitting after a prompt change — only `usage` shows it (Anthropic docs).
- Signed stub + unsigned payload does not satisfy SAC.

### D10. Feature ideas not yet planned
1. **Start-up self-check panel** ("Everything Producer needs": native modules, Node helper, port, OBS link, overlay source present and audio box ticked, mic present, API key valid) — each line green or a plain-English fix.
2. **Safe mode start** (`start-safe.bat`): no voice, no Discord, no watcher — for when something is blocked.
3. **Repair button / `repair.bat`.**
4. **Automatic rollback** after a bad update, plus "Go back to the previous version" button.
5. **Data backups** before updates and a "Restore backup" list.
6. **Tray icon + hidden console** so closing a window by accident does not end the stream tools; single-instance guard that focuses the existing panel instead of failing.
7. **Start with Windows** (a Startup-folder shortcut the panel can add/remove; no service).
8. **Watchdog for the Node helper** with capped restarts and backoff, state shown in the panel; child tied to the parent with a Windows Job Object so it can never be orphaned (mechanism from background knowledge, unverified here).
9. **Stream-health line** from `GetStats` (skipped frames, CPU) — already wanted in section 5 of the brief.
10. **Cache-health line in Spending** (share of input read from cache per feature).
11. **GitHub Actions on `windows-latest`** running the 95 tests plus Playwright checks of panel and overlay on every push, and building the signed manifest for releases.
12. **A licence file** — needed for SignPath, winget or the Store, and currently absent.
