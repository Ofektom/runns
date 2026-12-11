# Spec · AI on free providers (replace Anthropic and Deepgram), template brand, market names

Status: **Approved** by the founder on 11 Dec 2026 (with the §6 defaults)
Prompt: `ai-free-providers`, received 11 Dec 2026 (founder decisions 10 and 11 Dec 2026)
Branch: `feat/ai-free-providers` (from `dev` after the 4B merge) → PR into `dev`
Design inputs: system design §3 (AI row), §4 "How markets and places are named" and "Rules for every template", §11 "AI providers for the MVP"

## 1. Goal

Every AI use in the app runs on free providers that need no card: Groq first, Cloudflare Workers AI second, Gemini only if its key is set. Each call falls back to the next provider on a 429, a timeout, a 5xx or an invalid answer. With every provider off or exhausted, the app still works on rules alone. Anthropic and Deepgram are removed.

Done when, in production with only free keys set:
1. a typed list is matched by Groq;
2. a photo of a handwritten list is read by Groq vision;
3. a WhatsApp agent's proof code is read by Groq vision;
4. a voice note is transcribed by Groq Whisper;
5. each of these falls back to the next provider on a 429 or an error;
6. with every provider off, the app still works on rules alone;
7. `ai_usage` shows each call, failed ones included, with its provider and outcome.

The same PR also covers the `agent_new_job` template parameters (order code, near, fee, items), the `near` label, and market `community` / `proper_name`.

## 2. Scope

In scope:
- Part A: `OpenAICompatParser`, `OpenAICompatSpeech`, `ChainParser`, `ChainSpeech`, configuration, start check, removal of Anthropic and Deepgram, privacy, `ai_usage` per attempt, the admin **AI usage** page (board `admin-ai-usage`), tests.
- Part B: `agent_new_job` parameters, `whatsapp.brand_name`, one `near` label for all three offer surfaces, the brand-literal test.
- Part C: markets `community` + `proper_name`, display name, place search over markets, no "market gate" wording or data.

Out of scope:
- The intelligence-layer features (§11 stages 1 and 2: photo freshness check, rule questions, `decision_log`). They will reuse this adapter later.
- Paid tiers, and any change to `pricing.ai_cost_kobo` in the service fee (it stays a setting; the founder can lower it).
- New templates. Only `agent_new_job` exists in code today.
- Editing wireframes (they show "Gate B"; see §6).

## 3. Design

### Part A · AI providers

#### A1. `OpenAICompatParser` (`parsing/openai_compat.py`, implements `ParserProvider`)

One class, configured per provider by a `ProviderConfig`: `name`, `base_url`, `api_key`, `text_model`, `vision_model` (None means no images), `json_schema` (whether `response_format: json_schema` is supported, else `json_object`), `max_images`.

- Plain `httpx` POST to `{base_url}/chat/completions`. No SDK, no retries inside the adapter (the chain is the retry).
- `map_lines`: the system prompt and the masked request (unchanged `SYSTEM_PROMPT` and `LlmRequest.prompt()`), answer validated with `LlmAnswer.model_validate_json`.
- `read_list`: JPEG pages as `data:image/jpeg;base64,…` parts with `VISION_PROMPT`, validated with `ReadAnswer`. `parse.pdf_max_pages` is 3, under Groq's 5-image limit; a provider whose `max_images` is lower gets the pages in batches and the lines joined, confidence the lowest.
- `read_code`: one image with `CODE_PROMPT`, validated with `CodeAnswer`. The confidence is kept, so a photo below `whatsapp.code_min_confidence_pct` still goes to Photos to check, as today. A code that isn't three digits reads as `None`.
- The JSON schema is also written into the prompt, since `json_object` mode needs it there. Temperature 0.
- Outcomes, raised as `LlmUnavailable(reason, attempts)`: HTTP 429 → `rate_limited`; timeout or connection error → `timeout`/`error`; 5xx or other non-200 → `error`; a body that isn't valid JSON or fails the model → `invalid`.
- Token counts come from the response's `usage` (all three providers return it); 0 when it's missing.

