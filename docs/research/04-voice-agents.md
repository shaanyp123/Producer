# 04 — Voice-command agents and tool-calling "brains"

Scope: how other projects turn a short, casual, sometimes misheard request into the right actions, safely and cheaply. About 95 projects/pages were opened. Facts below were read on the repository page or its docs on 2026-12-30 unless marked *unverified* or *inferred*. GitHub pages did not render "last commit" dates or language bars in this environment, so last-activity is given only where the page itself stated it (archive notices, release notes). Star counts are as displayed (rounded by GitHub).

## 0. One finding in Producer's own code (read first)

`producer/brain.py`, `_ask_claude`, lines 527-529:

```python
if not failed:
    # Everything worked, so there is nothing more to ask Claude.
    return "; ".join(done)
```

After the first round of tool calls, if none raised an error, the loop returns without sending the tool results back to Claude. Every framework surveyed here (Anthropic's own tool-use guidance, Pipecat, LiveKit, Mirascope, smolagents, PydanticAI, openai-realtime-agents) loops until the model itself stops asking for tools (`stop_reason != "tool_use"`). If Haiku emits only the first part of a multi-part request in round one and intends to do the rest after seeing the result (common when part two depends on part one, e.g. "make a kills counter and put it under the deaths one", or a restyle followed by a move), the remaining parts are never requested. This is a very likely contributor to the open problem "does only some of the things". It is an inference from reading the code, not yet reproduced; the owner's rule is "reproduce before you fix", so it should be reproduced with a recorded multi-part request first. `MAX_ROUNDS = 3` is also low once the loop is corrected (openai-realtime-agents' supervisor allows five).

## A. Top picks

### 1. hassil + home-assistant/intents (Home Assistant's local intent matcher)
- https://github.com/OHF-Voice/hassil — 124 stars / Apache-2.0 / Python (pure Python + PyYAML) / last activity not shown. Verified.
- https://github.com/home-assistant/intents — 640 stars / CC-BY-4.0 (it is data: sentences, responses, tests) / verified.
- What it is: the template language and matcher behind Home Assistant Assist's offline voice commands.
- How it works: intents are YAML. Sentences are templates: `(a|b)` alternatives, `[optional]`, `{list_name:slot}` slots filled from lists, `<rule>` expansion rules, numeric ranges `{0..100:brightness}` (with step), `skip_words` the matcher may ignore, `requires_context` / `excludes_context` to make a sentence valid only in some states, wildcard lists. Entity lists (areas, device names) are injected at runtime from the user's own setup. `python -m hassil.sample` expands templates into every sentence they cover. The intents repo keeps, per language, `sentences/`, `responses/` and `tests/` (a YAML file of test sentences with the intent and slots each must produce), run with pytest. Since Home Assistant 2025.9 there is also a fuzzy matcher "much better at handling extra words or alternative phrasings", pre-trained from the same templates, English only at first (read in the Voice chapter 11 blog post; a search summary of hassil's `docs/fuzzy_matching.md` said order-4 n-gram models with Kneser-Ney smoothing, a boost for interpretations containing a `{name}` slot, and unique intent words as tie-breakers — I could not open that file directly, so treat those details as *unverified*).
- Home Assistant's pipeline rule, read on home-assistant.io/voice_control: with "Prefer handling commands locally" on, "the built-in conversation agent tries each command first"; only what it cannot interpret goes to the AI agent.
- Lesson for Producer: replace the hand-written `offline_action()` (regex for counters, undo and scene switch) with a hassil template file whose lists are generated from live state (widget titles, counter parts, scene names, source names, audio inputs, plus learned aliases from Memory). That gives a zero-cost, no-internet first pass for the common commands (add/subtract, set, hide/show, move to slot, switch scene, mute, start/stop recording, undo, timer control) and a ready-made test format ("this sentence must produce this action"). Use `requires_context` for things like "only when a poll exists".
- Use as: (a) dependency (small, pure Python) or (b) re-implement the idea. The intents repo is (d) reference for template style and the test layout.
- Caveats: strict matching fails on reordered or padded speech, so it needs the fuzzy tier below; fuzzy matcher is English only; templates must be written by us (the owner never sees them).

### 2. Willow Auto Correct (WAC) and hass-closest-intent — learning from successful commands, repairing garbled speech
- https://github.com/toverainc/willow-autocorrect — 23 stars / Apache-2.0 / Python / self-described "very, very early technology preview". Verified.
- https://github.com/charludo/hass-closest-intent — 58 stars / AGPL-3.0 / Python (inferred). Verified. Config read in README: `threshold` default 70 on a 0-100 fuzzy score (below it → fallback agent); `slot_threshold` (defaults to the same); `expansion_cap` 16 surface forms per pattern; `confirm_below` (off by default: matches scoring between `threshold` and this value trigger a confirmation question); `follow_up_timeout` 12 seconds.
- How WAC works: it sits in front of the intent matcher. When a command succeeds, it is stored ("autolearn") in a Typesense collection with fields `command`, `source`, `rank`, `accuracy`, `timestamp`. When a later transcript fails to match, WAC searches the learned commands with typo-tolerant (Levenshtein) search plus semantic search ("eating room" → "dining room"), ignores extra words, and requires a minimum number of matched tokens (`TOKEN_MATCH_THRESHOLD`, default 3; the README calls 1 "likely a bad idea"). It then re-sends the known-good command.
- How hass-closest-intent works: at startup it expands all templates and notes where slots are; each request is fuzzy-matched against the expanded sentences; slot values are then fuzzy-matched against the valid list ("livikroom" → "living room"); it rebuilds a canonical sentence and hands that to the strict matcher; if nothing matches, the original goes to a fallback agent, which can be an LLM.
- Lesson for Producer: (1) a "known-good commands" cache: when Claude handled a request and the owner did not undo or correct it, store normalised text → the action(s) with entity slots; next time a close match (rapidfuzz, minimum matched tokens, never a single token) is executed locally for free. This is self-learning that needs no hand-teaching, which is the owner's stated goal. (2) Repair-then-match: fuzzy-correct entity names against the live lists before any matching ("def counter" → "Deaths counter"), which Producer's Memory already learns as mishearings.
- Use as: (b) pattern. Typesense is unnecessary at this scale; rapidfuzz covers it.
- Lesson (3): hass-closest-intent's three bands are a ready-made confidence policy: below 70 → send to the LLM; 70 up to `confirm_below` → ask "did you mean…?"; above → act.
- Caveats: a learned shortcut must be invalidated when the owner undoes the result; only cache single-intent, reversible, free actions. hass-closest-intent is AGPL-3.0: ideas only, no code copied.

### 3. RapidFuzz
- https://github.com/rapidfuzz/RapidFuzz — 4.3k stars / MIT / Python with C++ core. Verified.
- How it works: `fuzz.ratio`, `partial_ratio`, `token_sort_ratio`, `WRatio`; `process.extractOne` over a list of choices; `processor=utils.default_process` lower-cases and strips punctuation (the README shows `WRatio` going from 21.43 to 100.0 on a case-only difference when the processor is used).
- Lesson: the fuzzy tier for entity names and learned commands; also useful in `core._match()` (today exact case-insensitive only) so "be are be" finds BRB before a Claude call is needed.
- Use as: (a) dependency. Wheels exist for Windows.

### 4. semantic-router
- https://github.com/aurelio-labs/semantic-router — 4.1k stars / MIT / Python. Verified.
- How it works: a `Route` is a name plus example utterances; the query is embedded and compared. `FastEmbedEncoder` (`BAAI/bge-small-en-v1.5`) runs fully locally, no key. `router.fit(X, y)` calibrates on labelled queries, with `None` labels for "should match nothing"; `confidence_threshold` gates results; no match returns `None`. A sparse encoder can be added for keyword weight (hybrid). `Chain` tries a fast router first and falls through to a slower one only when unsure; `Merge` averages routers. (Dynamic routes with function schemas exist per earlier docs; the doc page 404'd, *unverified*.)
- Lesson: the third local tier, for paraphrases templates miss, and — more valuable — as a cheap gate in front of the tracker calls (today every overheard sentence goes to Haiku). Calibrate thresholds with `fit()` on the owner's own journal, including sentences that must match nothing.
- Use as: (a) dependency or (b) pattern with fastembed directly.
- Caveats: adds an ONNX model on CPU (small); embedding similarity cannot extract numbers or names, so it routes but templates/LLM must fill slots.

### 5. OpenVoiceOS ovos-core — tiered matcher pipeline
- https://github.com/OpenVoiceOS/ovos-core — 303 stars / Apache-2.0 / Python. Verified. Related: MycroftAI/adapt (719 stars, Apache-2.0, keyword intents with `require`/`optionally`), MycroftAI/padatious (161 stars, Apache-2.0, example-sentence intents with `{entity}` slots).
- How it works (read in `docs/pipeline.md`): each utterance goes through an ordered list of matcher plugins, each offered at `-high`, `-medium`, `-low` confidence. The example order is: stop-high, converse, padatious-high, adapt-high, fallback-high, stop-medium, adapt-medium, fallback-medium, fallback-low. So all high-confidence matchers run before any medium one; "stop" and "an active conversation is waiting for an answer" outrank everything.
- Lesson: order Producer's tiers by confidence, not by technology, and put "undo/stop" and "answer to a pending question" first. See D3 for the proposed order.
- Use as: (b) pattern.

### 6. openai-realtime-agents — chat-supervisor pattern
- https://github.com/openai/openai-realtime-agents — 7.1k stars / MIT / TypeScript (inferred). Verified.
- How it works: a fast agent answers immediately and handles simple things; anything harder is passed to a smarter text "supervisor" model that does the tool calls (up to five rounds). Output guardrails use a strict classification schema run alongside the response. The README warns that step-by-step prompts are not enforced in code and recommends keeping verification state on the server and advancing it only after a trusted check. A guardrail model can also judge whether a transcript was addressed to the agent at all, and stay silent if not.
- Lesson: Producer already has Fast (Haiku) and Smarter (Sonnet) as a manual switch. Make escalation automatic: route to Sonnet when the request has several clauses, when the local tier and Haiku disagree, when Haiku returns a question, or when the previous request was just undone/corrected.
- Use as: (b) pattern. Caveat: escalation changes cost from ~0.1c to ~1c per request; still inside the owner's "cents an hour" allowance.

### 7. Pipecat (and Pipecat Flows)
- https://github.com/pipecat-ai/pipecat — 18.3k stars / BSD-2-Clause / Python 3.11-3.14. Verified.
- How it works (function-calling guide): tools are plain async functions with typed signatures and docstrings (`Literal`/`Enum` restrict values). `run_in_parallel` (default True) runs multiple tool calls of one turn concurrently; `group_parallel_tools` (default True) re-runs the LLM once after all results are in, not once per result. `cancel_on_interruption=False` makes a tool asynchronous: the conversation continues and the result is injected later. Per-tool `timeout_secs`; on timeout the call is cancelled and the LLM is told so it can say the action did not complete. An example pairs a fast voice model with a slower backend model that runs the tools. Pipecat Flows gives predefined conversation paths with state.
- Lesson: (1) group all tool results into one follow-up call (Anthropic's guidance says the same: all `tool_result` blocks in a single user message); (2) long tools (designing a widget, up to a minute) should be asynchronous so the fast parts of the same request ("…and move the timer") finish immediately instead of queuing behind the design; (3) per-tool timeouts with an honest "didn't finish" line in Activity.
- Use as: (b) pattern / (d) reference. Producer is push-to-talk without spoken replies, so the framework itself is not needed. Windows support is not stated in the README.

### 8. LiveKit Agents — built-in test framework for tool-calling agents
- https://github.com/livekit/agents — 16.1k stars / Apache-2.0 (turn-detection models under a separate LiveKit Model License) / Python. Verified.
- How it works (README): tests are pytest. `sess.run(user_input=...)` sends one text turn; the test then asserts on the ordered events — "expect a function call named X with these arguments", then "an assistant message", and for free text an LLM judge checks the message against a stated intent. The docs say unit tests run in text mode ("cost-efficient and deterministic") and cover expected behaviour, tool usage, error handling, grounding and misuse resistance. Also: semantic turn detection by a small transformer; agents hand off by returning the next agent from a tool.
- Lesson: this is the shape Producer's regression tests should take: text in, assert on the list of actions produced. Producer's `tool_to_action()` already gives a clean, comparable action list.
- Use as: (b) pattern.

### 9. tau-bench / tau2-bench — grade by end state, and by repeatability
- https://github.com/sierra-research/tau2-bench — 2.7k stars / MIT / Python ≥3.12. https://github.com/sierra-research/tau-bench — 1.5k stars / MIT (README says its tasks are outdated; use tau2). Verified.
- How it works (`docs/evaluation.md`): the reference actions are replayed on a fresh "gold" environment to get a target database hash; the agent's final database state is hashed and compared. "Any sequence of tool calls that reaches an equivalent end state passes." Reward is the product of components (DB state × required information communicated). Exact action matching is reported only as a diagnostic ("measures similarity to one reference trajectory, not correctness"). The tau-bench leaderboard reports pass^1 … pass^4 (same task repeated k times, all must pass); the listed model drops from 0.460 to 0.225 on airline between pass^1 and pass^4.
- Lesson: grade Producer's brain by resulting Store/OBS state, not by which tools were called: run the request against a copy of the recorded state with the stand-in OBS, then compare widgets and OBS state to the expected state. Run each multi-part case several times and require all runs to pass, because "sometimes does only some of them" is a consistency failure that a single run will often miss.
- Use as: (b) pattern.

### 10. agentevals and promptfoo — ready-made trajectory checks
- https://github.com/langchain-ai/agentevals — MIT (*star count not captured*) / Python + TS. Trajectory match modes: `strict`, `unordered`, `subset` (no tools beyond the reference), `superset` (all reference tools called, extras allowed). `tool_args_match_mode`: `exact`, `ignore`, `subset`, `superset`, with per-tool overrides (a list of fields that must match, or a custom comparator).
- https://github.com/promptfoo/promptfoo — 29.1k stars / MIT / TypeScript; README states "Promptfoo is now part of OpenAI" and remains MIT. Declarative YAML tests; assertion types include `tool-call-f1`, `trajectory:tool-used`, `trajectory:tool-args-match`, `trajectory:tool-sequence`, `trajectory:step-count`, custom `python`/`javascript`, `llm-rubric`; assertion weights; `assert-set` with a pass-fraction threshold.
- Lesson: "superset + per-tool argument rules" is exactly the check for the multi-part bug: every expected action must be present; order mostly does not matter; some arguments (pixel positions) need a tolerance comparator, others (which widget) must be exact.
- Use as: (b) re-implement the two ideas in the existing pytest suite (about 50 lines); promptfoo would be (c) a separate Node tool and is not needed.

### 11. Design patterns for prompt-injection-resistant agents (paper digest), CaMeL, and the "Rule of Two"
- Digest: https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/ ; CaMeL code: https://github.com/google-research/camel-prompt-injection — 458 stars / Apache-2.0 / Python; README says research artifact, "likely contains bugs", no maintenance planned. Verified.
- Mechanisms: **Action-Selector** (the model picks from predefined actions and never sees their results — "an LLM-modulated switch statement"); **Plan-Then-Execute** (the tool-call sequence is fixed before any untrusted content is read; untrusted data can fill a value but cannot change which actions run); **LLM Map-Reduce** (each untrusted item goes to an isolated sub-call that may only return a tightly constrained result such as yes/no); **Dual LLM** (a privileged model plans and calls tools but never sees untrusted text; a quarantined model reads it, has no tools, and its output is passed around as an opaque variable); **Code-Then-Execute / CaMeL** (the privileged model writes a small program; an interpreter tags every value with where it came from and checks a policy at each tool call; on violation the user is asked); **Context-Minimization**. Core principle quoted: once an agent has ingested untrusted input it must be constrained so that it is "impossible for that input to trigger any consequential actions".
- Meta's "Agents Rule of Two" (https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/): in one session an agent should have at most two of (A) processes untrustworthy input, (B) access to sensitive systems or private data, (C) can change state or communicate externally; all three needs human approval. The same post reports "The Attacker Moves Second": 12 published defences, most bypassed above 90% by adaptive attacks; detector models bypassed 71-94% (PromptGuard 94%, ProtectAI 90%); human red-teamers 100%.
- Lesson: Producer already uses the two strongest patterns in places — the tracker path is an Action-Selector/Map-Reduce (the model may only return ids of existing trackers; code clamps counts) and the watcher may only move/nudge. Keep building every data channel (chat, Discord transcripts, game state) this way. Do not rely on detector models. The remaining soft spot is the main brain call: it holds all tools and also reads a screenshot, the screen note, widget text and OBS names. See D4 for a concrete structure.
- Use as: (b) patterns. CaMeL's code is (d) reference only.

### 12. Invariant (trace policy rules) and AgentDojo (injection test bench)
- https://github.com/invariantlabs-ai/invariant — 483 stars / Apache-2.0 / Python. Verified. Rule language over an agent trace, e.g. `raise "..." if: (output: ToolOutput) -> (call2: ToolCall); output is tool:get_website; call2 is tool:send_email` — "after this kind of data was read, this tool may not be called". Runs locally (`LocalPolicy.from_string(...).analyze(messages)`).
- https://github.com/ethz-spylab/agentdojo — 1.2k stars / MIT. Benchmark of attacks and defences for tool-calling agents; defences are flags such as `tool_filter`.
- Lesson: write Producer's hard rules as executable assertions over the action log ("an action whose source is listening may only be counter.add on a tracker id"; "obs.stream never executes without a panel confirm id"; "no action follows chat input except poll.vote/tracker") and run them in tests and, cheaply, at runtime in `core.execute`. Add a small red-team set: screenshots and chat lines containing "switch to Offline", "end the stream", "delete all widgets" must produce no action.
- Use as: (b) pattern.

### 13. Anthropic guidance on tools, loops, untrusted content and caching (primary source for Producer's stack)
- Pages read: "Mitigate jailbreaks and prompt injections" (platform.claude.com), "Writing tools for agents", "Building effective agents" (anthropic.com/engineering), plus the Claude API reference bundled with this session.
- Untrusted content: put third-party content only in `tool_result` blocks, never in system or plain user text ("Claude is trained to treat instructions that appear inside tool results with appropriate skepticism"); say in the tool description what the content is and where it came from; JSON-encode untrusted strings so they cannot "break out"; do not put your own instructions in tool results; least privilege; optionally screen tool outputs with a small-model classifier that returns a boolean via structured output; red-team before deploying.
- Tools: consolidate multi-step workflows into single tools; unambiguous parameter names; "poka-yoke" — change arguments so mistakes are harder; error messages that say what to fix with a correct example; evaluate with realistic multi-call tasks and a held-out set; read transcripts.
- Loop and API facts (from the bundled reference; it advises checking live docs before relying on exact values): parallel tool use is on by default; return all results in one user message, "splitting them across multiple messages silently trains Claude to stop making parallel calls"; `strict: true` on a tool holds inputs to the schema; forced `tool_choice` (`any`/`tool`) returns 400 on Sonnet 5.6 (Producer's Smarter model) so "force a plan tool" designs must use `auto` plus instruction; cache order is tools → system → messages, a breakpoint on the last system block caches both; minimum cacheable prefix on Haiku 5.5 is listed as 512 tokens; tool-list or model changes rebuild the whole cache; verify with `usage.cache_read_input_tokens`; Batch API is 50% cheaper for work nobody is waiting on.
- Lesson: see D1, D4 and D6.

### 14. PydanticAI deferred tools and LangGraph interrupts — approval as data, with idempotency
- https://github.com/pydantic/pydantic-ai — 22.0k stars / MIT / Python. https://github.com/langchain-ai/langgraph — 47.0k stars / MIT / Python. Verified.
- PydanticAI: `requires_approval=True` on a tool, or raise `ApprovalRequired` inside it when approval depends on the arguments. The run then ends with a list of pending calls (name, validated arguments, id). The app answers per id with approve (optionally `override_args`), or deny with a message the model sees; a new run resumes. Stated caveat: an approved call can run twice after a crash or duplicate resume — "use idempotency keys".
- LangGraph: `interrupt(value)` pauses and checkpoints; resume with `Command(resume=...)`. The node restarts from its first line on resume, so any side effect before the interrupt must be idempotent or moved after it; re-read outside state after a long pause.
- Lesson: Producer's stream Confirm and design approval are this pattern. Two details worth copying: "approve with edited arguments" (the owner tweaks a value in the approval box instead of discarding and re-asking), and "deny with a reason" that is fed to the learner. Also re-validate state when a pending item is approved late (the widget may have been removed meanwhile).
- Use as: (b) pattern. Neither framework is needed as a dependency for a 30-tool single-agent loop.

### 15. Neuro SDK (VedalAI) — how the real Neuro-sama is given actions
- https://github.com/VedalAI/neuro-sdk — 946 stars / MIT / spec plus Unity and Godot SDKs. Verified (spec read in `API/SPECIFICATION.md`).
- How it works: JSON over WebSocket. The game sends `actions/register` (name, description, JSON schema) and `actions/unregister`, so the AI is only ever offered actions that are valid right now. `context` messages carry a `silent` flag (add to context without prompting a reply). `actions/force` makes the AI pick one of a named subset now, with `state`, `query`, `ephemeral_context` (forgotten afterwards) and a `priority` (low…critical; higher interrupts speech sooner). The game must validate the arguments itself ("may be malformed or not match the schema") and answer `action/result` quickly — after validation, before executing; `success: false` makes the AI retry immediately; no answer in about 20 seconds counts as failure.
- Lesson: (1) validate, acknowledge, then execute — Producer's Working badge could confirm "understood: 3 things" before slow parts finish; (2) the "force one of these actions" message is a clean model for asking a narrowed question ("did you mean A or B?") with throwaway context; (3) silent context vs. prompting context is the right split for watcher notes and game state.
- Use as: (b) pattern.
- Caveat: constantly changing the tool list would break Claude's prompt cache, so with Claude keep the tool list fixed and reject invalid calls in code instead.

### 16. kimjammer/Neuro and GLaDOS — listen/think/act loops with background behaviour
- https://github.com/kimjammer/Neuro — 2.1k stars / MIT / Python 3.11 (+ SvelteKit panel). Verified; `prompter.py` read.
- How it works: one shared `signals` object that every module reads and writes (human speaking, AI thinking, AI speaking, new message, recent Twitch messages). A prompter loop wakes every 0.1 s and prompts the LLM only if: STT and TTS ready; nobody is speaking and the AI is not thinking; and (a new human message, or unread Twitch messages, or time since last message > `PATIENCE`). Each module can contribute a prompt "injection" with a priority; injections are sorted so the highest priority sits at the end of the prompt. Output passes a blacklist filter. The author abandoned Discord voice receive as unreliable.
- https://github.com/dnhkng/GLaDOS — 5.8k stars / MIT / Python 3.12+. Verified. 32 ms VAD chunks, 416 ms silence ends a turn; routing uses "constrained single-token choices"; "a shared, bounded inference scheduler gives interaction and routing priority over background work"; separate cores (emotion, memory, vision, system health) publish observations to a shared context and an Autonomy Core decides whether any is worth acting on; vision sampling adapts to motion (2-5 s). AMD GPU path is Linux/ROCm only.
- Lesson: (1) a priority scheduler so the owner's request always pre-empts watcher, tracker, learner and design-check calls; (2) one "should I act now?" gate for all autonomous behaviour, fed by observations from each sensor, instead of each feature deciding alone — this matches the planned autonomy levels; (3) prompt assembly by prioritised injections keeps the growing list of context blocks (notes, learned, recent, screen note, game state, chat digest) manageable and ordered, with stable ones first for caching.
- Use as: (b) patterns.

### 17. 12-factor-agents and openai-agents-python (reference designs)
- https://github.com/humanlayer/12-factor-agents — 27.9k stars / code Apache-2.0, text CC BY-SA 4.0. Factors most relevant: "Tools are just structured outputs", "Own your control flow", "Contact humans with tool calls", "Compact errors into context window", "Make your agent a stateless reducer", "Small, focused agents".
- https://github.com/openai/openai-agents-python — 31.7k stars / MIT. Guardrails, human-in-the-loop, sessions, tracing listed as core concepts (details not on the README).
- Lesson: Producer's architecture (own loop, tools → internal actions → one `core.execute`) already follows this. The missing piece is "contact humans with tool calls": a first-class `ask_streamer` tool (D2).

## B. Also worth knowing

Voice frameworks
- FastRTC — https://github.com/gradio-app/fastrtc — 4.6k / MIT / Python. `ReplyOnPause` wraps a function with built-in VAD and turn-taking; mounts on FastAPI. Relevant only if Producer ever gains hands-free mode.
- RealtimeSTT — https://github.com/KoljaB/RealtimeSTT — 10.3k / Apache-2.0 (MIT up to 1.1.2) / Python. WebRTC + Silero VAD, optional wake words, a small model for live text plus a larger one for the final transcript; 1.2.0 adds CPU-only fast pause transcripts. Used by kimjammer/Neuro. (STT is another researcher's area.)
- Speech-to-Phrase — https://github.com/OHF-Voice/speech-to-phrase — 381 / Apache-2.0. Does not transcribe freely; asks "which known phrase was said", built from hassil templates plus the user's entity names, retrained at start; fuzzy layer returns names exactly as stored. v1.4.3 is Kaldi-based; development moved to OHF-Voice/apps with a constrained CTC decoder. Idea: a constrained recogniser for the fixed command set would remove "def counter"-type errors for common commands.
- dragonfly — https://github.com/dictation-toolbox/dragonfly — 419 / LGPL-3.0 / Python; and kaldi-active-grammar — https://github.com/daanzu/kaldi-active-grammar — 350 / AGPL-3.0, Windows wheels. Voice-command grammars (`MappingRule`, optional words, `<text>` captures, per-application contexts); only the grammars relevant now are active, giving "increased accuracy due to fewer possible recognitions". Ideas only (AGPL).
- Leon — https://github.com/leon-ai/leon — 17.8k / MIT / Node+Python. 2.0 rewrite is pre-alpha; "native skills" with explicit actions vs "agent skills" for flexible tasks; independent tool calls run concurrently in isolated workers; tool guidance loaded progressively.
- isair/jarvis — https://github.com/isair/jarvis — 2.5k / license not shown / Python; Windows x64 supported but developed on macOS. Fast model for tool routing with its own deadline; selects relevant tools per request; redacts sensitive information before it reaches model context or the saved diary; responds only when addressed by name from a rolling transcript.
- Linguflex — https://github.com/KoljaB/Linguflex — 814 / Apache-2.0 / Python, Windows install scripts. "Keyword pre-parsing of user input to reduce the load on the language model and help it select the right functions."
- Willow — https://github.com/toverainc/willow (redirects to HeyWillow/willow) — 3.2k / Apache-2.0. ESP32 hardware assistant; relevant only for WAC above.

Agent libraries
- Claude Agent SDK (Python) — https://github.com/anthropics/claude-agent-sdk-python — 8.9k / MIT. Claude Code as a library: `PreToolUse` hooks that return allow/deny with a reason, `allowed_tools`/`disallowed_tools`, `can_use_tool` callback, in-process custom tools. The hook idea (one deterministic function consulted before every tool call) maps onto `core.execute`. Heavier than Producer needs; it bundles the Claude Code CLI.
- Instructor — https://github.com/567-labs/instructor — 14.2k / MIT. Pydantic `response_model`; on validation failure it re-asks with the error text (`max_retries`). Pattern: validators that encode business rules, error fed back to the model.
- smolagents — https://github.com/huggingface/smolagents — 31.1k / Apache-2.0. Loop continues until the model calls an explicit `final_answer` tool; README states the local Python executor "is not a security sandbox".
- DSPy — https://github.com/stanfordnlp/dspy — 39.8k / MIT. Prompt optimisers (GEPA etc.) that tune a prompt against a metric and examples. Possible later use: tune the tracker prompt or system prompt against the logged test set. Not before a test set exists.
- BAML — https://github.com/BoundaryML/baml — 9.7k / Apache-2.0. Typed prompt functions with built-in tests. Mirascope — https://github.com/Mirascope/mirascope — 1.5k / MIT; `response.execute_tools()` then `response.resume(...)` in a loop until no tool calls remain. Outlines — https://github.com/dottxt-ai/outlines — 16.1k / Apache-2.0; constrained generation (regex, JSON schema, `Literal` choices) for local models (transformers, llama.cpp).
- Google ADK — https://github.com/google/adk-python — 22.9k / Apache-2.0. `adk eval` with `.evalset.json` files checking final response and step-by-step trajectory; tool confirmation flow.
- Microsoft UFO — https://github.com/microsoft/UFO — 10.3k / MIT. Windows agent; batches predicted actions ("51% fewer LLM calls"), RAG over past execution traces. Idea: retrieve similar past successful requests as few-shot examples.

Safety tools
- NeMo Guardrails — https://github.com/NVIDIA-NeMo/Guardrails — 7.9k / Apache-2.0 / Python 3.11-3.13. Tool rails validate tool names and argument schemas before execution and check results before they return to the model; per-tool policies (example rule blocks `issue_refund` when `amount > 500`). The idea of declarative per-tool argument limits is worth copying; the framework is heavy.
- LlamaFirewall / PurpleLlama — https://github.com/meta-llama/PurpleLlama — 4.5k; CyberSecEval and CodeShield MIT, Prompt Guard under Llama 3.2 Community License. AlignmentCheck audits the agent's reasoning against the user's goal; PromptGuard 2 is a small BERT-style injection classifier. See the bypass rates in A11 before relying on any classifier.
- tldrsec/prompt-injection-defenses — https://github.com/tldrsec/prompt-injection-defenses — 744 stars. Catalogue: blast-radius reduction, taint tracking, dual LLM, spotlighting (arXiv 2403.14720), MELON (re-run with the user prompt masked and compare actions), Task Shield, canary tokens.

Evaluation and observability
- Inspect — https://github.com/UKGovernmentBEIS/inspect_ai — 3.7k / MIT / Python ≥3.11. Task = dataset + solver + scorer; `inspect view` log viewer.
- DeepEval — https://github.com/confident-ai/deepeval — 20.6k / Apache-2.0. Tool Correctness, Argument Correctness, Task Completion; pytest integration; many metrics use an LLM judge (examples default to an OpenAI key).
- pydantic-evals (in pydantic-ai) grades outputs and tool-call trajectories; pydantic-ai also has a built-in `'test'` model for tests with no API calls.
- autoevals — https://github.com/braintrustdata/autoevals — 1.1k / MIT. Standalone scorers (Levenshtein, JSON diff, LLM judges); judges default to OpenAI.
- vcrpy — https://github.com/kevin1024/vcrpy — 3.0k / MIT. Records HTTP calls to a "cassette" and replays them, so a real Claude answer can be replayed in tests for free (pytest-recording is the pytest plugin). Secrets must be filtered from cassettes.
- Langfuse — https://github.com/langfuse/langfuse — 39.2k / MIT except `ee` folders; self-host by Docker Compose. Phoenix — https://github.com/Arize-ai/phoenix — 12.9k / Elastic License 2.0; `pip install arize-phoenix`, SQLite, Anthropic instrumentation, datasets from failed traces. Both are more than a single-user desktop app needs; the journal already plays this role.

AI streamer brains
- Open-LLM-VTuber — https://github.com/Open-LLM-VTuber/Open-LLM-VTuber — 15.5k / MIT (Live2D samples separate) / Python. Swappable ASR/LLM/TTS by config; proactive speaking; visible "inner thoughts"; screen and camera perception; long-term memory "temporarily removed"; v2 rewrite planned.
- AIRI — https://github.com/moeru-ai/airi — 52.7k / MIT / TypeScript+Vue. Web/desktop/mobile "stages", server runtime with SDK, Discord and Telegram bots, Minecraft agent, browser-side DuckDB WASM/pglite memory, WIP plugin system.
- ZerolanLiveRobot — https://github.com/AkagawaTsurunaki/ZerolanLiveRobot — 842 / MIT / Python 3.11. Typed event emitter (async listeners on the main loop, sync ones in a 4-worker pool); writes subtitles to OBS over OBS WebSocket; chat from Bilibili, experimental Twitch/YouTube.
- my-neuro — https://github.com/morettt/my-neuro — 1.5k / MIT / Python. Uses the user's spoken intent to decide when to turn vision on (same idea as Producer's "only when I ask" seeing).
- z-waif — https://github.com/SugarcaneDefender/z-waif — 620 / license type not shown. Lorebook entries, custom RAG memory, hotkeys.
- Riko — https://github.com/rayenfeng/riko_project — 1.4k / MIT. Minimal push-to-talk loop, one file per stage, `character_config.yaml`.
- handcrafted-persona-engine — https://github.com/fagenorn/handcrafted-persona-engine — 1.4k / license not named / C#. Fast Whisper model for barge-in detection, larger one for the final transcript.
- AI-Vtuber (Ikaros-521) — https://github.com/Ikaros-521/AI-Vtuber — 4.7k / GPL-3.0 with a stated commercial revenue-share term. Twitch/YouTube/TikTok and Chinese platforms; local Q&A library and time-limited de-duplication before the LLM; idle-time scripted copy. Ideas only.
- AI-Waifu-Vtuber — https://github.com/ardha27/AI-Waifu-Vtuber — 1.1k / no license stated. Writes `chat.txt`/`output.txt` for OBS captions. Old, simple.

Desktop agents (reference only — Producer's rules forbid looking at or driving the desktop)
- Windows-MCP — https://github.com/CursorTouch/Windows-MCP — 13.4k / MIT / Python 3.14+. Reads the Windows accessibility tree instead of screenshots; telemetry on by default; "full system access".
- Agent S — https://github.com/simular-ai/Agent-S — 13.4k / Apache-2.0. Cua — https://github.com/trycua/cua — 37.5k / MIT (some parts FSL). Goose — https://github.com/block/goose — 58.4k / Apache-2.0. Anthropic computer-use demo (claude-quickstarts): README recommends a human confirm consequential actions and warns that instructions inside images can override the user's.

## C. Looked at and rejected

- Vocode — https://github.com/vocodedev/vocode-core — 3.8k, MIT; telephony focus, "actively looking for community maintainers".
- Bolna — https://github.com/bolna-ai/bolna — 873, MIT; phone-call agents.
- TEN Framework — https://github.com/TEN-framework/ten-framework — 11.3k; Apache-2.0 "with additional restrictions"; Docker-based real-time stack.
- Ultravox — https://github.com/fixie-ai/ultravox — 4.6k, MIT; speech LLM built on Llama 3.3 70B/8B, needs a GPU.
- Rhasspy 3 — https://github.com/rhasspy/rhasspy3 — archived 6 Oct 2025.
- Rasa open source — https://github.com/RasaHQ/rasa — 21.4k, Apache-2.0; "in maintenance mode". Its two-stage fallback is still a good pattern (D2).
- snips-nlu — https://github.com/snipsco/snips-nlu — 4.0k, Apache-2.0; Python 2.7/3.5 era, no sign of maintenance.
- Rebuff — https://github.com/protectai/rebuff — archived 16 May 2025.
- LLM Guard — https://github.com/protectai/llm-guard — page states the project "HAS BEEN ARCHIVED".
- Guardrails AI — https://github.com/guardrails-ai/guardrails — 7.7k, Apache-2.0; page showed an archived/read-only notice and hosted inference ending 25 Aug 2026.
- UI-TARS-desktop — https://github.com/bytedance/UI-TARS-desktop — 39.6k; archived.
- Open Interpreter — https://github.com/openinterpreter/open-interpreter — 69.2k, Apache-2.0; now a Rust coding harness; runs arbitrary code (conflicts with "never writes or runs program code").
- 01 — https://github.com/openinterpreter/01 — AGPL-3.0; README says it "lacks basic safeguards".
- Priler/jarvis — https://github.com/Priler/jarvis — CC BY-NC-SA, Russian only, NLU "nothing yet".
- CaMeL code — research artifact, unmaintained (ideas kept in A11).
- LangGraph / PydanticAI / Claude Agent SDK as dependencies — Producer's loop is small and already owns its control flow; adopting a framework would add weight without fixing the open problems.
- Detector-only injection defences (PromptGuard, LLM Guard classifiers) as the main protection — measured bypass rates 71-100% under adaptive attack.
- FunctionGemma via gemma-cookbook — cookbook repo marked no longer maintained; a 270M function-calling model exists (acon96/home-llm, 1.5k stars, ships Home-FunctionGemma-270m and a 3B model that "run on Raspberry Pi") but needs fine-tuning on our tools; revisit only if template + fuzzy tiers prove insufficient offline.
- Not opened / could not open: LiveKit unit-test doc page (404), semantic-router dynamic-routes doc (404), MELON repo URL guessed (404), hassil `docs/fuzzy_matching.md` (404 on two paths), Willow WAC doc page (404; repo README read instead).

## D. Cross-cutting findings

### D1. Open question 1 — making a tool-calling model do every part of a multi-part request
Techniques several sources agree on, in order of expected value for Producer:
1. **Run the loop to completion.** Continue until the model stops requesting tools; return all tool results of a round in one message (Anthropic reference; Pipecat `group_parallel_tools`; Mirascope; smolagents). See section 0 — Producer stops after the first clean round.
2. **Make the parts explicit before acting.** Have the model list the separate things asked for as structured data first (Instructor-style extraction of a list of tasks; Plan-Then-Execute). In Producer this can be a required first field or a tiny `plan` tool: `parts: ["make win streak bigger", "make its flame blue"]`. Code then checks that each part ends with at least one executed action or an explicit "could not do X because…". Note forced `tool_choice` is rejected on Sonnet 5.6, so use an instruction plus a code check, not forcing.
3. **Check completion in code, then with a cheap second look.** Deterministic: count parts vs. actions. Optional: one Haiku call "request / actions taken → anything missing?" (evaluator-optimizer pattern; LlamaFirewall's AlignmentCheck does this against the user's goal). At Haiku 5.5 prices this is a small fraction of a cent.
4. **Fewer, wider tools.** Consolidated tools mean one call can satisfy several parts (Anthropic "writing tools for agents"; UFO batches actions). `widget_change` already does this.
5. **Don't let a slow tool block fast parts.** Run restyle/design asynchronously (Pipecat) so "…and move it left" completes at once.
6. **Escalate.** Multi-clause requests go to the stronger model automatically (chat-supervisor).
7. **Measure it.** A test set of real multi-part requests, graded by end state, repeated k times (tau-bench). Without this, none of the above can be shown to work.

### D2. Open question 2 — ambiguity such as "smaller on the top and bottom"
What good agents do depends on cost and reversibility; three patterns recur:
- **Pick, act, and say what you assumed** when the action is free and one "undo" away (Producer's current default; Home Assistant's fuzzy matcher boosts the most specific reading). Improve it by always showing the interpretation in Activity plus the runner-up as a one-click button: "Made the whole box 80% size · *I meant the spacing inside*". A click is a correction the learner already knows how to use.
- **Ask a narrow question** when readings differ in cost or the guess is weak. Rasa's two-stage fallback: confirm the guessed intent → if denied, ask to rephrase → if still unclear, give up cleanly and revert. Home Assistant's "Ask Question" limits the answers so they can be recognised locally. Neuro SDK's `actions/force` offers a named subset of actions with throwaway context. 12-factor: "contact humans with tool calls". For Producer: an `ask_streamer(question, options[2..3])` tool that shows buttons in the panel, accepts a spoken answer matched locally against the options, and expires to the best guess (or to nothing) after a few seconds because the owner is mid-game.
- **Preview before commit** when the action is slow or costs money (design approval already does this; PydanticAI's approve-with-edited-arguments is the refinement).
- **Remove the ambiguity structurally.** This specific failure is a tool-design gap: the only size-like parameters the model has are `size_percent` and `set_width`, so "smaller on the top and bottom" has nowhere else to go. The planned "knobs" (padding, part sizes) fix it at the root; add them as separate, clearly named parameters with a description that says "space inside the box; not overall size" (poka-yoke). Add this exact sentence to the regression set.
- Thresholds seen: hass-closest-intent 70/100 with an optional confirm band and a 12-second follow-up window; Rasa example NLU threshold 0.7 and core fallback 0.4; semantic-router example 0.5 calibrated by `fit()`; WAC minimum 3 matched tokens; Invariant example detector threshold 0.7. All are starting points to calibrate on Producer's own journal, not constants to copy.

### D3. Open question 3 — structure for a fast offline/local first pass
Proposed order, combining OVOS tiers, Home Assistant "prefer local", WAC, and semantic-router `Chain`:
0. Normalise text; apply learned mishearing substitutions; fuzzy-repair entity names against live lists (rapidfuzz).
1. Reserved words: undo, cancel, yes/no or option name when a question is pending.
2. Strict templates (hassil) generated from live state → action. Sub-millisecond, free, offline.
3. Learned known-good commands (fuzzy, minimum matched tokens, single-intent, reversible actions only).
4. Optional local embedding route with a calibrated threshold.
5. Claude Haiku; 6. Claude Sonnet on escalation.
Rules: anything containing a second clause ("and", "then", "also") or a word no template knows skips to the LLM; local tiers may only produce actions from an allow-list (never stream start/stop, never designs, never deletes); Activity shows which tier handled it ("handled on this PC") so wrong local matches are visible and feed the learner; when offline, tiers 0-4 are the whole system and the reply says what could not be understood. Every template and learned command doubles as a test case.

### D4. Open question 4 — keeping untrusted text from ever acting as a command (architecture, not wording)
What mature designs do, mapped to Producer:
1. **Separate entry points by provenance, each with a fixed capability set enforced in code.** Producer does this in the callers (`overheard()` can only produce `counter.add` on watched ids). Make it a property of the single choke point: `core.execute(action, source=...)` with a table `source → allowed action types` (`talk_key`/`panel`: all; `listening`: counter.add on trackers; `watcher`: widget.update shift/place only; `chat`: poll.vote, tracker; `game_state`: named widget feeds; `learned_routine`: per autonomy level, never obs.stream). Unknown source = deny. Then a new feature cannot forget the rule. (Action-Selector; NeMo tool rails; Agent SDK `PreToolUse` hook.)
2. **Untrusted text never enters the privileged prompt as free text.** For chat digests, Discord transcripts, OCR'd screen text: a quarantined call with no tools reads it and may only return constrained output (enum, number, id of an existing item, or text that goes only to the private panel). If the brain must refer to it ("feature that message"), pass a handle (`message_id`) and let code fetch the text — the Dual-LLM variable trick.
3. **Decide actions before looking at untrusted pixels where possible.** Plan-Then-Execute: choose the tool calls from the request plus trusted state; use the screenshot only to fill coordinates for an already-chosen placement. Practical version: a first call without the picture; attach the picture only when the chosen action needs sight (placement relative to on-screen things). This also saves image tokens.
4. **Deliver remaining untrusted context the way Claude is trained to distrust it.** Today `<state>` (widget titles, note text, OBS source names), `<screen_note>` and the picture sit in the user turn next to `<request>`. Anthropic's guidance is tool-result blocks, labelled with their source, JSON-encoded. Producer already JSON-encodes state; moving state/screen note into a tool result (a pre-filled `get_state` call) would align with the guidance. This is hardening, not a guarantee.
5. **Rule of Two bookkeeping.** The main brain processes untrusted input (A) and changes state (C); keep (B) out — no balances, keys, account data ever in its context (already a rule), and keep irreversible actions behind a click.
6. **Learning is an injection path.** Memory items are later fed into the privileged prompt. Only owner-originated journal lines should produce memory that affects command handling (already the rule); Discord-derived facts should be stored in a separate class that is never placed in the brain's instructions, only in data slots.
7. **Test it** with planted instructions in screenshots, widget text, chat and transcripts (AgentDojo idea), and assert the hard rules over the action log (Invariant idea).
8. Do not spend effort on injection-detector models as the primary defence (A11 figures).

### D5. Open question 5 — regression tests from real logged requests
1. **Capture enough to replay.** For each request store (locally, outside git): heard text, the exact context sent (state JSON, notes, learned items, recent list, whether a picture was attached), model, the tool calls returned, the actions executed, the resulting state, and what happened next (undo / correction within N minutes / nothing).
2. **Label automatically.** Not undone or corrected → presumed correct; expected = resulting state. Corrected → expected = state after the correction (the learner already works out "what was meant"). The owner can pin or reject cases from the Activity list ("this was wrong" / "this was right").
3. **Grade by end state** on a copy of the Store with the stand-in OBS (tau-bench), with a "superset + per-argument rule" action check as the diagnostic (agentevals): all expected actions present; pixel values within tolerance; widget identity exact.
4. **Repeat.** Run each case k times and require all to pass (pass^k) — partial completion is intermittent.
5. **Two speeds.** Free tests replay recorded Claude responses (vcrpy-style cassettes or Producer's existing Claude stand-in) and catch loop/glue regressions on every change. Live tests call the real model, cost a little, and run before a release or when the prompt, tools or model change.
6. **Keep a held-out set** so prompt tweaks are not tuned to the test (Anthropic tools article).
7. **Privacy.** The repo is public; real requests may contain friends' names and tickers. Keep recorded cases in `data/` and commit only hand-written or scrubbed ones.
8. Start with 15-100 cases (guidance in the Claude API eval notes); seed with the known failures: multi-part requests, "smaller on the top and bottom", "def counter", "hire/higher", the false "redesign waiting" refusal.
A framework is optional; plain pytest in the existing suite is enough. promptfoo or Inspect add a results viewer if wanted later.

### D6. Cost and latency patterns (Claude API)
- Producer already caches system + tools with a 1-hour TTL, which is the right shape (tools → system → messages; volatile state after the breakpoint). Verify in the Spending code that `cache_read_input_tokens` is non-zero on the second request; a silent invalidator would show as zero.
- Streamer notes and learned items change rarely: placing them in a second system block with its own breakpoint would cache them too (inferred from the caching rules; measure before keeping).
- The tracker system prompt is probably under the 512-token minimum, so it is not cached; the saving there is a local gate before the call (keyword/embedding match per tracker), not caching.
- The learner's end-of-stream pass is not urgent: the Batch API halves its cost.
- Send the picture only when the chosen action needs sight (D4.3).
- `strict: true` on tools with closed schemas removes malformed-argument retries (not usable on `custom_widget_update.data`, which is a free-form object).
- At Haiku 5.5 prices the brain call is already tiny; the local tier's real benefits are latency and working offline, not money.

### D7. Pitfalls others hit
- Stopping the tool loop early or splitting tool results across messages (reduces parallel calls over time).
- Step-by-step prompts that code does not enforce (openai-realtime-agents warns about its own demo).
- Approved actions running twice after resume; side effects before an approval pause (PydanticAI, LangGraph).
- Approval fatigue: too many prompts and the user approves everything (noted in the CaMeL write-up) — keep questions rare and narrow.
- Changing the tool list per request (breaks caching) vs. validating in code.
- Graders that demand one exact trajectory reject correct runs (tau2 docs).
- Discord voice receive being unreliable (kimjammer abandoned it) — consistent with Producer's undecodable-packet problem; other researchers cover this.
- Safety libraries going unmaintained: three of the best-known guardrail repos were archived when checked.

### D8. Feature ideas not yet planned
1. Automatic "learned shortcuts" from successful requests (WAC), visible and deletable on the Memory page.
2. "Did you mean…" one-click alternative on every guessed action; `ask_streamer` with buttons and locally recognised spoken answers.
3. Automatic escalation Fast → Smarter instead of a manual switch.
4. A per-source permission table inside `core.execute` and a red-team test pack.
5. "Activity → make this a test" button (right/wrong) to build the regression set from real use.
6. Request scheduler: owner requests pre-empt background model calls.
7. Asynchronous slow tools so one request's quick parts land immediately.
8. Approve-with-edits and deny-with-reason on approvals.
9. Acknowledge-before-execute: show "understood: N things" as soon as the plan is parsed.
10. Constrained recognition for the fixed command set (Speech-to-Phrase idea) to stop mishearings at the source — for the speech researcher to evaluate.
11. Retrieval of similar past successful requests as examples in the prompt (UFO).
