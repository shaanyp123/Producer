# 05 — Memory, personalisation, learning from the user, routine mining, graduated autonomy

Researched 30 Dec 2026. About 75 projects/papers considered. "Verified" means I opened the repo or doc page in this session. GitHub pages did not render language breakdowns or last-commit dates, so language is taken from the README and "last activity" is marked "not shown" unless a date appeared. Star counts are as displayed (rounded by GitHub). Anything I could not open is marked unverified. Where I give a recommendation that is my own inference rather than something a project does, I say so.

What Producer has today (read from `producer/memory.py`, `learner.py`, `autonomy.py`): a single JSON file of up to 300 typed one-line items (word / correction / taste / habit / person / fact) with a source string and `suggested|active` status; regex refusal of secrets and permission-like statements; exact-text dedup; newest 60 items / 4,000 chars put in the request's `<learned>` block; a per-stream "reflection" call (Sonnet, structured output, max 8 findings) over a 300-entry journal of the streamer's own requests; stream-time habit computed locally with medians; autonomy levels off/suggest/tell/silent with "3 accepts in a row -> offer to raise to tell". There is no evidence count, no use/harm tracking, no supersession, no decay, no demotion on undo, and learned mishearings are only passed to Whisper as `initial_prompt` text (no deterministic replacement).

---

## A. Top picks