Provider defaults (models are env settings, not code; **checked on console.groq.com and the Cloudflare and Gemini model lists when I build**, they change often):

| Provider | Base URL | Text | Vision | Speech |
| --- | --- | --- | --- | --- |
| groq | `https://api.groq.com/openai/v1` | a current Llama or GPT-OSS text model | Llama 4 Scout (vision) | `whisper-large-v3-turbo` |
| cloudflare | `https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1` | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | a vision model on Workers AI (Llama 4 Scout) | `@cf/openai/whisper-large-v3-turbo` |
| gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | a current Flash model | same model | not used |

#### A2. `OpenAICompatSpeech` (`parsing/speech.py`, implements `SpeechProvider`)

- Groq: multipart POST to `{base_url}/audio/transcriptions` with the Ogg/Opus file, `model`, `response_format=verbose_json`, `temperature=0`, and `prompt` = the existing key terms (market words from `local_keyterms`) joined by commas, trimmed to Whisper's 224-token prompt limit.
- Cloudflare: its OpenAI-compatible endpoint covers chat only, so speech uses the Workers AI run endpoint (`/ai/run/@cf/openai/whisper-large-v3-turbo`, base64 audio, same `initial_prompt`). It is the same class with a `style="cloudflare"` request builder, not a separate provider.
- Mapping to `Transcript`: `text`; `language` normalised to an ISO code ("english" → "en"); `language_confidence` = None (Whisper gives none; `judge()` already skips the check when None); `confidence` = exp of the duration-weighted mean `avg_logprob` of the segments, lowered to 0 when `no_speech_prob` is high on every segment; `seconds` from the response, else the Ogg duration.
- `judge()`, `speech.max_seconds` and the Ogg duration check stay as they are. `transcribe_voice` is unchanged apart from recording attempts.
- Whisper has no `language` lock on purpose: a Yoruba or Ibibio note must be detected as not English and get "please type your list" (rule 16).

#### A3. `ChainParser` and `ChainSpeech` (`parsing/chain.py`)

- Built from three ordered lists: `AI_TEXT_CHAIN` (map_lines), `AI_VISION_CHAIN` (read_list and read_code), `AI_SPEECH_CHAIN`. A provider is skipped when it has no key, or for vision when it has no vision model.
- For each call: try each provider in order, skipping ones in cooldown. Move on after `rate_limited`, `timeout`, `error` or `invalid`. On a 429, put the provider in cooldown for `ai.cooldown_seconds` (setting, default 300), or `Retry-After` when that is longer. Cooldown is in memory, per process and per provider and task; a restart clears it, which only costs one more 429.
- Every attempt, failed ones included, is returned as `AiAttempt(provider, model, purpose, outcome, attempt_no, input_tokens, output_tokens, audio_seconds, latency_ms)`: on success in the result, on failure inside `LlmUnavailable.attempts` / `SpeechUnavailable.attempts`.
- When all fail (or all are in cooldown), raise `LlmUnavailable` / `SpeechUnavailable` as today, so every caller keeps its rules-only path: unmatched lines ask for a spend cap, a list photo asks the customer to type, a voice note gets "please type your list", and an agent's photo goes to Photos to check.
- `read_list` keeps today's behaviour: a provider that answers but can't read the list (low confidence) is an answer, not a failure; only errors move on.

#### A4. Configuration

Env (`core.config.Settings`), documented in `backend/.env.example`, `render.yaml` and `deploy/README.md`:

| Env | Default | Notes |
| --- | --- | --- |
| `PARSER_PROVIDER` | `off` | `off` \| `chain` \| `fake` (tests and development only) |
| `SPEECH_PROVIDER` | `off` | `off` \| `chain` \| `fake` |
| `AI_TEXT_CHAIN` | `groq,cloudflare,gemini` | ordered names; unknown names fail the start check |
| `AI_VISION_CHAIN` | `groq,cloudflare,gemini` | serves read_list and read_code |
| `AI_SPEECH_CHAIN` | `groq,cloudflare` | |
| `GROQ_API_KEY` | | |
| `GROQ_TEXT_MODEL`, `GROQ_VISION_MODEL`, `GROQ_SPEECH_MODEL` | current IDs at build time | |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN` | | token with Workers AI permission |
| `CLOUDFLARE_TEXT_MODEL`, `CLOUDFLARE_VISION_MODEL`, `CLOUDFLARE_SPEECH_MODEL` | current IDs | |
| `GEMINI_API_KEY` | | optional; Gemini is skipped when unset |
| `GEMINI_MODEL` | current Flash ID | text and vision |
| `AI_TIMEOUT_SECONDS` | 20 | per attempt (vision 2×, speech 30 s via `SPEECH_TIMEOUT_SECONDS`) |

Removed: `ANTHROPIC_API_KEY`, `PARSER_MODEL`, `DEEPGRAM_API_KEY`, `AnthropicParser`, `DeepgramSpeech`, `parse_deepgram`, and the `anthropic` dependency (only `parsing/llm.py` uses it). `PARSER_TIMEOUT_SECONDS` becomes `AI_TIMEOUT_SECONDS` (the old name is still read).

Production start check: `chain` needs at least one provider in that chain with its key set (Cloudflare needs both account ID and token); vision needs one provider with a vision model. Keys are added to the never-logged secrets list.

`settings` table:
- `ai.cooldown_seconds` = 300 (new).
- `ai.prices`: the `anthropic` and `deepgram` rows go; `groq`, `cloudflare` and `gemini` are added at 0 (free tiers). A data migration rewrites the stored value only where it still holds the old seed default. Past `ai_usage` rows keep their provider names and costs.

#### A5. Privacy

- `build_request`'s masking stays (phone numbers, and the customer's and agent's names passed as `redact`).
- Only list text, list and item photos and voice audio leave the server. The prompts are fixed and name no person, phone, address, PIN, bank or NIN.
- New test: a `map_lines` call through `OpenAICompatParser` against a mocked endpoint (respx), with a list containing a phone number and the customer's name, asserts the captured request body contains neither.

#### A6. Usage, and the admin AI usage page

Board: `docs/wireframes/png/admin-ai-usage.png` (PR #64). It is a new admin page, **AI usage**, in the admin nav after Finance, and not a section inside Finance.

`ai_usage` (migration, with downgrade). One row per **attempt**:
- `call_id` uuid, not null: groups the attempts of one call, so a fallback can be traced to the 429 before it;
- `attempt` smallint, default 1 (2+ means the call fell back);
- `outcome` varchar(16), not null, default `ok`: `ok` \| `rate_limited` \| `timeout` \| `error` \| `invalid`;
- `task` varchar(16): `list_text` \| `list_photo` \| `voice` \| `proof_code` (purposes that don't exist yet, `photo_check` and `rule_question`, are added with Intelligence stage 1);
- `purpose` values become `text` \| `vision` \| `speech`. Existing rows are mapped `parse`→`text`/`list_text`, `vision`→`list_photo`, `speech`→`voice`; the downgrade reverses this;
- `latency_ms` integer, nullable;
- index on `created_at`.

Every attempt writes a row in the caller's transaction. That includes the proof-code reads in `agents/wa_mode.py`, which record nothing today (`task=proof_code`, `order_id` set). Cost is computed from `ai.prices` as today, so it is 0 on free tiers.

New table `list_parses`, one row per list parsed (web text, WhatsApp text, voice transcript), with: `id`, `created_at`, `order_id` / `conversation_id` / `parse_key`, `source` (`text` \| `voice`), `lines_total`, `lines_rules` (resolved by rules) and `lines_ai` (resolved by a model). It feeds "rules handled 71% of lines", and it counts lists that needed no model call at all, which `ai_usage` cannot. It is pruned after 90 days by the existing daily maintenance task (setting `ai.stats_keep_days`).

Settings: `ai.order_target_kobo` = 1500 (₦15) and `ai.order_budget_kobo` = 2500 (₦25 cap), as in §11. In this change they are shown only, not enforced: every call costs ₦0 on free tiers. Enforcing the cap comes with Intelligence stage 1.

Endpoint `GET /v1/admin/ai-usage?range=today|7d|30d` (owner, finance, ops; days in Africa/Lagos) returns:
- **tiles:**
  - AI cost per order: AI cost in the range ÷ orders placed in the range, with target and cap;
  - model calls: calls, not attempts, with the share of lines rules handled (from `list_parses`);
  - fallbacks: calls answered by attempt 2 or later;
  - rate-limited: attempts with `rate_limited`, and their share of all attempts.
- **by provider:** one row per provider and kind for the first provider in each chain ("Groq · Text: lists", "Groq · Vision: list photos, proof codes", "Groq Whisper · Voice notes"). Backups get one row each ("Cloudflare Workers AI · Backup for text, vision, voice", taken from the chains they are in; "Gemini · Optional backup"). Each row has calls, rate-limited, errors (timeout, error, invalid) and cost, plus a status:
  - "Free tier" when the key is set;
  - for Cloudflare, "≈3,120 of 10,000 neurons" used today;
  - "Not set up" when the key is missing (its numbers show as –).

  Neurons are estimated from tokens and audio seconds using per-model rates in the setting `ai.cloudflare_neurons` (rates and daily allowance, from Cloudflare's pricing page at build time). That avoids asking for a second Cloudflare token with Analytics permission.
- **by purpose:** list matching (typed), list photos, voice notes, proof codes (WhatsApp agents), each with:
  - orders: distinct orders, conversations or web parses that used it;
  - calls, and calls per order;
  - done without AI: for list matching, "Rules matched N% of lines"; for proof codes, "N sent to Photos to check"; – otherwise.

  Photo checks and rule questions are left out until Intelligence stage 1.
- **banner** (always about today): for each provider and kind with 429s today, "Groq text hit its free limit 8 times today." If every one of those calls was answered by a later provider: "Cloudflare took over each time and no order waited." If not: "Cloudflare took over 6 times; 2 lists used rules only." It always ends "If this happens every day, it's time to consider a paid tier."

Web: `app/(admin)/admin/(shell)/ai-usage/page.tsx` with a Today / 7 days / 30 days switch, the four tiles, the two tables and the amber banner, laid out as on the board. The nav item is visible to the roles that can view Finance. OpenAPI and web types are regenerated.

### Part B · Template brand and the `near` label

- `agents/wa_mode.py` `notice()`: the `agent_new_job` parameters are, in order, the order code (`RN-2046`), `near`, the agent's earnings formatted like `1,445` (existing `_naira`), and the item count. The offer notice data (both the agent offer in `dispatch/offers.py` and the rider offer in `dispatch/riders.py`) gains `code` and `near`; `area` is dropped.
- `near` (new `dispatch.offers.near_label(session, order)`): the customer's "Buy from" label when they named one; else the display name of the nearest **active** market to the delivery pin. Never the reverse-geocoded place (that can be the customer's own area), a bare community, or the city. When no active market exists at all, `near` is "the market". The same value fills `OfferView.near` (the app offer card, replacing `area`), the WhatsApp interactive offer text and the template.
- Push and WhatsApp offer text (`notify/texts.py`): "Order {code} near {near} · {vehicle}" / "You earn ₦{earn} for {items} items. Open Runns within {seconds} seconds." (no brand added to templates; push and SMS are not templates).
- Seed `whatsapp.brand_name` = "Runns by Kopkad", unused until a template names the brand, and then only as a parameter.
- Test: the template sent for an offer has exactly (code, near, fee, items) in that order. A second test builds every `Template(...)` the code sends and scans the template definitions in code (names and parameters) for the literals "Runns" or "Kopkad", and fails if either appears outside the `whatsapp.brand_name` setting.

### Part C · Market names and landmarks

- `markets`: add `community` text not null and `proper_name` text null. The migration fills `community` from today's `name`, dropping a trailing " market" ("Itam Market" → "Itam"); downgrade drops both.
- Display name = `proper_name`, else "{community} market". `markets.name` stays as the stored display name, written only by `catalog.registry` whenever community or proper name change, so the existing readers (check-in, admin, OSM import) keep working.
- Admin Markets (verify and edit): fields Community and Proper name (optional) instead of Name. API: `community` and `proper_name` in the market create/verify/update bodies and outputs; `name` stays as a read-only output.
- Place search (customer "Buy from a specific place?" and admin) also matches active markets by community or proper name, returning the display name with kind `market`.
- Meeting points already use the nearest landmark (4B §3.17). I'll drop the "Itam Gate B" fixture in `web/e2e/agent.spec.ts` and check seed data and copy for any wording that assumes named market gates. "At the gate" in the delivery steps means the customer's gate and stays.

### WhatsApp messages

No change in count. Customer messages per order: 6 (budget 6). The agent offer and template keep their count; only their parameters change.

### Money and ledger impact

None. AI cost stays a logged number (`ai_usage.cost_kobo`) and a service-fee setting; no journal.

### Screens

New admin page **AI usage** from `docs/wireframes/png/admin-ai-usage.png` (PR #64), without the photo-check and rule-question rows. Admin Markets gets Community and Proper name (no board; it reuses the existing form). The app offer card shows `near` in place of the area.

## 4. Acceptance criteria

- [ ] With `PARSER_PROVIDER=chain` and only `GROQ_API_KEY`, `map_lines`, `read_list` and `read_code` go to Groq; with `SPEECH_PROVIDER=chain`, voice goes to Groq Whisper with the key terms in `prompt`.
- [ ] A 429, timeout, 5xx or invalid JSON from Groq falls to Cloudflare (then Gemini when set); a provider that returned 429 is skipped for `ai.cooldown_seconds`.
- [ ] All providers failing gives the same rules-only behaviour as `PARSER_PROVIDER=off` / `SPEECH_PROVIDER=off` today, on web and WhatsApp, for customers and agents.
- [ ] A proof code read below `whatsapp.code_min_confidence_pct` still goes to Photos to check.
- [ ] Every attempt has an `ai_usage` row with provider, model, purpose, task, outcome, call and attempt, and tokens or seconds.
- [ ] The admin AI usage page matches the board: Today / 7 days / 30 days; four tiles (cost per order against ₦15 / ₦25, model calls with the rules share, fallbacks, rate-limited with %); the by-provider table with status (Free tier, Cloudflare neurons of 10,000, Not set up); the by-purpose table without photo checks or rule questions; the amber banner when a provider hit its limit today.
- [ ] The privacy test passes: no phone number or customer name in the outgoing body.
- [ ] Anthropic, Deepgram, their env vars, seed prices and the `anthropic` package are gone; the production start check rejects `chain` with no usable provider.
- [ ] `agent_new_job` is sent with (order code, near, fee, items); app offer, WhatsApp offer and template show the same `near`.
- [ ] No template parameter or template text in code contains "Runns" or "Kopkad" (test).
- [ ] Markets have community and proper name; offers say "near Itam market"; place search finds a market by either name.
- [ ] Lint, mypy, tests, OpenAPI, web types, CHANGELOG, `.env.example`, `render.yaml`, `deploy/README.md`, the parsing module doc and `deploy/whatsapp/README.md` (voice line) updated.

## 5. Test plan

Unit (respx for every provider, no network):
- Adapter: valid answer, invalid JSON, schema-invalid JSON, 429, timeout, 500 for `map_lines`, `read_list`, `read_code`; images sent as data URLs; `json_schema` vs `json_object` request shape.
- Speech: Groq multipart request carries the key terms in `prompt`; verbose_json mapped to `Transcript` (language "english" → "en", confidence from logprobs); Cloudflare request shape; `judge()` rejects a Yoruba transcript.
- Chain: order of providers, skip without key, fallback on each outcome, cooldown after 429 and its expiry, all-fail raises with every attempt attached.
- Privacy test (A5). Brand-literal test and template parameter order (B).
- `near_label`: buy-from wins; nearest active market; never the reverse-geocoded area; "the market" with none. Market display name and the migration's community fill.

Integration (Postgres):
- Web list, list photo and voice jobs, the WhatsApp runner and `wa_mode` proof-code read with a `ChainParser` whose providers are mocked: success, fallback, all-fail. `ai_usage` rows written for each attempt.
- Every caller with `PARSER_PROVIDER=off` and `SPEECH_PROVIDER=off` (the existing tests, kept).
- Admin `ai-usage` endpoint: each range, the tiles (cost per order, the rules share from `list_parses`, fallbacks via `call_id`, rate-limited %), provider rows (first in chain split by kind, backups single, Not set up), the purpose rows, the banner's "each time" vs "N of M" wording, and roles. Place search over markets.
- Web: a Vitest (or e2e with a mocked API) for the AI usage page: switch, tiles, both tables, the banner shown only with 429s today.

Manual (after merge, with the founder's keys on Render): one typed list, one handwritten list photo, one voice note, one WhatsApp proof-code photo on the test number; then Groq key removed to see Cloudflare take over; then both off.

## 6. Risks and open questions

1. **Free limits and model IDs change without notice.** Models are env settings, so a retired model is a Render env change, not a deploy. Default: I check the IDs and limits when I build and write them into `.env.example` and the "As built" section.
2. **Free tiers may use the data.** Only masked list text, photos and audio go out (§11 accepts this for the MVP). Default: as designed.
3. **Whisper gives no language confidence.** `speech.min_language_confidence_bp` will no longer apply; language is judged by the detected language and the transcript confidence. Default: keep the setting for a future provider that reports it.
4. **Cloudflare Whisper and Ogg/Opus.** If Workers AI rejects Ogg/Opus, Cloudflare drops out of the speech chain (voice then has one provider) rather than adding a transcoder. Default: verified at build, noted in "As built".
5. **`near` when no active market exists.** Default: "the market" (never the city). Production should always have verified markets.
6. **Customers never see markets (Phase 2.1)** vs. "Buy from" search now matching markets. The design (§4) says search matches either; the customer chooses it, so I follow §4.
7. **Suggested design change:** the wireframes `whatsapp-agent`, `rider-pickup`, `rider-offer`, `agent-find-rider` and `customer-track` still show "Gate B". I won't edit them (claude.ai owns them); it goes in the "As built" notes.
8. **Cloudflare neurons are estimated**, not read from Cloudflare. The "≈" figure comes from per-model rates in `ai.cloudflare_neurons`. Default: estimate. The exact number would need a second token with Account Analytics read and a GraphQL call, which can come later.
9. **The ₦25 cap is shown, not enforced.** Every call costs ₦0 on free tiers. Default: enforcement comes with Intelligence stage 1.
10. **"Orders" in the by-purpose table** counts the orders, conversations and web parses that used the purpose. A web list is parsed before its order exists, so that parse counts on its own. Default: as described.
11. **`pricing.ai_cost_kobo`** still adds the old AI estimate to every service fee. Default: unchanged; lowering it is a founder setting change.

## 7. Estimate

Medium. Order: A1–A3 with unit tests → A4 config and removals → A6 migrations, recording, `list_parses` and the AI usage endpoint → callers and integration tests → Part C (migration, registry, search, admin) → Part B (near, notice, texts, tests) → web (AI usage page, markets fields, offer card, types) → docs → PR into `dev`, then "As built" here.

## Founder checklist

1. **Groq:** sign up at console.groq.com (no card), create an API key, put `GROQ_API_KEY` on Render.
2. **Cloudflare:** in the Cloudflare account (Workers Free plan), create an API token with Workers AI permission; put `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` on Render.
3. **Optional Gemini:** in Google AI Studio, create a NEW project and key. If Google asks for a card, billing or a deposit at any step, stop and skip Gemini.
4. Set `PARSER_PROVIDER=chain` and `SPEECH_PROVIDER=chain` on Render.
5. In admin Places, add the landmarks people use around each market (junctions, bus stops, well-known shops and churches).
6. In admin Markets, check each market's community and set Akpan Andem's proper name.

## As built

Built on `feat/ai-free-providers` as specified, with these notes.

**Providers and models (checked 11 Dec 2026, all env settings):**
- Groq text `openai/gpt-oss-120b`. It supports strict JSON schema, and requests to it send `reasoning_effort: low`. Its free limits are 30 requests a minute, 1,000 a day, 8K tokens a minute and 200K a day.
- **Groq vision is `qwen/qwen3.8-27b`, a preview model: Groq has no production vision model yet.** It takes up to 3 images a request, which covers `parse.pdf_max_pages` (3). If Groq retires it, change `GROQ_VISION_MODEL` on Render; meanwhile vision falls to Cloudflare.
- Groq speech `whisper-large-v3-turbo`: Ogg accepted, 25 MB free, 224-token prompt.
- Cloudflare: text `@cf/meta/llama-3.3-70b-instruct-fp8-fast`, vision `@cf/meta/llama-4-scout-17b-16e-instruct` (one image a request, so pages are read one by one), speech `@cf/openai/whisper-large-v3-turbo` on its run endpoint. That endpoint also returns `language_probability`, so `speech.min_language_confidence_bp` still applies to Cloudflare transcripts. Cloudflare's OpenAI endpoint doesn't document `response_format`, so the JSON is asked for in the prompt and read tolerantly.
- Gemini `gemini-3.8-flash` (the model named in Google's OpenAI-compatibility examples), used only when `GEMINI_API_KEY` is set.

**Cloudflare neurons** are estimated with the published rates in `ai.cloudflare_neurons`: Llama 3.3 70B 26,668 in / 204,805 out per million tokens, Llama 4 Scout 24,545 / 77,273, Whisper 46.63 a minute. The free allowance is 10,000 a day, reset at 00:00 UTC.

**What changed beyond the spec:**
- **Privacy fix.** The new privacy test found that a phone number written "+234 803 123 4567" (a space after the country code) was not masked. `mask_phone_numbers` now masks it, and the existing masking test covers it.
- **Proof codes on the AI usage page.** Proof-code reads are tagged `proof-code:ok` / `proof-code:review` in `ai_usage.parse_key`, so the page counts "N sent to Photos to check" without another column.
- **Editing active markets.** Admin Markets now shows the Community / Proper name form for active markets too (Save, no Reject), so the founder can set Akpan Andem's proper name. Pending markets keep Verify / Reject.
- **Offers queued before the deploy.** An offer notice saved before this change has no `code` or `near`, so its push text crashed. Those notices now read "Near the market", never the customer's area. The push title stays "New order · Bicycle" as on the board, and the body starts "Near Itam market.".
- **Candidate spots keep their placeholder.** A spot found from an agent's dwell stays "Unnamed spot" (no community) until an admin verifies it, in the code and in migration 0015. It doesn't become "Unnamed spot market".
- **Geo import.** `import-geo` compares a market's stored display name with the display name the file's name produces, so a re-run no longer reports "Itam Market" vs "Itam market" as a change.
- **Voice on the website.** `voice_enabled` is true only when a speech provider has its key, not just when `SPEECH_PROVIDER` isn't off.
- **Tests and real keys.** `tests/conftest.py` clears `GROQ_API_KEY`, `CLOUDFLARE_*` and `GEMINI_API_KEY` from the environment, so a developer's real keys never reach the tests.

**Suggested design changes (for claude.ai):**
1. **"Gate B" on five boards.** The `whatsapp-agent`, `rider-pickup`, `rider-offer`, `agent-find-rider` and `customer-track` boards still show "Gate B" meeting points. The code uses the nearest landmark ("Itam Junction · nearest to you").
2. **The `agent-offer` card.** The board shows "Deliver to Ewet Housing · 2.1 km". The app now shows "Near · Itam market · 2.1 km": the `near` label, the same as the WhatsApp offer and the template. Could the board follow?
3. **Voice confidence.** Whisper's confidence is exp(mean log-probability), which runs lower than Deepgram's. If real Uyo voice notes are turned away as "low confidence", lower `speech.min_confidence_bp` (60% today; Whisper's own failure line is about 37%).
4. **Cost on the service fee.** `pricing.ai_cost_kobo` still adds the old AI estimate to every service fee, although AI now costs ₦0. It is a founder setting.

**Risks seen while building:**
- Groq's 8K tokens a minute fits one or two list-matching calls a minute with a full price list (about 5K tokens of catalogue each). On a busy morning Cloudflare will take some of them; the AI usage banner shows when.
- The live providers were not called from here (no keys in tests). The founder's manual check after deploy is the first real call; see "Founder checklist".
