# 10 — Seeing the stream: watcher, privacy guard, broken-picture and presence detection, done cheaply

Scope: how other projects look at a screen or video cheaply, detect private information, detect broken pictures and an empty chair, and decide when a paid model call is worth it. About 75 projects/pages were considered. "Verified" means I opened the repository or official page in this session; star counts are as the page showed them (December 2026). GitHub pages did not show last-commit dates in the fetched view, so "last activity" is given only where a page stated it. Speed figures marked "estimate" are my own inference, not something a page said.

Read first: three findings about today's `producer/vision.py` that the research bears on directly.

1. **The "nothing changed" check almost never fires.** `tick()` skips a look only when the new screenshot's base64 text is byte-identical to the last one. Any webcam noise or game motion makes every frame differ. Every project below that skips frames uses a perceptual measure (hash distance, SSIM, histogram or mean absolute difference) with a threshold, not equality.
2. **Pictures go to Claude with no local check first.** The planned Markets rule says balances must never be in anything sent to Claude, "including pictures of the stream". That needs a local privacy guard that runs before a frame is sent, not only a guard that warns about what viewers see.
3. **Prompt caching may be doing nothing for the watcher.** Anthropic's caching page (fetched) gives a 512-token minimum for Haiku 5.5 and says a shorter prompt is processed uncached with no error. The watcher's system text plus one tool is close to that line. Check `cache_read_input_tokens` in the usage; if it is 0, pad the stable prefix (for example with the layout rules and slot geometry) or drop the marker.

---

## A. Top picks

### A1. screenpipe + ScreenLeak
- https://github.com/screenpipe/screenpipe — 22.9k stars / "Screenpipe Commercial License" (source-available, personal non-commercial use only; not open source) / Rust + TypeScript — verified.
- https://github.com/screenpipe/screenleak — 30 stars / code Apache-2.0, data CC BY 4.0, model licence not stated / Python benchmark, Rust runtime — verified.
- What it is: a 24/7 screen and audio recorder with search; ScreenLeak is its public benchmark and demo of models that redact secrets and PII from captured screen text and screenshots.
- How it works: capture is event-driven (app switch, click, typing pause, scroll, clipboard) with a periodic idle fallback, "only when something actually changes" (README). A third-party code walkthrough (scrapbox, Feb 2026; I could not open the source file itself, both guessed paths returned 404) describes a `FrameComparer` using a histogram difference with default threshold 0.02, a forced capture every 10 s so the pipeline never stalls, and an OCR cache keyed by `(window_id, image_hash)` so unchanged windows are never re-read. Windows text comes from the accessibility tree first, the built-in Windows OCR second. README planning figures: 5–20% CPU, 0.5–3 GB RAM.
- ScreenLeak numbers (self-reported by the maintainers): text redactor `v61` is a 42.9 MB int8 ONNX model, 0.76 ms median on Apple Silicon, 85.2% "zero-leak" on 422 cases, against 35.4% for Microsoft Presidio and 37.7% for Google Cloud DLP in their table. The image redactor (RF-DETR, no OCR) takes about 701 ms per frame on CPU and produces 6.37 false boxes per clean screen on unseen apps, so it is a blanket masker, not a classifier.
- Lesson for Producer: (1) change gate + forced periodic look + result cache keyed by image hash is the standard shape for "watch cheaply"; (2) regex-only secret detection misses a lot on OCR text, so layer it (own-secret matching, patterns, keywords, then a model); (3) cache the watcher's last verdict by perceptual hash so returning to a scene seen before costs nothing.
- Use as: (b) pattern; ScreenLeak's categories and test cases as (d) reference for a test set.
- Caveats: screenpipe's licence forbids copying code. ScreenLeak model licence is unstated, so do not ship the weights without asking.