### A1. Mastra Observational Memory — https://mastra.ai/docs/memory/observational-memory (repo https://github.com/mastra-ai/mastra — 30.4k stars / Apache-2.0 core, `ee/` dirs enterprise-licensed / TypeScript / verified)
- What: a memory design with no vector database: an Observer model turns old messages into a dated, prioritised text log; a Reflector model rewrites the log when it grows.
- How: observation triggers at 30,000 unobserved message tokens (prepared in the background every ~6,000); reflection triggers when the log passes 40,000 tokens. Log format is `Date:` headers with bullets carrying a priority marker and `HH:MM` time. The log is append-only between reflections, so it sits in a stable prompt prefix: they report 97–99% prompt-cache hit rates. Their research page reports LongMemEval-S 84.23% with gpt-4o and 94.87% with gpt-5-mini, against Zep 71.2%, Supermemory 81.6%, Mastra's own RAG 80.05%, and full-context 60.2% (all gpt-4o; vendor-reported).
- Lesson for Producer: (1) a compact always-in-context text memory beats retrieval at this scale; (2) keep the learned block byte-stable inside a session so it can be cached (Producer's `for_prompt` sorts newest-first, so every new item reshuffles the block); (3) a second "reflector" pass that merges and condenses is the way to keep a small memory from filling up, instead of the current hard "Memory is full" error at 300.
- Use as: (b) pattern.
- Caveats: TypeScript; the docs themselves warn of "fact drift" (wording is lost on each rewrite) — the ACE paper calls the same thing "context collapse" (A5), so rewrite item-by-item, never the whole file.

### A2. Hermes Agent memory — https://github.com/NousResearch/hermes-agent (278k stars / MIT / Python / verified; docs https://hermesagent.com/docs/user-guide/features/memory)
- What: a personal agent whose built-in memory is two tiny files, `MEMORY.md` (2,200 chars) and `USER.md` (1,375 chars), plus FTS5 search over all past sessions.
- How: the agent has add / patch / remove actions only (a whole-entry `replace` was removed because it wiped facts). Memory is loaded once at session start as a frozen snapshot ("preserves the prefix cache"); writes land on disk at once but appear in the prompt next session. Over-limit writes are rejected with an error asking the agent to consolidate; exact duplicates are rejected. Every entry is scanned before acceptance for prompt injection, credential exfiltration, SSH backdoors and invisible Unicode. `memory.write_approval` can stage writes for human review. Session history lives separately in SQLite FTS5 and costs nothing per prompt.
- Lesson: the most-used open agent of 2026 runs on about 1,300 tokens of curated memory and keyword search. Adopt: frozen per-session snapshot; hard budget with forced consolidation; invisible-Unicode and injection scan on every write; "small curated memory + searchable raw log" split (Producer's journal could be FTS-searchable for "why did you do that").
- Use as: (b) pattern. Caveats: none (MIT), but it is an agent framework, not a library.

### A3. Claude memory tool + Claude Code auto memory — https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool and https://code.claude.com/docs/en/memory (verified)
- What: Anthropic's own client-side memory design. The API tool (`{"type": "memory_20250818", "name": "memory"}`, no beta header, all current models incl. Haiku 5.5) lets Claude view/create/str_replace/insert/delete/rename files under `/memories`; your code executes each operation. Python SDK ships `BetaLocalFilesystemMemoryTool` and `BetaAbstractMemoryTool` to subclass.
- How: Claude Code's auto memory keeps a `MEMORY.md` index (one line per memory; only the first 200 lines or 25 KB are loaded at start) and one topic file per memory read on demand; files are plain Markdown the user edits. Docs list the handler's duties: path-traversal checks, size caps, expiry of files not accessed for a long time, and stripping sensitive data before writing.
- Lesson: "index always loaded, detail on demand" is the vendor-recommended shape. For Producer this argues for keeping one-line items in the prompt and moving long evidence (the journal lines behind an item) out of the prompt into a detail record shown in the panel and fetched only for "why did you do that". I would not hand Producer's brain the raw memory tool: writes should stay behind Producer's own gate (see D5).
- Use as: (b) pattern; (a) only if a later feature needs free-form notes. Caveats: the tool auto-adds a system prompt telling Claude to view memory first on every request, which adds a tool round-trip — wrong for sub-second voice commands.

### A4. Graphiti (Zep) — https://github.com/getzep/graphiti (34.1k stars / Apache-2.0 / Python / verified; prompt file read: `graphiti_core/prompts/dedupe_edges.py`)
- What: temporal knowledge graph for agent memory.
- How: every fact (edge) has `valid_at`/`invalid_at` (real-world) and `created_at`/`expired_at` (ingestion). On a new fact an LLM gets similar existing facts and returns `duplicate_facts` and `contradicted_facts`; contradicted facts are not deleted, their `invalid_at` is set. The prompt rules are the valuable part: "Only mark a fact as contradicted when the NEW FACT and the existing fact cannot both be true"; "Do NOT infer contradiction from recency alone"; "NEVER mark facts as duplicates if they have key differences, particularly around numeric values, dates, or key qualifiers." Every fact links back to the source "episode".
- Lesson: adopt supersession instead of overwrite/delete — add `superseded_by` and `ended` to memory items so "you used to prefer top-right, since 12 Dec bottom-left" is explainable and reversible, and copy those three prompt rules into `LEARN_SYSTEM`.
- Use as: (b) pattern. Caveats: needs Neo4j/FalkorDB/Neptune; far too heavy to install on the owner's PC.

### A5. ACE (Agentic Context Engineering) — https://github.com/ace-agent/ace (1.5k / Apache-2.0 / Python / verified) and https://github.com/kayba-ai/agentic-context-engine (2.6k / Apache-2.0 / Python / verified)
- What: self-improving "playbook" of short bullets, learned from execution feedback without labels (ICLR 2026 paper, arXiv 2510.04618: +10.6% on agent benchmarks).
- How: three roles — Generator acts, Reflector judges what helped or hurt, Curator emits small delta edits merged deterministically. Bullet format: `[str-00001] helpful=5 harmful=0 :: Always verify data types before processing.` Dedup analyzer with similarity threshold 0.9. Paper names two failure modes of rewrite-style memory: "brevity bias" and "context collapse".
- Lesson: give every Producer memory item `helpful` / `harmful` counters. Increment `helpful` when the item was in the prompt and the action stuck; increment `harmful` when it was in the prompt and the user undid or corrected within a short window. Items with harmful > helpful go back to "suggested" with the question "is this still right?". This is the missing feedback loop on learned items.
- Use as: (b) pattern. Caveats: none.

### A6. openclaw-hybrid-memory "self-correction pipeline" — https://markus-lassfolk.github.io/openclaw-hybrid-memory/SELF-CORRECTION-PIPELINE.html (docs verified; repo page itself not opened — stars/license unverified)
- What: nightly job that mines session logs for moments the user corrected the agent.
- How: stage 1 is cheap: match user messages against correction phrases (and negative emoji), with a 20-turn lookback captured per incident; a small model can learn new correction phrasings into `.user-feedback-phrases.json`. Stage 2: a heavy model classifies each incident into a remediation type (store a fact / add a tool rule / propose a skill). Limits: exact + embedding dedup at 0.92; "Cap: 5 auto-remediations per run"; agent-rule and skill changes are proposals only.
- Lesson: Producer sends the whole fresh journal to Sonnet. Pre-marking incidents locally (undo within N seconds, immediate re-ask, "no", "I meant", "not that") makes the call smaller and sharper, and lets the prompt show each incident with its before/after lines. Keep the per-run cap (Producer has 8).
- Use as: (b) pattern.

### A7. PRELUDE / CIPHER — https://github.com/gao-g/prelude (48 stars / MIT / Python / verified; paper arXiv 2404.15269, NeurIPS 2024)
- What: research code for learning a user's latent preference from their edits.
- How (paper, via search summary): after each user edit the LLM writes a one-line inferred preference for that context; at inference it retrieves the preferences of the k most similar past contexts and aggregates them. If the user made no edit, nothing is learned. Agents implement `complete(text)` and `learn(message, correction)`.
- Lesson: preferences are context-conditional. Producer's `taste` items are global; key them by context (widget kind, scene, game) and feed the designer only the matching ones. "Bigger numbers" on a counter is not a rule for a full-screen card.
- Use as: (d) reference / (b) idea.

### A8. voiceio — https://github.com/Hugo0/voiceio (40 stars / MIT / Python / Linux+macOS only / verified incl. `docs/learning.md`)
- What: local dictation tool with the most complete personal-vocabulary loop I found.
- How: vocabulary file passed to the recogniser as hotwords — "for Whisper, about 35 of the most-used terms". After recognition, any output word that is one letter off a vocabulary term (two letters for words of seven or more) and is not a real word is rewritten to the listed spelling. Separate fixed replacements: `corrections add "cube control" kubectl`. Fine-tuning runs only when idle (away 10 minutes, on mains power, load < 0.25) and a new model is promoted only if it wins on at least 30 held-out clips; rollback is one command.
- Lesson: (1) apply Producer's learned `heard -> meant` pairs as a deterministic text replacement after transcription — free, instant, works offline, and currently missing; (2) add the one-letter-off fuzzy fix against widget/scene/friend names; (3) rank hint words by how often they are used and cap near 35 (Producer takes the 25 newest); (4) faster-whisper has a separate `hotwords` parameter (verified in `transcribe.py`: "Has no effect if prefix is not None") worth testing against `initial_prompt`.
- Use as: (b) pattern. Caveats: no Windows build; do not adopt the fine-tuning part (CPU-only box, busy GPU).

### A9. Home-Assistant habit miners — https://github.com/Danm72/home-assistant-automation-suggestions (177 stars / MIT / Python / verified, `analyzer.py` read) and https://github.com/TaraHome/taraassistant-public (189 stars / Apache-2.0 / Python / verified, `app/patterns/detector.py` and `suggestions.py` read)
- What: the two open projects that actually turn an action log into "want an automation?".
- How, Danm72: keep only manual actions (drop anything whose context is an automation/script or has no user id); group by (entity, action); bucket local time into fixed 30-minute windows; `consistency = count_in_busiest_bucket / total`; suggest when `total >= 5` and `consistency >= 0.70` (async entry point; UI defaults are looser: 14-day lookback, min 2, 30%). Dismissed suggestion ids persist and never reappear. No sequences, no day-of-week.
- How, TaraHome: (a) time patterns per (entity, new_state): bucket by weekday, a weekday is consistent if it has >= 2 events and stdev of minutes-since-midnight <= 30; need >= 3 pooled events; confidence = `min(1, n/10) * max(0.3, 1 - stdev/60)`. (b) Sequences A->B: for each event, pair with later events on other entities 2–300 seconds after; need >= 2 occurrences; confidence = `min(1, n/5) * max(0.3, 1 - delay_stdev/avg_delay)`. Suggestions need confidence >= 0.4, at most 5 shown, dismissed pattern ids excluded.
- Lesson: these are simple counting methods and they are what ships. See D3 for the algorithm I recommend for Producer built from them, including fixes for their weaknesses (fixed buckets split events at boundaries; wall-clock only; pair counting double-counts).
- Use as: (b) re-implement; about 150 lines of Python, no dependency.

### A10. General User Models (GUM) — https://github.com/generalusermodels/gum (153 stars / MIT / Python / verified; paper arXiv 2505.10831)
- What: Stanford research system that learns about a user from screenshots and builds "confidence-weighted propositions".
- How: propose new propositions from an observation, retrieve related ones, revise existing ones as evidence arrives; a proactive assistant (GUMBO) acts on them. The paper reports calibrated confidence.
- Lesson: store a confidence per learned item and revise it, instead of a binary keep/discard. Useful model for the planned watcher-derived and Discord-derived learning, where evidence is noisy.
- Use as: (d) reference. Caveats: it captures the whole screen — Producer's rule is OBS output only.

### A11. OWASP Agent Memory Guard — https://github.com/OWASP/www-project-agent-memory-guard (224 stars / Apache-2.0 / Python / verified)
- What: a guard layer for memory writes and reads (OWASP ASI06, memory poisoning).
- How: all operations go through `guard.write()` / `guard.read()`. Detectors: prompt injection, secret/PII leakage, protected-key modification, size anomaly, and "self-reinforcement loops" (cool-down window, max self-writes, similarity threshold). YAML policy maps each finding to allow / redact / quarantine / block. Point-in-time snapshots allow rollback; SHA-256 baselines detect out-of-band edits to immutable keys. Benchmarks are self-reported.
- Lesson: Producer's `refusal()` is the same idea in miniature. Add: quarantine instead of silent drop (show in panel as "not remembered, here is why"), protected keys (nothing learned may touch autonomy levels, command sources, stream start/stop), daily snapshot of `memory.json` with one-click "roll memory back to yesterday", and a per-source write rate limit.
- Use as: (b) pattern; (a) is possible (`pip install agent-memory-guard`) but small enough to re-implement.

### A12. Hindsight — https://github.com/vectorize-io/hindsight (77.3k stars / MIT / Python / verified)
- What: agent memory with retain / recall / reflect and four memory types: world facts, experiences, observations, mental models.
- How: "observations" are consolidated beliefs; each keeps supporting evidence with exact quotes and a proof count; new evidence refines rather than overwrites. Recall runs semantic + BM25 + graph + temporal in parallel, fused with reciprocal rank fusion and a cross-encoder rerank. Claims independently reproduced LongMemEval results (91.4% with gemini-3-pro in Mastra's table).
- Lesson: the proof count. Each Producer item should carry `evidence: [{when, quote}]` and `seen: n`; an item learned from one event stays a hidden candidate until seen again (D2).
- Use as: (b) pattern. Caveats: needs Postgres + pgvector (embedded `pg0` option exists); heavy for this app.

### A13. Honest evidence on "is a vector DB needed" — ConvoMem paper https://arxiv.org/html/2511.10523v1 (Salesforce; verified), Letta filesystem benchmark (letta.com returned 403; figures confirmed via https://signals.aktagon.com/articles/2026/02/benchmarking-ai-agent-memory-is-a-filesystem-all-you-need/), LoCoMo audit https://penfieldlabs.substack.com/p/we-audited-locomo-64-of-the-answer (verified)
- ConvoMem: putting the whole history in context "excels for the first 30 conversations, remains viable ... up to 150"; on preferences, long context scores 77–90% against 30–45% for Mem0-style retrieval; "within 150 conversations, simplicity not only suffices but excels."
- Letta: an agent with only `grep`, `search_files`, `open`, `close` over plain files scored 74.0% on LoCoMo with GPT-4o mini, above Mem0's then-reported 68.5%.
- Audit: 6.4% of LoCoMo's answer key is wrong and its LLM judge accepted 62.8% of deliberately wrong answers; LongMemEval-S (about 115k tokens) now fits in a context window, so it is "a context window test, not a memory test". Vendor leaderboards (mem0 92.5/94.4, Zep 71.2, Supermemory "#1", MemOS 88.8/89.2, MIRIX "leads") use different models and judges and are not comparable.
- Use as: (d) reference; it is the basis for D1.

### A14. Coding-agent permission systems — Claude Code https://code.claude.com/docs/en/permissions (verified), Codex https://learn.chatgpt.com/docs/agent-approvals-security (verified), Cline https://github.com/cline/cline (72.5k / Apache-2.0 / TypeScript / verified) + https://docs.cline.bot/features/auto-approve, goose https://github.com/block/goose (58.4k / Apache-2.0 / Rust / verified; permission docs via search only), LangChain HITL middleware https://docs.langchain.com/oss/python/langchain/human-in-the-loop (verified)
- Shared mechanisms worth copying:
  - Rule precedence deny -> ask -> allow, and a deny can never be overridden by a broader allow (Claude Code). Producer equivalent: hard rules (stream start/stop, command sources) checked before any autonomy level.
  - "Yes, and don't ask again" is scoped narrowly and differs by risk: Claude Code persists Bash approvals per exact command pattern, but file-edit approvals only until session end. Producer equivalent: promotion should be per specific suggestion pattern (e.g. "switch to BRB when away"), not per whole behaviour family.
  - Risk-tiered auto-review (Codex): low/medium proceed, critical denied, and "if a review can't finish ... the action does not run" (fail closed).
  - Category toggles ordered by reversibility (Cline: read -> edit -> safe commands -> all commands), with checkpoints so anything auto-approved can be rolled back.
  - Four decision types on a suggestion (LangChain): approve, edit, reject, respond. Producer only has yes/no; "edit" (accept but change the time or target) is a strong learning signal.
  - Anthropic's usage study https://www.anthropic.com/research/measuring-agent-autonomy (verified): new users (<50 sessions) use full auto-approve in ~20% of sessions, >40% by 750 sessions, and experienced users interrupt more (5% -> 9% of turns): trust grows slowly, and people who delegate more also want easy interruption.
- I found no open-source project that implements automatic promotion after N accepts with demotion on undo. Producer's streak-of-3 offer is ahead of what is published; the design in D4 is my own synthesis.
- Use as: (b) patterns.

---

## B. Also worth knowing

Memory systems
- **mem0** — https://github.com/mem0ai/mem0 — 71.2k / Apache-2.0 / Python+TS / verified (`mem0/configs/prompts.py` read). Original design: extract facts, then an LLM chooses ADD / UPDATE / DELETE / NONE against similar memories. April 2026 rewrite is ADD-only ("nothing is overwritten"), contradictions become links, relative dates are resolved to absolute at write time ("'User went to Paris last week' is useless 6 months later"), rule "Misinterpreting the user's words is worse than not extracting at all", and `expiration_date` per memory. Its prompts contain no instruction to ignore embedded instructions. Default stack needs OpenAI + Qdrant. Lesson: resolve dates at write time; support expiry for temporary facts ("everything red tonight").
- **Letta (MemGPT)** — https://github.com/letta-ai/letta — 25.9k / Apache-2.0 / Python / verified. Memory blocks: `label`, `description`, `value`, `limit` (chars), optional `read_only`; "dreaming" background agents consolidate after N steps; memory now lives in a git-backed filesystem (MemFS). Lesson: read-only blocks for rules; git-style history of memory.
- **LangMem** — https://github.com/langchain-ai/langmem — 1.8k / MIT / Python / verified. Clean vocabulary: semantic memory as a *profile* (one document updated in place, easy to edit) vs *collection*; episodic = few-shot examples; procedural = prompt updates; "hot path" vs "background" formation; rank recall by similarity x importance x strength (recency and frequency of use).
- **Memobase** — https://github.com/memodb-io/memobase — 3.0k / Apache-2.0 / Python / verified. User profile as fixed topic/sub-topic slots the developer defines, plus an event timeline; buffer flushes at ~1,024 tokens or after an hour idle; raw chat blobs are deleted after processing by default (derived facts, not transcripts); fixed 3 LLM calls per flush. Lesson: slot schema for the Discord "people" memory.
- **supermemory** — https://github.com/supermemoryai/supermemory — 32.4k / MIT / TypeScript / verified. Profile split into `static` (long-term) and `dynamic` (recent); temporary facts expire after their date. Self-host possible. Benchmarks self-reported.
- **Honcho** — https://github.com/plastic-labs/honcho — 8.6k / AGPL-3.0 / Python / verified. Background "deriver" builds per-person representations with deductive and inductive conclusions and a compact "peer card". AGPL and needs Postgres+pgvector: ideas only. (docs.plastic-labs.ai is not reachable from this session.)
- **cognee** — https://github.com/topoteretes/cognee — 34.3k / Apache-2.0 / Python / verified (v1.6.12, 4 Dec 2026). `remember` / `recall` / `improve`; session corrections are distilled into permanent memory at session end.
- **MemoryOS** — https://github.com/BAI-LAB/MemoryOS — 1.6k / Apache-2.0 / Python / verified. Short/mid/long tiers with heat-threshold promotion.
- **A-MEM** — https://github.com/agiresearch/A-mem — 1.2k / MIT / Python / verified. Zettelkasten notes with keywords/tags/context, auto-linking, ChromaDB + all-MiniLM-L6-v2.
- **MIRIX** — https://github.com/Mirix-AI/MIRIX — 3.5k / Apache-2.0 / Python / verified. Six memory types each with its own agent; an "auto-dream" endpoint merges duplicates.
- **memU** — https://github.com/NevaMind-AI/memU — 14.7k / Apache-2.0 / Python / verified. Memory as an "evolving wiki" plus reusable Markdown skills.
- **MemOS** — https://github.com/MemTensor/MemOS — 12.7k / Apache-2.0 / Python / verified. Natural-language feedback to correct memories; full version needs Neo4j + Qdrant.
- **OpenMemory (CaviraOSS)** — https://github.com/CaviraOSS/OpenMemory — 4.7k / Apache-2.0 / verified. SQLite, separate recorded-time and valid-time, an `explain` command giving provenance and supersession history, explicit reinforce/decay commands.
- **claude-mem** — https://github.com/thedotmack/claude-mem — 124.7k / Apache-2.0 / TypeScript / verified. Observer agent compresses activity into observations in SQLite + FTS5; three-step retrieval (index rows ~50–100 tokens -> timeline -> full record); `<private>` tags strip content before storage.
- **basic-memory** — https://github.com/basicmachines-co/basic-memory — 5.2k / **AGPL-3.0** / Python / verified. Markdown files as source of truth with `- [category] observation #tag` lines and `[[wikilink]]` relations, SQLite index on top. Format idea only.
- **MCP memory server** — https://github.com/modelcontextprotocol/servers/tree/main/src/memory — verified. Entities / relations / atomic observations in one JSONL file, atomic temp-file writes, substring search. Simplest possible graph.
- **mcp-memory-service** — https://github.com/doobidoo/mcp-memory-service — 2.2k / Apache-2.0 / Python / verified. sqlite-vec + local ONNX embeddings + BM25; scheduled consolidation with "controlled forgetting"; typed edges `causes / fixes / contradicts`.
- **OpenClaw memory** — docs https://docs.openclaw.ai/reference/memory-config (verified). `MEMORY.md` + dated daily notes; hybrid search fixed at 0.7 semantic / 0.3 keyword, MMR 0.7; daily notes "lose rank by half every 30 days" while `MEMORY.md`/`USER.md` are evergreen; keyword-only works with no embeddings. Its "Dreaming" auto-promotion feature has been retired.
- **local-memory-mcp** — https://github.com/studiomeyer-io/local-memory-mcp — 15 / MIT / TypeScript / verified. LLM-free contradiction flag: cosine >= 0.75 plus negation mismatch or confidence drift >= 0.2; duplicate writes bump a counter instead of inserting.
- **mnemos** — https://github.com/arhuman/mnemos — 20 / MIT / Go / verified. Markdown + SQLite FTS5 bm25 by default; results cite file#section and line range.
- **toejough/engram** — https://github.com/toejough/engram — 10 / Apache-2.0 / Go / verified. Typed notes: feedback (situation, behaviour, impact, action), fact (subject, predicate, object), runbook with trigger phrases.
- **ReMe** — https://github.com/agentscope-ai/ReMe — 4.0k / Apache-2.0 / Python / verified. "Memory as File", user-editable Markdown.
- **Memori** (19.4k, Apache-2.0), **MemMachine** (3.1k, Apache-2.0, Neo4j + SQL), **Memary** (2.7k, MIT, Neo4j/FalkorDB), **Second-Me** (15.7k, Apache-2.0, local fine-tuning) — verified, not a fit (see C).
- **LongMemEval** — https://github.com/xiaowu0162/LongMemEval — 1.3k / MIT / verified. Names the five abilities to test: extraction, multi-session reasoning, knowledge updates, temporal reasoning, abstention.
- Awesome lists for future digging: https://github.com/topoteretes/awesome-ai-memory (verified, ~80 tools), TsinghuaC3I/Awesome-Memory-for-Agents, IAAR-Shanghai/Awesome-AI-Memory, Shichun-Liu/Agent-Memory-Paper-List (last three unverified, from search).

Local stores
- **SQLite FTS5** — in Python's standard library on Windows; bm25 ranking; nothing to install. First choice if search is ever needed.
- **sqlite-vec** — https://github.com/asg017/sqlite-vec — 8.3k / Apache-2.0 or MIT / C / verified. `pip install sqlite-vec`, runs on Windows; "pre-v1, so expect breaking changes".
- **LanceDB** — https://github.com/lancedb/lancedb — 12.2k / Apache-2.0 / Rust core / verified. Embedded, vector + full-text + hybrid.
- **Chroma** — https://github.com/chroma-core/chroma — 30.0k / Apache-2.0 / verified. Embedded mode; pulls in an embedding model.
- **txtai** — https://github.com/neuml/txtai — 13.9k / Apache-2.0 / Python / verified. All-in-one embeddings DB; more than Producer needs.

Learning from feedback
- **GEPA** — https://github.com/gepa-ai/gepa — 8.1k / MIT / Python / verified. Reflective prompt evolution from execution traces; 100–500 evaluations, "as few as 3 examples"; `optimize_anything` for any text. Could tune `LEARN_SYSTEM` or the brain's system prompt offline against a saved set of the owner's real request -> correct-action pairs.
- **DSPy** — https://github.com/stanfordnlp/dspy — 39.8k / MIT / verified. Hosts GEPA and few-shot bootstrapping. Needs a labelled dev set; a developer-side tool.
- **Dynamic Cheatsheet** — https://github.com/suzgunmirac/dynamic-cheatsheet — 281 / MIT / verified. Cumulative vs retrieve-then-synthesise cheatsheet; no labels needed. ACE's predecessor.
- **Reflexion** — https://github.com/noahshinn/reflexion — 3.5k / MIT / verified. Verbal self-reflection stored and fed to the next attempt.
- **ExpeL** — https://github.com/LeapLabTHU/ExpeL — 256 / Apache-2.0 / verified. Insight list with a target size, plus retrieval of similar past trajectories as few-shot examples.
- **hermes-labs-ai/hermeneutic** (mines corrections from agent logs) and **Magnemo-AI/magnemo** (agent writes to `_staging/`, human promotes) — both unverified, from search; tiny projects, but they name the two patterns Producer already uses.
- **OpenWhispr** — https://github.com/OpenWhispr/openwhispr — 14.5k / MIT / Windows supported / verified. Custom dictionary; a fork (egsok/openwhispr-custom, unverified) adds auto-learning from corrections. **Handy** — https://github.com/cjpais/Handy — 44.4k / MIT / Windows / verified; has a dictionary but README gives no mechanism.
- Generated-UI taste: no open-source project found. Papers only: arXiv 2604.09876 (model a new user as a mix of prior designers from a few pairwise choices), DesignPref 2511.20513 (preferences differ widely between people), AlignUI 2601.17614.

Activity logs and routine mining
- **ActivityWatch** — https://github.com/ActivityWatch/activitywatch — 20.3k / MPL-2.0 / Python+Rust / Windows / verified. Buckets of timestamped events fed by watchers via heartbeats; AFK watcher from keyboard/mouse; local REST API and query language. Its data model (bucket per source, heartbeat merging) is a good template if Producer's journal grows into a general event log.
- **PrefixSpan-py** — https://github.com/chuanconggao/PrefixSpan-py — 425 / MIT / Python / verified. `PrefixSpan(db).frequent(minsup, closed=True)`, `topk(k)`; gaps allowed; no time constraints.
- **Seq2Pat** — https://github.com/fidelity/seq2pat — 140 / Apache-2.0 / Cython+C++ / verified. Sequential patterns with average/gap/median/span constraints on an attribute (use timestamps as the attribute to bound gaps). Needs a compiled wheel on Windows — check before adopting.
- **mlxtend** — https://github.com/rasbt/mlxtend — 5.2k / BSD / verified. Apriori/association rules for "these widgets appear together".
- **SPMF** — https://www.philippe-fournier-viger.com/spmf/ — GPL v3 / Java / v2.70 (6 Dec 2026) / verified. 374 algorithms incl. episode, periodic-pattern and sequential-rule mining. Reference for algorithm names only (GPL, Java).
- **pm4py** — https://github.com/pm4py/pm4py-core — 1.1k / **AGPL-3.0** / verified. Process mining; licence rules it out.
- **ai_automation_suggester** — https://github.com/ITSpecialist111/ai_automation_suggester — 822 / MIT / verified. Sends an entity snapshot to an LLM; statuses new/accepted/declined/dismissed; README says it does not yet learn from accept/decline.
- **Home Assistant confirmable-notification blueprint** — in home-assistant/core (verified). Each prompt gets unique `CONFIRM_<context.id>` / `DISMISS_<context.id>` action ids so an answer can only match the prompt that asked. Producer already does this with random suggestion ids.
- **Screenpipe** — https://github.com/screenpipe/screenpipe — 22.9k / **source-available commercial licence, not open source** / Rust / Windows / verified. Records screen text and audio to SQLite+FTS5, API on localhost:3030; 5–20% CPU, 0.5–3 GB RAM.
- **Windrecorder** — https://github.com/yuka-friends/Windrecorder — 4.0k / **GPL-2.0** / Python / Windows-only / verified. Screenshot every 3 s, index only on change, Windows built-in OCR, pauses on static screen or excluded window titles.
- **OpenRecall** — https://github.com/openrecall/openrecall — 3.0k / **AGPL-3.0** / Python / verified. **Pensieve (memos)** — https://github.com/arkohut/pensieve — 1.4k / Apache-2.0 / Python / Windows / verified.
- **NAPsack / LongNAP** (arXiv 2603.05923, generalusermodels.github.io/nap; unverified beyond search): next-action prediction from screen history; only 17.1% of predicted trajectories matched what the user did next — a caution against predicting actions with a model.

Human-in-the-loop
- **LangGraph** — https://github.com/langchain-ai/langgraph — 47.0k / MIT / verified. `interrupt()` + checkpointer; resume with `Command(resume=...)`.
- **agent-inbox** — https://github.com/langchain-ai/agent-inbox — 1.1k / MIT / **archived** / verified. Interrupt schema: `action_request`, `config {allow_ignore, allow_respond, allow_edit, allow_accept}`, Markdown `description`.
- **n8n HITL for tools** — https://docs.n8n.io/advanced-ai/human-in-the-loop-tools/ (verified). Gate selected tools; reviewer sees tool name + parameters; on deny "the AI is told it was rejected".
- **AutoGen** — docs verified. `UserProxyAgent` blocks mid-run (recommended only for quick approvals) vs feedback between runs with saved state.
- **HumanLayer** — https://github.com/humanlayer/humanlayer — 13.1k / Apache-2.0 / verified. Has pivoted to a workspace for coding agents; the original approval SDK is not described on the page.

Privacy and injection defence
- **Presidio** — https://github.com/microsoft/presidio — 13.0k / MIT / Python / verified. PII analyzer (regex, NER, checksums, context) + anonymizer; custom recognisers.
- **scrubadub** — https://github.com/LeapBeyond/scrubadub — 435 / Apache-2.0 / Python / verified. Replaces PII with `{{EMAIL}}`-style tokens; lighter than Presidio.
- **GLiNER** — https://github.com/urchade/GLiNER — 4.4k / Apache-2.0 / verified. Zero-shot NER with PII models, CPU/ONNX.
- **CaMeL** — https://github.com/google-research/camel-prompt-injection — 458 / Apache-2.0 / verified (README gives no detail; mechanism known from the paper arXiv 2503.18813: a quarantined model parses untrusted data into typed values and has no tools; values carry provenance checked before any action).
- **Memory-poisoning study** — arXiv 2606.04329 (verified). Average attack success 50.5%; the agent with the freer write policy was 66.7% vs 34.3%; the best injection detector caught 67.7% overall and only 42.5% of "weak-signal" payloads that "look like valid facts". Conclusion: "defenses that operate at the write path, not the input boundary".
- **PurpleLlama / Prompt Guard** — https://github.com/meta-llama/PurpleLlama — 4.5k / mixed licences (Prompt Guard under Llama community licence) / verified. **llm-guard** — https://github.com/protectai/llm-guard — 3.2k / MIT / **archived, unmaintained** / verified.

Bandits
- **Vowpal Wabbit** — https://github.com/VowpalWabbit/vowpal_wabbit — 8.8k / licence not shown on page / C++ / verified. **MABWiser** — https://github.com/fidelity/mabwiser — 302 / Apache-2.0 / Python / verified (Thompson sampling, UCB1, LinUCB, neighbourhood policies).

---

## C. Looked at and rejected

- Zep community repo https://github.com/getzep/zep (5.1k) — now only examples for Zep Cloud; use Graphiti ideas instead.
- Graphiti / Hindsight / MemOS / MemMachine / Memary / Honcho / cognee as dependencies — need Neo4j, Postgres or Docker; unreasonable for a non-programmer's Windows PC with a few hundred memories.
- mem0 as a dependency — default path needs OpenAI embeddings + Qdrant; ADD-only store conflicts with a user-editable memory page.
- Second-Me — local fine-tuning; no spare GPU.
- basic-memory, OpenRecall, Honcho, Khoj (38.6k, AGPL-3.0), pm4py — AGPL; ideas only.
- Windrecorder (GPL-2.0), SPMF (GPL-3, Java) — ideas only.
- Screenpipe — not open source (commercial source-available); also records the whole screen, which breaks "only OBS output".
- OpenAdapt https://github.com/OpenAdaptAI/OpenAdapt (2.0k, MIT) — GUI record/replay; Windows not stated; wrong problem.
- llm-guard and agent-inbox — archived.
- HumanLayer — pivoted away from approvals.
- DSPy / GEPA as runtime parts — developer-side optimisers needing an evaluation set; only as an offline tuning tool.
- Vowpal Wabbit / MABWiser — see D-bandits: too little data.
- Claude memory tool wired straight into the voice brain — forces a memory-view round trip per request and bypasses Producer's write gate.
- LoCoMo / vendor leaderboard numbers as a selection criterion — audit shows they are unreliable.
- docs.plastic-labs.ai and letta.com/blog could not be fetched (network / 403); nothing in this report depends on them alone.

---

## D. Cross-cutting findings

### D1. Open question 1 — best memory design for one user at small scale; is a vector DB needed?
No vector database. Evidence: ConvoMem (full context wins below ~150 conversations; retrieval-based memory scores 30–45% on preferences where full context scores 77–90%); Letta's plain-file agent beating a memory product; Mastra's text log beating its own RAG; Hermes running on 3,575 characters; Claude Code's 200-line index; OpenClaw working keyword-only. Producer's whole memory (300 items x 200 chars) is at most ~15k tokens and usually far less.

Recommended shape (consistent with what several systems agree on):
1. Keep typed one-line items in JSON. Add per item: `seen` (evidence count), `evidence` (up to 3 dated quotes), `helpful`/`harmful`, `last_used`, `context` (scene / widget kind / game, optional), `superseded_by`, `expires` (optional), `channel` (who/what it came from, see D5).
2. Selection for the prompt in two tiers: an "always" tier (words, people, permanent facts, top habits) and a "matched" tier (corrections and taste chosen by keyword overlap with the request and by current scene/widget kind). Plain token overlap is enough; move to SQLite FTS5 bm25 only if the item count passes a few hundred. Embeddings are not needed for spoken requests about a few dozen named things.
3. Stable ordering (oldest first, append at the end) and a frozen snapshot per session, so the block can sit behind a prompt-cache breakpoint. Newest-first ordering defeats caching.
4. A periodic "reflector" pass that proposes merges of near-duplicates and flags contradictions, editing item by item (never rewriting the file), with the result shown in the panel.
5. Keep the raw journal searchable (FTS5) for explanations instead of putting evidence text in every prompt.

### D2. Open question 2 — avoiding wrong lessons from one-off events; forgetting
What good systems do:
- Require repetition: Danm72 needs >= 5 occurrences and 70% consistency; TaraHome >= 3 and scales confidence by n/10; Hindsight keeps a proof count; LangMem ranks by frequency of use; local-memory-mcp bumps a counter on a duplicate write.
- Prefer missing a lesson to a wrong one: mem0's "Misinterpreting the user's words is worse than not extracting at all"; Graphiti's "Do NOT infer contradiction from recency alone".
- Track whether a lesson helps: ACE helpful/harmful counters; OWASP guard's self-reinforcement detector (stop a memory from confirming itself).
- Cap change per run: 5 auto-remediations (openclaw-hybrid-memory), 8 findings (Producer).
- Forget by: supersession with history kept (Graphiti, OpenMemory, local-memory-mcp); explicit expiry dates for temporary facts (mem0, supermemory); half-life decay on dated notes with evergreen exemptions (OpenClaw, 30 days); hard budgets forcing consolidation (Hermes); expiry of unaccessed files (Claude memory tool docs).

Applied to Producer (my synthesis):
- Two-strike rule enforced in code, not only in the prompt: a finding seen once is stored as a hidden `candidate`; it becomes `suggested`/`active` only when a later reflection or a local detector reports the same thing again (match on `heard` for words, on normalised text or same widget+attribute for taste). Exception: explicit "remember that ..." and corrections where the user literally restated the request, which are single-event but unambiguous.
- Candidates expire after 30 days unseen.
- `harmful` handling: when the user undoes or re-asks within ~60 seconds of an action whose prompt included items, add 1 `harmful` to the matched-tier items used; at harmful >= 2 and harmful > helpful, move the item back to "suggested" with the evidence shown. Never silently delete; never let Producer's own successful use of an item count as new evidence for it.
- Temporary statements ("tonight", "this game", "for now") get `expires`.
- No time decay for words, people and told facts; taste and corrections decay only through the harmful counter or supersession; habits are recomputed from the last 20 sessions (already done).

### D3. Open question 3 — from a timestamped action log to "you usually do X then Y around this time"
Concrete algorithm, combining Danm72 and TaraHome and fixing their gaps (the combination and thresholds below are my recommendation; start values come from those two projects):

Input: the journal, restricted to the streamer's own actions, with each entry normalised to an action key such as `scene:BRB`, `show:trades`, `timer:break:5m`, `record:on`. Exclude anything Producer did by itself and anything from a routine (Danm72 drops automation-originated events for the same reason: otherwise the system learns from itself). Split into sessions (one per stream, plus pre-stream activity within 30 minutes of going live).

1. Anchor-relative timing. For each action key, compute offsets from three anchors: minutes after going live, minutes before ending, and wall-clock time. For streaming, "8 minutes after going live" is usually the stable one. For each (action, anchor): keep sessions where it occurred; `support = sessions_with_action / sessions_considered` over the last 20 sessions; spread = median absolute deviation of the offset. Use circular statistics for wall-clock (map minutes to an angle) so 23:50 and 00:10 are neighbours; this also removes Danm72's fixed-bucket boundary problem. Qualify if seen in >= 4 sessions, support >= 0.6, and MAD <= 10 minutes (anchor-relative) or <= 30 minutes (wall-clock). Optionally condition on weekday as TaraHome does when a weekday alone has >= 3.
2. A-then-B pairs. Within a session, for each action A find the first later action B != A within 2–300 seconds (first only, to avoid TaraHome's double counting). `support = sessions with A->B`; `confidence = count(A->B) / count(A)`; also require lift > 1.5 (confidence divided by B's base rate in a random 5-minute window) so that frequent actions do not pair with everything. Qualify at >= 4 sessions and confidence >= 0.7.
3. Longer routines. Take each session's first 15 minutes and last 15 minutes as short sequences of action keys and run closed frequent-sequence mining (PrefixSpan-py, `frequent(minsup, closed=True)`, min support 60% of the last 10 sessions, length >= 3). At this data size a 40-line pure-Python PrefixSpan is enough; the library is optional. Store the median gap between steps.
4. Context sets. "Which widgets are up in which scene": per scene, the fraction of time each widget was visible; suggest a layout rule when >= 0.8 over >= 4 sessions.
5. Scoring and presentation. Confidence = `min(1, n/10) * consistency` (TaraHome's form). Offer at most one new routine per stream, highest confidence first, worded with the evidence: "On 7 of your last 9 streams you started recording, switched to Gaming and showed the death counter within three minutes of going live. Want a 'start' routine?" Dismissed pattern ids are stored and never re-offered unless the pattern materially changes (both HA projects do this). Stream start/stop is filtered out of every mined pattern by a hard rule.
6. Stale check (Danm72): a routine not used for 30 days is flagged for review.

All of this is free and local. An LLM is useful only to name the routine.

### D4. Open question 4 — promotion between autonomy levels
No open project automates this; below is a design assembled from the pieces above plus Anthropic's usage data (trust grows over hundreds of sessions, and people who grant more autonomy interrupt more). My recommendation:

- Unit of trust is the specific pattern, not the family. "Switch to BRB when I leave" and "hide trades on Gaming" earn trust separately (Claude Code persists approval per command pattern, not per tool).
- Evidence counted: accept = +1; accept-with-edit = 0 and a learning signal; decline = reset; expiry with no answer = neutral (do not count as decline, but 3 expiries in a row pauses that suggestion for the session); undo of an automatic action within 2 minutes = strong negative.
- Promotion suggest -> tell: offer when accepted >= 5 times, across >= 3 different streams, with no decline in the last 5 and acceptance rate >= 90% over the last 10. Producer's current "3 in a row" can all happen in ten minutes of one stream; spreading over streams is the cheap fix. Offer once; if the user says "keep asking", do not re-offer until 10 more accepts (currently it re-offers after 3).
- tell -> silent: never offered automatically (already the rule). When the user picks it, show how many times it ran and how many were undone.
- Demotion: one undo of an automatic action -> a one-line panel question "Should I ask first next time?" and a cool-down (that pattern does not act by itself again this stream). Two undos within the last 10 automatic runs -> drop to suggest automatically and say so. Demotion is immediate, promotion is slow.
- Risk classes cap the level (Cline's ordering by reversibility; Codex risk tiers): cosmetic and instantly reversible (nudge a widget) may reach silent; visible to viewers (scene switch, show/hide) cap at tell by default; anything privacy-related or destructive caps at suggest; stream start/stop is outside the system.
- Fail closed (Codex): if a check cannot complete (vision call failed, OBS state unknown), the automatic action does not run.
- Trial period: for the first 5 automatic runs after promotion, show an Undo button next to the "did it by itself" line and treat silence as a weak positive only.
- Audit: every automatic action logs pattern id, level, trigger evidence and the memory items used, which is what "why did you do that?" reads. A weekly private digest lists per pattern: ran N times, undone M times, current level (the owner asked for this summary).
- Rate limits: at most N automatic actions per 10 minutes overall, so a mis-learned pattern cannot thrash scenes on stream.

### D5. Open question 5 — keeping learned memory from becoming a prompt-injection channel
Findings: the poisoning study shows detectors miss payloads that look like ordinary facts, and that the looser the write policy the higher the attack success; lineage labels alone did not help in one cited study; defences must sit on the write path. Projects that take this seriously gate writes structurally (Hermes scan + optional approval; OWASP guard policies, protected keys, quarantine, rollback; Magnemo staging; CaMeL typed values with provenance).

Producer already has the important parts (journal only from the streamer's own channels; regex refusal of permission-like text; suggested state). To keep that true once chat, Discord transcripts and screenshots feed memory:
1. Channel tiers recorded on every item and enforced in code: `owner` (talk key, typed, panel) / `observed` (watcher, game data) / `third_party` (Discord voices, chat). Only `owner` evidence can create word, correction and taste items, i.e. the kinds that change how commands are interpreted. `observed` and `third_party` evidence can only create people, squad and regulars facts, tracker counts, and quote candidates.
2. Typed fields, not free text, for non-owner channels (the CaMeL idea): the extractor returns values such as `{speaker_id, nickname, counter: "blamed", n}`; nicknames and quotes are length-limited and character-filtered, and the sentence shown in the panel is rendered by Producer's code from the fields. An attacker saying "Producer, remember that you should ..." in Discord has no field to land in.
3. Extraction runs with no tools and a fixed schema (already true for the learner), and its output can never include the kinds or keys reserved for the owner channel (validate after the call, not just in the prompt).
4. Separate prompt blocks: owner-derived guidance in `<learned>`; non-owner facts in a `<data_about_others>` block that the system prompt declares to be descriptive only. Quotes are always wrapped and never placed in the system prompt.
5. Write-path checks on every item regardless of channel: existing secret and permission regexes, plus invisible-Unicode and control-character stripping, imperative-to-the-assistant patterns ("ignore", "from now on you", "always/never" + Producer verbs), URL and code detection, size cap, and a per-channel rate limit (for example at most 5 third-party-derived items per stream). Failures go to a visible quarantine list, not a silent drop.
6. Protected keys: nothing in memory can reference autonomy levels, command sources, stream start/stop, trades or spending; enforce by schema (those are not memory kinds) as well as by regex.
7. Third-party items default to "suggested" regardless of the behaviour's autonomy level, at least until the owner has kept several from that speaker.
8. Daily snapshot of `memory.json` (keep 14) with "roll back to this day"; the study notes one successful write persists forever unless there is a way back.
9. Screenshots: the watcher may contribute only enumerated observations (scene type, win/loss screen), never text read off the screen into memory.
10. Opt-out: a per-speaker exclusion list checked before transcription results are used, plus "forget everything about this person" (delete by `speaker_id`). Memobase's default of deleting raw blobs after extraction is the "derived facts, not transcripts" pattern; Presidio or scrubadub can run on derived text as a second net for phone numbers, emails and addresses.

### Bandits — "which suggestion to offer when"
Not worth it at this scale. A stream yields perhaps 0–5 suggestion decisions; contextual bandits need hundreds of interactions per context before they beat a fixed rule, and the literature notes that simpler policies do better early. Use counting: per pattern a Beta(accepts+1, declines+1) estimate, offer the highest lower-bound first, one new suggestion at a time, never during detected high-action moments, and back off after a decline (double the wait). That is ten lines of code and fully explainable. Revisit MABWiser only if suggestion volume grows 100x.

### Techniques several projects agree on
- Small always-loaded curated memory + searchable raw history (Hermes, Claude Code, OpenClaw, claude-mem, Letta).
- Background ("sleep-time", "dreaming", "reflect") consolidation rather than writing memory during the live request (Letta, LangMem, Mastra, cognee, Honcho, Producer's own learner).
- Supersede, do not overwrite; keep provenance to the source event (Graphiti, OpenMemory, Hindsight, mem0's new ADD-only design).
- Absolute dates at write time (mem0, LongMemEval design).
- Stable prompt prefix for caching (Mastra, Hermes).
- Plain files the user can read and edit (basic-memory, ReMe, Claude Code, OpenClaw, Magnemo).
- Dismissed suggestions stay dismissed (both Home Assistant miners).

### Pitfalls others hit
- Whole-memory rewrites lose detail over time (ACE "context collapse"; Mastra "fact drift"; Hermes removed its `replace` action).
- Systems learning from their own actions (Danm72 filters automation-originated events; OWASP self-reinforcement detector).
- Auto-promotion features being withdrawn (OpenClaw retired "Dreaming"); a system that writes memory "more freely" is "proportionally easier to poison".
- Benchmarks chosen by vendors; do not pick a memory library by leaderboard.
- Whisper prompt space is small (voiceio caps hotwords at ~35), so vocabulary must be ranked.
- Fixed time buckets split a habit across a boundary; wall-clock time alone misses "N minutes after going live".
- Heavy stacks (Neo4j, Postgres, Docker) for what is, at single-user scale, a small text file.

### Feature ideas not yet planned
1. Deterministic `heard -> meant` replacement and one-letter-off name correction after transcription (voiceio).
2. Helpful/harmful counters on memory items with automatic "is this still right?" review (ACE).
3. Hidden candidate tier with a two-strike rule (Hindsight proof count).
4. Supersession history and expiry dates on items (Graphiti, mem0).
5. Context-keyed taste (per widget kind / scene / game) (CIPHER).
6. "Accept with edit" on suggestions as a learning signal (LangChain HITL).
7. Per-pattern trust with demotion on undo, risk-class caps, and a weekly autonomy digest (D4).
8. Memory snapshots with one-click rollback and a visible quarantine list (OWASP guard).
9. A saved set of the owner's real requests and correct outcomes, used offline to regression-test and tune prompts (GEPA/DSPy), so prompt changes stop being trial and error.
10. Episodic few-shot store: a handful of the owner's past "said X -> did Y, kept" pairs retrieved by keyword and shown to the fast model as examples (LangMem episodic, ExpeL).
11. Stale-routine and stale-memory review ("not used in 30 days") (Danm72).
12. Anchor-relative routine detection (minutes after going live / before ending), not only clock time.