### A2. Advanced Scene Switcher (OBS plugin)
- https://github.com/WarmUpTill/SceneSwitcher — 1.6k stars / GPL-2.0 / C++ / v1.38.0, forum page "last update: yesterday" — verified (repo, wiki, forum resource page).
- What it is: the main OBS automation plugin: macros made of conditions and actions.
- How it works: 36 condition types including Video, Window (title), Process, Idle detection, OBS statistics, Source, Scene item transform, Streaming, Replay buffer, Websocket; 36 action types including Scene item visibility, Filter, Screenshot, Replay buffer, System tray notification. The Video condition (wiki) offers: exactly matches / does not match a reference image; **has changed / has not changed** (with a "pattern matching" tolerance option); **has no output** (source is 0x0, explicitly "not the same as a black image"; the wiki says checking the source's dimensions is cheaper); matches pattern (similarity slider, alpha mask to ignore regions, per-condition check frequency); contains object (OpenCV Haar cascade, scale factor, minimum neighbours, min/max size); contains text (Tesseract, English model, "larger text is easier"). Every check can be limited to a drawn area "to reduce processing cost". Wiki warnings: pattern matching is "rather resource expensive", object detection "very resource intensive", and sources that are not being rendered may not produce frames (workaround: a windowed projector).
- Lesson for Producer: this is the closest existing "watcher by rules" and its condition list is a ready-made checklist for Producer's rule engine: source has no output, source unchanged for N seconds, pattern present in region, window title matches, idle. Copy the design choices: per-rule region, per-rule check interval, per-rule duration ("true for at least N seconds") and a mask image. Its "window title + Display scene" macros are also how streamers hide private windows today.
- Use as: (c) the owner could run it alongside for simple rules right now; (b) pattern for Producer's own rules.
- Caveats: GPL-2.0, study only. Haar cascades give false faces; use YuNet instead (A6).

### A3. obs-websocket protocol: the free signals
- https://github.com/obsproject/obs-websocket (protocol.md fetched) — bundled with OBS, already used by Producer.
- Verified request details worth using:
  - `GetSourceScreenshot`: works on **any input or scene, not only the program output**; `imageWidth`/`imageHeight` 8–4096 with aspect kept; `imageCompressionQuality` −1..100; formats listed by `GetVersion`. So one cheap call can return a 64-pixel-wide thumbnail of just the game capture or just the webcam.
  - `GetSourceActive` → `videoActive` (in program) and `videoShowing`.
  - `GetStats` → `cpuUsage`, `averageFrameRenderTime`, `renderSkippedFrames`, `outputSkippedFrames`; `GetStreamStatus` → `outputSkippedFrames`, `outputTotalFrames`, `outputCongestion`, `outputReconnecting`.
  - `GetSceneItemTransform`/`GetSceneItemList` (inner fields not documented in protocol.md; OBS forum threads confirm a game capture that has not hooked reports a 0x0 size).
  - `GetReplayBufferStatus`, `SaveReplayBuffer`, `GetLastReplayBufferReplay`; events `InputActiveStateChanged`, `ReplayBufferSaved`.
- Lesson for Producer: most "broken picture" checks need no vision at all (see D, question 2). Also, the face cam's exact rectangle on screen is available from the scene item transform, so "is a widget covering my face cam" is arithmetic on two rectangles, not a model call.
- Use as: (a) already a dependency.
- Caveats: I found no published measurement of what a screenshot request costs OBS; measure `averageFrameRenderTime` before and after at the chosen rate.

### A4. OpenRecall and Windrecorder (how recorders skip frames)
- https://github.com/openrecall/openrecall — 3.0k stars / AGPL-3.0 / Python — verified, source file `openrecall/screenshot.py` read.
- https://github.com/yuka-friends/Windrecorder — 4.0k stars / GPL-2.0 / Python 3.12, Windows — verified, `config_default.json` read.
- How they work: OpenRecall loops every 3 s (`time.sleep(3)`), skips entirely when `is_user_active()` is false, computes a single global SSIM on grayscale (K1 0.01, K2 0.03, no window, no resize) and only stores/OCRs a screenshot when similarity is below 0.9. Windrecorder: `screenshot_interval_second: 3`, `screenshot_compare_similarity: 0.7`, `ocr_compare_similarity: 0.7`, `screentime_not_change_to_pause_record: 5`, default `ocr_engine: "Windows.Media.Ocr.Cli"` with `ocr_short_size: 768` (it downsizes before OCR), heavy work (embedding, compression) deferred to idle time, and a default `exclude_words` list of window titles it refuses to record: KeePass, 1Password, authenticator.exe, "Payment method", "Card information", "forget password".
- Lesson for Producer: a 3-second local glance with a similarity threshold is the common default; do heavy work when idle; and a small list of title/keyword strings is how these tools implement "never look at this". Windrecorder's exclude list is a good seed for the privacy guard's keyword set.
- Use as: (b) pattern.
- Caveats: both copyleft; ideas only. OpenRecall's file has two definitions of the same function and undefined variables in the live one, so treat it as a sketch.

### A5. PySceneDetect
- https://github.com/Breakthrough/PySceneDetect — 6.0k stars / BSD-3-Clause / Python + OpenCV / v0.7.4, 5 Dec 2026 — verified, API docs read.
- How it works (constructor defaults from the docs): `ContentDetector(threshold=27.0)` scores frame-to-frame change in HSV plus optional edges; `AdaptiveDetector(adaptive_threshold=3.0, window_width=2, min_content_val=15.0)` compares each score with a rolling average of neighbours, which stops fast motion counting as a cut; `ThresholdDetector(threshold=12.0)` finds fades to black by average pixel intensity; `HistogramDetector(threshold=0.2, bins=128)` compares luma histograms; `HashDetector(threshold=0.35, size=8, lowpass=2)` compares perceptual hashes.
- Lesson for Producer: gameplay changes on every frame, so a plain difference gate would always say "changed". The adaptive idea (change relative to the recent average) is what separates "the game is moving" from "the layout just changed", and it is what "watch more cleverly" needs. The fade detector is the black-screen check.
- Use as: (b) re-implement the two formulas on OBS thumbnails (about 20 lines with numpy), or (a) install it; the licence allows either.

### A6. YuNet in OpenCV (face present / away)
- https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet — MIT — verified.
- What it is: a small face detector that ships as an ONNX file and runs through `cv2.FaceDetectorYN` with no extra runtime.
- Facts from the page: detects faces from about 10x10 to 300x300 pixels; WIDER Face AP 0.88 / 0.87 / 0.75 (easy/medium/hard) in the eval table; int8 variants exist; a 2026 model accepts any input size. The page I read gave no timing; low single-digit milliseconds at 320 px on a desktop CPU is my estimate.
- Lesson for Producer: the best fit for away detection and for "is the face cam showing a person" (D, question 3). obs-detect (B) picked the same model for its face mode.
- Use as: (a) dependency (`opencv-python-headless` plus one small model file).
- Alternative: MediaPipe Face Detector (BlazeFace short-range, 128x128 input, 2.94 ms on a Pixel 6 CPU, default confidence 0.5; Google page verified). Heavier package, tuned for close selfie framing.

### A7. Windows built-in OCR through `winocr`, with RapidOCR as the second engine
- https://github.com/GitHub30/winocr — 26 stars / MIT — verified. Wraps `Windows.Media.Ocr`; returns lines and words with bounding rectangles; README benchmark: 1,000 images in 48 s on one core (about 48 ms each), 16 s on four cores. Needs the Windows OCR language pack (English is normally present).
- https://github.com/RapidAI/RapidOCR — 9.0k stars / Apache-2.0 / Python — verified. PaddleOCR models on ONNX Runtime (also OpenVINO and others), `pip install rapidocr onnxruntime`. No CPU timings on the page; a Hugging Face card claims 100–300 ms per image (unverified, image size unstated).
- Supporting evidence: Windrecorder and screenpipe both default to the Windows engine on Windows. OnnxTR's README benchmark (i7-14700K, seconds per page): Tesseract 0.38–0.44, OnnxTR 8-bit 0.15–0.28, docTR 0.45–1.0, EasyOCR 1.8, PaddleOCR default 8–10, Surya 13–27.
- Lesson for Producer: local OCR on a no-NVIDIA PC is practical at tens to a few hundred milliseconds per look. Windows OCR adds no download and no model in memory; RapidOCR is the better reader for small or stylised text. Avoid EasyOCR, Surya and full PaddleOCR on CPU.
- Use as: (a) dependencies. `winocr` pulls in the `winrt` packages; that is a new install on the owner's PC, so it is the owner's decision.
- Caveats: Microsoft says the newer Windows App SDK text recognition is better, but it targets NPU hardware, which this PC does not have.

### A8. Secret and PII pattern sets
- https://github.com/gitleaks/gitleaks — 32.3k stars / MIT / Go — verified. Rules in `config/gitleaks.toml`: `regex`, `keywords` (a cheap literal pre-filter before the regex runs), `entropy` on a chosen capture group, allowlists and stopwords. README says the project is feature complete.
- https://github.com/featurecreep-cron/secretscreen (via PyPI page) — MIT — verified on PyPI only. Pure Python, zero dependencies, vendors 222 gitleaks value formats, adds a key-name denylist (about 30 names) and optional entropy. Describes itself as "best-effort defense-in-depth, not a security boundary".
- https://github.com/Yelp/detect-secrets — 4.7k stars / Apache-2.0 / Python — verified. Plugins for AWS, Stripe, private keys, keyword detector, high-entropy strings (limits 4.5 base64, 3.0 hex).
- https://github.com/microsoft/presidio (now under data-privacy-stack) — 13.0k stars / MIT / Python — verified. Recognisers: credit card (pattern + checksum, 12–19 digits), crypto (Bitcoin), email, IBAN, IP, phone, URL, US SSN, US bank number (8–17 digits, pattern + context). Its image redactor is Tesseract → analyzer → filled boxes, labelled "beta and not production ready", needs the Tesseract binary and a large spaCy model.
- Lesson for Producer: take the rule shapes, not the frameworks. Keyword pre-filter then regex then checksum/entropy is cheap enough to run on every OCR result. Presidio's image redactor is too heavy and scored poorly in ScreenLeak's table; borrow its recogniser list.
- Use as: (a) `secretscreen` or a vendored copy of the gitleaks TOML (both MIT); (b) Presidio's entity list.
- Caveats: TruffleHog (30.4k stars, verified) is AGPL-3.0 and its verification step calls the provider with the found key, which Producer must never do. secrets-patterns-db (1.6k stars, 1,600+ regexes) has conflicting licence statements (CC BY-SA vs CC BY, plus AGPL-derived data); avoid.

### A9. DeltaVision and token0 (cutting vision-model cost)
- https://github.com/ddavidgao/deltavision — 0 stars / MIT / Python — verified. A no-model gate in front of a computer-use agent: pixel-diff ratio (`NEW_PAGE_DIFF_THRESHOLD` 0.75), perceptual-hash distance (`PHASH_DISTANCE_THRESHOLD` 20), anchor template match, plus an animation guard. On a small change it sends a 320x225 thumbnail plus up to 2 crops of the changed regions (about 400 tokens) instead of a full frame (about 1,600); it falls back to the full frame when crops would cost more, and forces a full frame every 5 deltas so the model re-anchors. Self-reported savings 40–77% on stable screens, 5–20% on scroll-heavy ones.
- https://github.com/Pritom14/token0 — 0 stars / Apache-2.0 / Python — verified. dHash on a 16x16 grayscale image, Hamming distance 12 for video frames; scene change when mean absolute difference at 160x120 exceeds 15.0; resize to the model's native size; PNG→JPEG at quality 85; send OCR text instead of the image only when it costs fewer tokens; route simple questions to a cheaper model; cache answers by perceptual hash.
- Lesson for Producer: both are tiny projects, so treat the numbers as theirs, but the mechanisms are exactly the cost levers the watcher lacks: thumbnail + crops around the widgets instead of the whole frame, a forced full look every N, an answer cache by hash, and cheap-model-first.
- Use as: (b) pattern.

### A10. Anthropic vision and caching docs (the cost arithmetic)
- https://platform.claude.com/docs/en/build-with-claude/vision and /prompt-caching — fetched.
- Facts: an image costs `ceil(width/28) × ceil(height/28)` tokens. Standard-tier models cap at 1,568 px long edge / 1,568 tokens; "Claude 4.7 and later" accept up to 2,576 px / 4,784 tokens, so a 1920x1080 frame is 2,691 tokens there and 1,560 on the standard tier. The docs say to downsample when the extra detail is not needed. Caching: prefix order is tools → system → messages; minimum 512 tokens on Haiku 5.5; reads cost 0.1× input; the page's price table (as summarised by the fetch tool; confirm on the pricing page) lists Haiku 5.5 at $0.10 per million input tokens.
- Worked sizes: 960x540 (today's `LOOK_WIDTH`) = 35 × 20 = 700 tokens; 640x360 = 299; 480x270 = 180; a 320x320 crop = 144.
- Lesson for Producer: the picture is already cheap; the bigger savings are fewer looks (gating) and smaller looks (640 wide for "what is on screen", crops for "is this widget covering something"). Image tokens are never cached between looks because each picture differs.

### A11. obs-detect and its descendant
- https://github.com/occ-ai/obs-detect (redirects to royshil/obs-detect) — 179 stars / GPL-2.0 / archived 18 Dec 2024 — verified.
- https://github.com/calocenrieti/obs-wolnamesblackedout — 1 star / GPL-2.0-or-later / v1.2.2 — verified (repo and OBS forum page).
- How they work: obs-detect is an OBS filter that runs EdgeYOLO (80 classes, three sizes), YuNet faces or any ONNX detector on a source, tracks boxes with SORT and masks them with blur, pixelate, solid colour or transparency; it can also write detections to a file for other tools. The descendant hides other players' names in Final Fantasy XIV: a custom YOLO detector finds name plates, PaddleOCR PP-OCRv5 mobile reads them, ByteTrack keeps the streamer's own name exempt, all through ONNX Runtime with DirectML. Author reports 50–60 FPS on an Intel 11400F with an NVIDIA card; "Radeon may work because DirectML is used" but untested.
- Lesson for Producer: the proven recipe for real-time on-stream masking is detector → tracker → solid mask inside OBS, and its authors chose ONNX Runtime + DirectML to reach AMD cards. For Producer's guard, masking can be simpler: the overlay is already the top layer, so a solid cover drawn by the overlay page needs no plugin.
- Use as: (d) reference. Caveats: GPL; obs-detect is archived; Microsoft now describes DirectML as in maintenance with new work going to Windows ML.

### A12. Frigate (staged detection)
- https://github.com/blakeblackshear/frigate — 39.1k stars / MIT — verified; motion docs read.
- How it works: "very low overhead motion detection to determine where to run object detection". Motion settings: per-pixel `threshold` 30 (1–255), `contour_area` 10 on the resized frame (10 high / 30 medium / 50 low sensitivity), `lightning_threshold` 0.8: when more than that share of the picture changes at once it is treated as a lighting change and recalibrated rather than as motion. Motion masks exclude regions that always move (timestamps).
- Lesson for Producer: cheap gate first, expensive detector only on the regions that changed, masks for regions that always change (the game viewport, the chat box, a ticker), and a rule for "everything changed at once" (a scene switch: look once after it settles, do not treat it as many events).
- Use as: (b) pattern.

### A13. smartcrop.js and SmartOverlays (is this spot important?)
- https://github.com/jwagner/smartcrop.js — 13.0k stars / MIT — verified. Scores every pixel from edges (Laplacian), skin tone and saturation, lets the caller add weighted "boost" rectangles (for example detected faces), then slides a window to find the best-scoring crop. The author calls it "fairly dumb image processing", which is why it is fast.
- SmartOverlays (WACV 2020 paper, ilab-ar.github.io/SmartOverlays; code availability unverified): places labels on video using an object detector plus a saliency model plus Voronoi partitioning, with a temporal-coherence term so labels do not jitter. Patents found by the same search describe masking out text, faces and people, then searching the remaining mask for the largest empty rectangle.
- Lesson for Producer: nobody ships "is this stream widget covering something important" as a tool. The reusable recipe is an importance map (edges + faces + text boxes + known interface regions) and a score per candidate rectangle, with a stickiness term. See D, question 6.
- Use as: (b) pattern.

### A14. Streamer-side hiding tools (what streamers actually use)
- https://github.com/johnpapa/vscode-cloak — 119 stars / MIT — verified. Hides `.env` values in VS Code by setting their text colour to fully transparent; toggle commands.
- https://github.com/AidanSpeakss/streamer-mode-for-firefox — 29 stars / AGPL-3.0 — verified. User lists strings or regexes; the extension replaces them on pages "even while and before loading". Known leaks it documents: the tab title during load, the URL bar, and viewers inferring text from what changes.
- https://github.com/Reloxe/Secret-Blur — 1 star / licence not shown — verified. Blurs emails and IPs, observer for dynamic pages, runs at `document_start`, works in iframes and shadow DOM.
- https://github.com/Susko3/obs-hide-desktop-icons-while-streaming — 15 stars / GPL-2.0 — verified. Hides desktop icons when streaming starts, optionally only while a display capture is visible.
- https://github.com/FiniteSingularity/obs-composite-blur — 713 stars / GPL-2.0 — verified. Blur/pixelate filter with crop, rectangle, circle, source or image masks.
- Lesson for Producer: the dependable protections are at the source (the app hides the value) and are solid, not blurred; an OBS forum thread makes the point that blur can be reversed. A camera-side guard like Producer's is the backstop, so its messages should also teach the source-side fix ("turn on streamer mode in X"). Producer could offer a pre-stream checklist item: "are your browser/VS Code hiding tools on?"
- Use as: (c) tools the owner could run alongside; (d) reference.

---

## B. Also worth knowing

Change detection and hashing
- imagehash — https://github.com/JohannesBuchner/imagehash — 3.9k / BSD-2 — verified. aHash, pHash, dHash, wHash, colorhash, crop-resistant; `hash1 - hash2` is the Hamming distance. Usable as a dependency; dHash is also a few lines of numpy.
- FFmpeg `blackdetect` / `freezedetect` / `mpdecimate` — official filter docs (the page was too large to reach those sections). From FFmpeg source via search: blackdetect minimum duration default 2 s; freezedetect noise default 0.001 (about −60 dB), computed as mean absolute difference between frames. Pixel-black threshold 0.10, picture ratio 0.98 and freeze duration 2 s are from my memory, unverified.
- obs-framebridge — https://github.com/heiner-palmen/obs-framebridge — 5 stars / MIT / C++ + Lua, OBS 32+ — verified. Copies each rendered frame to a CPU buffer and exposes `framebuffer_avg_color`, `framebuffer_region_matches_color`, `framebuffer_compare_region` (mean absolute error against a reference image); the example script polls every 250 ms. Shows that region-average-colour probes are enough for many scene rules.
- PixelMatchSwitcher — https://github.com/HoneyHazard/PixelMatchSwitcher — 83 stars / no licence shown — verified. Needs a custom OBS fork; users report crashes. Rejected in practice; the idea (count matching pixels against a masked template) is in Advanced Scene Switcher.
- claude-real-video — https://github.com/HUANGCHIHHUNGLeo/claude-real-video (via article; repo not opened, unverified). Picks frames by scene change with a guaranteed minimum rate, dedups against a sliding window of recent keepers (so A-B-A cuts are not resent), and can pack nine frames into one contact-sheet image.

OCR
- Tesseract — 78.2k / Apache-2.0 — verified. Needs a separate Windows installer; wants about 35 px per character (obs-ocr README); weak on game fonts.
- oneocr — https://pypi.org/project/oneocr/ (repo AuroraWright/oneocr) and https://github.com/b1tg/win11-oneocr (123 stars, no licence) — verified. Calls the Snipping Tool's `oneocr.dll`; returns word boxes with confidence. Requires copying three Microsoft files out of the Snipping Tool package. Rejected for shipping (redistribution rights unclear, unsupported); fine to know it exists.
- OnnxTR — https://github.com/felixdittrich92/OnnxTR — 205 / Apache-2.0 — verified. docTR on ONNX Runtime, 8-bit models, benchmark table quoted in A7.
- docTR — 6.5k / Apache-2.0; EasyOCR — 30.3k / Apache-2.0, last release 1.7.2 (Sept 2024); PaddleOCR — 95.2k / Apache-2.0, v3.7.0 (June 2026), PP-OCRv6 tiny tier 1.5M parameters; Surya — 21.7k, code Apache-2.0 but weights under a restricted licence, 689M parameters. All verified. All heavier than needed here.
- obs-ocr — https://github.com/royshil/obs-ocr — 89 stars / GPL-2.0 / "not under active development" — verified. Tesseract inside OBS every X ms, with binarisation options and "semantic smoothing" (averaging several reads); the smoothing idea is worth copying: require the same text on two reads before acting.
- Florence-2 — https://huggingface.co/microsoft/Florence-2-base — MIT, 0.23B parameters, tasks `<OCR>`, `<OCR_WITH_REGION>`, `<OD>`, captions — verified. CPU figures found: 1–3 s for a detailed caption on a modern Xeon/Ryzen (vendor doc), about 2.5 s per sample for an ONNX fine-tune on CPU (model card).

Privacy / redaction
- ScreenSafe — https://github.com/xersbtt/ScreenSafe — 1 star / MIT — verified. Redacts recordings after the fact. Two ideas: a **watchlist** of the user's own exact strings, and **anchors** (blur whatever sits next to a label such as "Email:"); plus "adaptive sampling" that scans more often when motion is detected.
- AutoRedact — https://github.com/karant-dev/AutoRedact — 83 stars / GPL-3.0 — verified. Tesseract.js word boxes → regexes for emails, IPs, cards, Stripe/GitHub/AWS keys; block-words and allowlist options.
- pastewatch — https://github.com/ppiankov/pastewatch — 6 stars / MIT / Swift — verified. 30+ deterministic pattern types with severities (cloud keys, JWTs, DB URLs, webhooks, Luhn-checked cards). Useful list of categories.
- StreamBlur — Chrome Web Store, 14 users, closed source — verified listing only. Not usable as a reference.
- WoLNamesBlackedOut, NSFW plugin (https://github.com/Serfetto/NsfwPlugin, details not stated on its forum page), Offleak (Devpost page returned 403; unverified): niche on-stream maskers.
- NudeNet — https://github.com/notAI-tech/NudeNet — page required sign-in; unverified. Mentioned only because a platform-rules guard (nudity on screen) is the same pipeline with a different detector.

Presence
- obs-face-tracker — https://github.com/norihiro/obs-face-tracker — 494 stars / GPL-2.0 — verified. dlib HOG or CNN detector run "periodically", dlib tracking in between; README admits it "consumes a lot of CPU" and jitters. Lesson: detect rarely, track or hold state in between.
- obs-face-detection-demo — https://github.com/andreykaipov/obs-face-detection-demo — 0 stars / no licence / Go — verified. The exact BRB-when-I-leave idea, as a demo with a cascade classifier.
- FaceFlow — https://github.com/oogutierrez/faceflow — 1 star / MIT — verified. Browser page, pose model, switches between two OBS scenes over WebSocket with an adjustable "switch delay".
- opencv_face_detection_screen_lock (0 stars, Haar), facelock, lock-workstation-ai (default: away after 5 s without a face) — found by search; only the first opened.
- aw-watcher-afk — https://github.com/ActivityWatch/aw-watcher-afk — 82 stars / MPL-2.0 — verified (parent project ActivityWatch 20.3k). AFK means no keyboard or mouse input for 3 minutes by default. A second, camera-free away signal.
- InsightFace — 30.5k, code MIT but models "non-commercial research purposes only" — verified. Do not use its models.
- Ultralytics YOLO — 64.7k / AGPL-3.0 or paid licence — verified. YOLO26n: 5.49 ms on 8 EPYC cores via ONNX Runtime, 40.9 mAP. The AGPL makes it a poor fit for a public non-copyleft repo; obs-detect's EdgeYOLO or OpenCV-zoo models avoid the issue.

Scene and game-state recognition
- obs-screen-recognition — https://github.com/isaac-jordan/obs-screen-recognition — 32 stars / MIT / Python — verified. Feature matching against a folder of reference images inside a mask, settings `num_features_to_detect` and `num_good_matches_required`, a debug window showing the masked view, and a logged "suggested OBS source delay" (about 150 ms) so the scene switch lands in time.
- EZClips — https://github.com/corp14x3/EZClips — 0 stars / Apache-2.0 / Python — verified. Kill-feed template matching: threshold 0.55 ("below 0.50 false positives, above 0.70 misses"), optional Canny edges (150/250), a red-pixel count to tell own kills from team-mates', region limited to the top-right 17% × 18% of the frame, one check every 2 s, 2 s cooldown, kills within 7 s merged, 4 s before and after.
- Apple MobileCLIP — https://github.com/apple/ml-mobileclip — 1.7k stars, code MIT, weights under Apple's research model terms — verified. MobileCLIP2-S0: 11.4M-parameter image encoder, 71.5% ImageNet zero-shot, 1.5 ms image latency on Apple hardware; available through open_clip (https://github.com/mlfoundations/open_clip, 14.3k stars, verified). A community ONNX/int8 export exists on Hugging Face (unverified). CPU timing on the owner's PC unknown.
- OmniParser — https://github.com/microsoft/OmniParser — 25.7k stars — verified. Detects clickable interface elements (YOLOv9-based `icon_detect_v3`, MIT since July 2026 per README; older detectors AGPL) and captions them with a Florence-based model. No CPU latency published. Too heavy to run beside a game; useful only as an offline tool.
- UI-TARS-desktop — 39.6k / Apache-2.0 / archived — verified. Reference only.

Local vision-language models and runtimes
- llama.cpp multimodal docs — verified. Supported small vision models with ready GGUF files: SmolVLM 256M/500M, SmolVLM2 256M/500M/2.2B, Qwen2.5-VL 3B, InternVL3 1B/2B, Gemma 3 4B, Gemma 4 E2B/E4B, Moondream2. `llama-server -hf <repo>`; the image projector is put on the GPU by default, `--no-mmproj-offload` keeps it on CPU.
- Lemonade — https://github.com/lemonade-sdk/lemonade — 6.6k / Apache-2.0 — verified. AMD-backed local server with a Windows .msi, OpenAI-compatible API on localhost:13305, llama.cpp with Vulkan for any AMD GPU and ROCm for RDNA3/RDNA4 (the page lists the RX 9070 XT). The page names no vision-input models.
- Ollama — 192k / MIT — verified (README silent on AMD). Search results conflict on RDNA4 under Windows: Vulkan by default in some guides, ROCm "broken since a February 2026 driver" in another. Treat as unsettled.
- Moondream — https://github.com/vikhyat/moondream — 10.2k / Apache-2.0 — verified. 2B and 0.5B models; caption, question answering, detection.
- MiniCPM-V — 27.7k / Apache-2.0 — verified. Current models are large (35B with 3B active); a 1B variant exists.
- SmolVLM2 (Hugging Face blog, verified): 256M/500M/2.2B; no CPU speed published.

Capture (for completeness; the owner's rule is OBS output only)
- DXcam — https://github.com/ra1nty/DXcam — 810 / MIT — verified. Desktop Duplication, 240 FPS, region capture, `new_frame_only`.
- windows-capture — https://github.com/NiiightmareXD/windows-capture — 540 / MIT / Rust with Python bindings, v2.0.1 — verified. Windows Graphics Capture, "updates frames only when required".
- Both look at a monitor or window, which Producer's rules forbid. Not recommended.

OBS helpers
- obs-move-transition — 956 / GPL-2.0 — verified (README did not describe Move Value). exeldro/obs-lua (disable-source hotkeys), push-to-enable-source, MapHide (cover a region while a key is held): found by search, not opened; these are the "panic button" patterns streamers use.
- rembg — https://github.com/danielgatis/rembg — 26.5k / MIT — verified. U2Net-family saliency/foreground masks on ONNX Runtime; `silueta` is 43 MB. A possible importance-map source, heavier than needed.

---

## C. Looked at and rejected

- Microsoft Presidio image redactor (as a dependency) — needs Tesseract binary + large spaCy model, "beta", weak on screen text in ScreenLeak's table. Keep only its entity list.
- TruffleHog — AGPL-3.0, and it verifies secrets by calling the provider.
- secrets-patterns-db — conflicting licence statements.
- oneocr / win11-oneocr — depends on Microsoft files copied out of Snipping Tool.
- PixelMatchSwitcher — custom OBS fork, unstable.
- obs-detect, obs-ocr, obs-face-tracker, obs-composite-blur, Advanced Scene Switcher, Windrecorder, OpenRecall, AutoRedact, streamer-mode-for-firefox as code sources — GPL/AGPL; ideas only.
- screenpipe as a code source — not open source (commercial licence).
- Surya, EasyOCR, full PaddleOCR — too slow on CPU by OnnxTR's table.
- InsightFace models — non-commercial only. Ultralytics YOLO — AGPL.
- DXcam, windows-capture, mss — capture a monitor or window; against the owner's rule.
- OmniParser, UI-TARS — too heavy beside a game; no CPU figures.
- StreamBlur — closed source, 14 users.
- Haar cascades (used by Advanced Scene Switcher and the BRB demo) — superseded by YuNet.
- gh.r-mj.com (mirror of a "familiar" issue on dHash sampling) — host not reachable from this session; not read.
- Dedicated open-source "black/frozen stream alert" tool — searched twice, none found; OBS forum threads asking for one are unanswered. This has to be built.
- Open-source victory/defeat screen detector — none found; Streamlabs' is closed.

---

## D. Cross-cutting findings

### Techniques several projects agree on
1. **Gate with a cheap perceptual difference, never equality.** OpenRecall (SSIM ≥ 0.9 = same), Windrecorder (0.7), screenpipe (histogram, 0.02), token0 (dHash distance 12; mean absolute difference 15 at 160x120), DeltaVision (pHash 20, diff ratio 0.75), PySceneDetect (27 / adaptive 3.0), Frigate (pixel threshold 30, contour area 10).
2. **Always keep a forced look.** screenpipe every 10 s, DeltaVision a full frame every 5 deltas, claude-real-video a minimum frame rate.
3. **Work on a small copy and on regions.** Advanced Scene Switcher, EZClips, FrameBridge, Frigate and obs-screen-recognition all restrict checks to a rectangle or a mask and say that is where the cost goes.
4. **Require persistence before acting.** Black for 2 s (FFmpeg), kills with cooldown (EZClips), "switch delay" (FaceFlow), semantic smoothing (obs-ocr), duration on every Advanced Scene Switcher condition.
5. **Cache by image hash.** screenpipe's OCR cache, token0's answer cache.
6. **Use the platform's own OCR on Windows.** screenpipe and Windrecorder both default to it.
7. **Mask with solid colour.** Blur is the default look but is not safe redaction.
8. **Prefer the event to the picture.** screenpipe moved from timed capture to OS events; for Producer the equivalents are OBS scene-change, source-active and stream-state events and Dota's game state.

### Pitfalls to avoid
- Byte-equality change checks (today's watcher).
- Treating moving gameplay as "something changed" (use the adaptive measure, or compare only the interface regions).
- Looking mid-transition: wait until two consecutive glances agree before a paid look.
- Haar-cascade faces; dlib detection every frame (obs-face-tracker's CPU complaint).
- Sources that are not rendered may return nothing (Advanced Scene Switcher wiki); a screenshot of a hidden source is not proof it is broken.
- Regex-only secret detection on OCR text: OCR confuses 0/O, 1/l/I and breaks long strings across lines; match with tolerance and on prefixes.
- Tab titles, URL bars and notifications leak even when page content is hidden (streamer-mode-for-firefox's own list).
- Detector false positives on clean screens (ScreenLeak's 6.4 boxes per clean screen): an automatic cover that fires wrongly on stream is its own failure, so high-confidence hits and fuzzy hits need different actions.

### Open question 1 — a local, no-NVIDIA privacy guard, and when to call Claude

Staged design. CPU costs are estimates for the Ryzen 9700X unless a source is named.

Stage 0, free, no pixels: **risk level from OBS state.** On each scene or source change read the program scene's items and input kinds. A scene with only a game capture and camera is low risk; any display capture, window capture or browser source is high risk. OBS's own settings for a window capture include the window title it is bound to, so a keyword list (Windrecorder's: password managers, "Payment method", "Card information"; plus Robinhood, bank names, "API keys", "Producer") can be checked with no screenshot. On low-risk scenes run stages 1–3 rarely (for example every 30 s); on high-risk scenes every glance.

Stage 1, under 1 ms: **Producer's own canary.** Producer owns the control panel page, so give it a fixed, unmistakable marker (for example a thin strip of a set colour sequence along the top edge, or a small fixed pattern in a corner) and look for it in every thumbnail with a colour-run check or `cv2.matchTemplate`. This turns "the control panel is on stream" from a reading problem into an exact match. Act on the first hit. (Inference; no project found does this, but it is the same idea as a watermark.)

Stage 2, about 1–3 ms per glance: **change gate by tiles.** 320x180 grayscale thumbnail from OBS, split into a grid (for example 8x6); mean absolute difference per tile against the last glance. Only tiles that changed and then held still for one more glance go on to OCR. (Frigate/DeltaVision pattern.)

Stage 3, about 50–300 ms, only on changed-and-settled tiles on a risky scene: **local OCR.** Fetch a full-resolution screenshot once (OCR needs it; 960 wide is too small for body text), crop to the changed tiles, run Windows OCR via `winocr` (about 48 ms per image on one core by its README), with RapidOCR on ONNX Runtime CPU as the second engine for text Windows OCR returns with low confidence or not at all. Cache results by tile hash.

Stage 4, under 1 ms: **pattern engine on the OCR words and their boxes.**
- Own secrets: Producer can read its own `.env`. Keep, in memory only, the first and last 6 characters of each key and compare OCR words against them with a small edit distance. Highest confidence, zero false positives in practice. Never log the matched text.
- Key formats: vendored gitleaks rules through `secretscreen` (222 formats) with the keyword pre-filter; private-key headers; `user:pass@host` URLs.
- Money and accounts: Luhn-checked 13–19 digit runs; "anchors" (ScreenSafe's idea): a currency amount within the same line or the next line of words such as "Buying power", "Account value", "Portfolio", "Available", "Balance", "Routing", "Account number"; any amount at all when the window/source title says Robinhood or a bank.
- Personal details: email, phone, street-address shapes, IPv4 (Presidio's list), against an allowlist the owner controls (his public channel email is fine).
- Page type: several of "Password", "Sign in", "Two-factor", "Security", "Billing", "API keys", "Secret key" on one screen marks an account page even with no value matched.

Stage 5, the action, by autonomy level: private warning in the panel always; for canary and own-key hits optionally an immediate solid cover drawn by the overlay page over the matched rectangle or the whole frame (the overlay is the top layer, so this is one message to a page Producer already controls), or a switch to BRB. For fuzzy hits, warn after two consecutive reads agree; do not cover automatically.

Stage 6, **when to escalate to Claude:** only for the ambiguous middle, and only with matched boxes blacked out first. Cases: OCR found page-type words but no value; a large text-dense region appeared on a risky scene and OCR confidence was low; the owner asked for a pre-stream check. Send a 640-wide frame (299 tokens) with a yes/no structured tool ("account_or_settings_page", "private_message_visible", "none") to Haiku, at most once per distinct tile hash. Never escalate a frame where the money rules fired: that frame must not leave the PC at all, and the same gate must sit in front of the existing watcher and designer looks.

Expected cost: stages 0–2 on every glance are a few milliseconds every 1–2 s (well under 1% of one core); OCR runs only when text regions change on a risky scene, typically a few times a minute during screen share and almost never during a game. Claude cost for the guard should be a few calls per stream.

Optional later stage: ScreenLeak's 43 MB text model on ONNX Runtime CPU (0.76 ms reported) as a second opinion on OCR text, if its model licence is clarified.

Honest limits: a guard that samples every 1–2 s cannot stop a key that is on screen for half a second, and OCR misses small or low-contrast text. It is a backstop. Source-side hiding (A14) remains the real protection.

### Open question 2 — cheapest dependable broken-picture detectors

Use OBS's own data first, then tiny per-source thumbnails (64–160 px wide, `GetSourceScreenshot` on the input itself), then the program picture.

- **Black screen:** on a 160x90 grayscale thumbnail, at least 98% of pixels below about 10% brightness, or mean below 16/255 with standard deviation below 4, for 2 s (FFmpeg's blackdetect logic; its 2 s default verified, the two ratios from memory). Run it on the program output and on the main capture source separately so the message can say which one is black. Skip while a scene the owner marked as intentionally dark is live.
- **Game capture not hooked:** the source reports 0x0 (Advanced Scene Switcher's "has no output"; OBS forum reports). Read the size from the scene item transform or from a failed/empty source screenshot. Costs nothing.
- **Frozen game capture:** mean absolute difference between two thumbnails of the game source about 1 s apart below 0.001 of full scale, sustained 2–5 s (FFmpeg freezedetect's measure; noise default verified). A paused game or a menu also looks frozen, so only raise it while Dota's game state says a match is running, or while the audio from the game is still active.
- **Missing or frozen face cam:** (a) the camera input is absent from the scene, disabled, or `videoActive` false when the scene's saved layout expects it; (b) its thumbnail is black; (c) its thumbnail is bit-for-bit unchanged across several seconds. A real camera always has sensor noise, so exact stillness is a strong frozen-driver signal; (d) optionally no face for a long time (that is away detection, a different message).
- **Overlay not visible:** (a) heartbeat: the overlay page already talks to Producer's server; no heartbeat means the browser source is not loaded; (b) OBS: the browser source is missing from the current scene, disabled, or not `videoActive`; (c) by sight: Producer knows each widget's measured rectangle, so compare that region of the program thumbnail with the expected look (template match), or draw a 2x2-pixel marker of a known colour in a corner of the overlay and check for it. Combination (a)+(b) catches nearly everything without a picture; (c) catches "covered by another source" and "wrong size".
- **Stream health:** `GetStats` and `GetStreamStatus` deltas (skipped frames, congestion, reconnecting) every few seconds. No vision.

All of these are local and free; none needs Claude.

### Open question 3 — best local away-from-camera method on CPU

YuNet through OpenCV on a 320-pixel-wide thumbnail of the **camera source taken from OBS**, once every 2 s. State machine: "away" after no face for 20–30 s; "back" after two consecutive detections; minimum 60 s between switches. Strengthen with two free signals so a turned head or a bent-down moment does not trigger BRB: microphone level (already measured) and Windows keyboard/mouse idle time (ActivityWatch treats 3 minutes without input as away). Offer BRB only when there is no face and no speech and no input. If profile or looking-down misses are a problem, add a person detector as a second vote (an EdgeYOLO or OpenCV-zoo person model on ONNX Runtime CPU; not Ultralytics because of AGPL). Expected cost: a few milliseconds every 2 s.

One decision for the owner: when the current scene has no face cam, the camera thumbnail is not part of what viewers see. Reading it stays inside OBS but stretches "only looks at OBS's output". The strict version is to detect away only while the camera is in the live scene.

### Open question 4 — is a small local vision-language model practical here today?

Technically yes, practically not as an always-on watcher.
- It runs: llama.cpp supports SmolVLM/SmolVLM2, Moondream2, InternVL3 1B/2B, Qwen2.5-VL 3B and Gemma small models; Lemonade gives a Windows installer with Vulkan and ROCm back ends and names the RX 9070 XT; an OpenAI-style local API makes integration simple.
- On the GPU: the card is busy with Dota and the stream encoder. I found no measurements of a vision model sharing an AMD card with a game. Reports found: llama.cpp issues about image input misbehaving on the Vulkan build, and conflicting accounts of ROCm on RDNA4 under Windows in 2026. Expect frame-time spikes and memory pressure. Not recommended during a stream.
- On the CPU: the only figures found are 1–3 s per caption for Florence-2 base on a modern Ryzen/Xeon and about 2.5 s for an ONNX Florence fine-tune; no CPU numbers were published for SmolVLM. The CPU is also running the game, OBS and speech-to-text.
- Value: a 256M–2B model is much weaker than Haiku at reading a busy stream layout, while a Haiku look at 640 px is about 300 image tokens.
- Recommendation: do not build the watcher on a local VLM. Use classic checks + OCR locally and Haiku for judgement. If an offline fallback is wanted later, the least risky test is `llama-server` or Lemonade, CPU-only, with SmolVLM2-500M or Moondream 0.5B, used for one-off checks (pre-stream checklist) rather than continuous watching, and measured on the owner's PC first.
- Better middle ground: an image-embedding model (MobileCLIP2-S0 class, about 11M parameters) for "which state is this": save embeddings of frames the owner or Claude has already labelled ("Dota match", "Dota post-game", "charts", "BRB") and classify new frames by nearest match. It learns from the owner's own stream, needs no prompt, and should run in tens of milliseconds on CPU (estimate; weights are under Apple's research terms, so check before shipping, or use an open_clip model with a permissive licence).

### Open question 5 — adaptive sampling schedules

Observed in the projects: 3 s base interval (OpenRecall, Windrecorder); skip when similar; skip when the user is inactive; pause after the screen has been still for a while (Windrecorder); forced capture every 10 s (screenpipe) or every 5th step (DeltaVision); event-driven capture replacing timers (screenpipe); 2 s checks with a 2 s cooldown for game events (EZClips); 250 ms for single-region colour probes (FrameBridge). I found no project that publishes a tested back-off curve; the schedule below is a synthesis.

Two loops:
- **Glance loop (local, free):** every 1 s while live on a high-risk scene, 2 s otherwise, 10 s when not live. One 320-wide OBS thumbnail; computes the black/frozen checks, canary check, tile differences and an adaptive change score (change relative to the average of the last few glances).
- **Look loop (Claude):** a look is allowed when (a) an event fired (OBS scene change, widget added/moved/resized, stream started, Dota state changed) and the picture has settled (two consecutive glances agree), or (b) the layout-level change score crossed its threshold and settled, or (c) the heartbeat expired. Minimum 8 s between looks. Heartbeat backs off 15 → 30 → 60 → 120 → 300 s while looks keep returning "no change needed", and resets to 15 s on any event. Not live and not recording: no looks unless asked. Verdicts cached by perceptual hash of the layout regions so a scene seen before is free.
- Measure layout change on the interface regions and widget surroundings, not the whole frame, so game motion does not count.
- Send less per look: 640-wide frame for the one-line note; for overlap questions, a thumbnail plus crops around each movable widget.

### Open question 6 — how tools decide a widget is covering something important

No tool found does this for stream overlays. The parts that exist: smartcrop scores importance from edges, skin tone and saturation and accepts boosted rectangles for faces; SmartOverlays combines detector boxes, a saliency map and a stability term; the patents mask text, faces and people and look for the largest empty rectangle; Advanced Scene Switcher exposes scene item transforms as conditions.

Recipe for Producer, mostly without a model:
1. **Known rectangles first.** Producer measures every widget; OBS gives the face cam's rectangle. Overlap between a widget and the face cam is rectangle arithmetic.
2. **Learned interface regions per scene/game.** Minimap, ability bar, scoreboard and chart areas are fixed for a given game and resolution. Ask Claude once per scene/game (and after a resolution change) to return those boxes with a structured tool, store them in the layout memory, and reuse them forever. This replaces most continuous looks.
3. **See what is underneath.** Screenshot the scene's sources without the overlay (the game source or camera source directly) to get the picture under each widget.
4. **Importance map on that underlay:** known regions (weight high), YuNet face boxes, OCR text boxes, and edge density (Laplacian) for everything else.
5. **Score and decide:** the share of a widget's rectangle that sits on important pixels. Move only when the score stays above a threshold for several glances, choose the slot with the lowest score among the six, and keep the existing cooldown and hands-off timers (the stability term).
6. **Claude only for the unclear cases**, with crops rather than the full frame.

### Feature ideas not yet in the plan
- A visible-to-Producer **canary marker** on the control panel and a tiny **overlay marker**, making two planned checks exact and free.
- A **pre-send privacy gate** in front of every picture sent to Claude (watcher, requests, designer checks), not only a stream-side warning.
- **Own-secret matching**: compare on-screen text with the first/last characters of the keys in `.env`.
- **Per-source health thumbnails** so alerts name the broken source ("game capture is black", "camera is frozen").
- **Layout memory by sight**: interface regions per game learned once, then reused.
- **State recognition from the owner's own labelled frames** (embedding nearest-match), which learns without prompts.
- **Verdict cache by image hash** and a "seen this before" shortcut.
- **A rules page modelled on Advanced Scene Switcher's conditions** (region, interval, duration, action) so the owner can see and switch off each automatic check.
- **Pre-stream checklist items for source-side hiding** (VS Code Cloak, browser streamer mode, desktop icons hidden, notifications off).
- **A platform-rules check** (nudity or other banned content on a shared screen) using the same staged pipeline, if the owner wants it.
- **Contact-sheet looks** (several moments tiled into one image) for the end-of-stream recap, so "what the watcher saw" costs one call.
- **Measure, then tune:** log each glance's scores and each look's outcome for a few streams; set thresholds from the owner's own data rather than from the defaults above.

### Decisions this raises for the owner
- Installing `opencv-python-headless`, `winocr` (and its `winrt` packages) and optionally `rapidocr` + `onnxruntime`: new installs.
- Reading the camera source when it is not in the live scene; reading OBS's window-capture titles.
- Whether an automatic cover may ever fire without asking (suggested: only for the canary and own-key hits).
- Sending masked frames to Claude for the ambiguous privacy cases: a new kind of data use.
