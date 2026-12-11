# Runns — PRD Review, System Design & Go-To-Market

Exported from Claude Docs, 27 Nov 2026; maps, places and hosting region updated in the repo, 4 Dec 2026 · Owner: Ofofononon Okpoho

## 1. Executive verdict

The core idea is strong and the PRD as written loses about ₦378 on every order. The insight (open-market shopping with amount-capped items, no app, escrow-style payment) is a real wedge that catalogue apps cannot copy quickly. But the money model rests on WhatsApp pricing that changed on 1 October 2026, and the payment flow puts customer cash in unvetted hands.

What is strong:

- **Type A amount-capped items.** This removes price variance at the source and is the most defensible design choice in the document.
- **Foot and bicycle agents.** Low-capital supply is cheaper per run and is a genuine social story for marketing.
- **Phone number as identity.** Correct for Phase 1; it removes the biggest drop-off point in Nigerian onboarding.

Six decisions now settled (updated 27 Nov 2026 after founder review):

1. **Self-funded from the first order.** No subsidies, no investor money. Customers pay the full cost of each order, including a share of fixed costs, with a cost-plus service fee that leaves Runns about ₦200 per order after every cost, stamp duty and transfer fees included. Fixed costs are covered at about 35 orders a day on a lean cost base (Section 2).
2. **WhatsApp for everyone.** Customers use only WhatsApp. Agents and riders choose: WhatsApp, where the message cost (\~₦14 per Runns reply after the free tier) is deducted from their earnings, or the free web app (PWA), which also gives them higher trust limits.
3. **Agent cash fraud: Split-Milestone Escrow.** Item money goes to the agent in tranches capped by trust tier, each unlocked by GPS check-in or photo proof of the previous tranche. Agents never use their own cash, traders are never registered, and Runns' worst loss per bad agent is one tranche (Section 5).
4. **"Escrow" stays internal.** It is the engineering name only. Customers see "Your money is held safe until you confirm delivery." Holding customer funds is regulated whatever it is called, so a fintech lawyer should still review the flow.
5. **Voice notes: English only.** Typed lists can still use local item names (ugwu, afang, editan) through the price-index aliases; a non-English voice note gets a polite request to type the list.
6. **Start with next-day runs.** Paystack credits Nigerian collections to the transfer balance the next working day, so same-day runs need a float. Phase 1 starts with order-today, deliver-tomorrow runs (zero float) and opens same-day runs as retained profit builds the float (Section 5).

Recommendation: build Phase 1 with these choices and treat the first 60 days as a volume experiment. Its job is to prove three things: weekly order count keeps growing, every order covers its own costs, and the 30-day repeat rate passes 35% (an assumption to validate, not a benchmark).

## 2. PRD review: assumptions, gaps and corrected economics

Seven PRD claims need correcting before engineering starts; the rest stands.

| PRD claim | Reality (Nov 2026) | Change to make |
| --- | --- | --- |
| 1,000 free service replies, \~₦9 after | From 1 Oct 2026 service and in-window utility messages are billed at ~~$0.0101 (~~₦14) in Nigeria after 1,000 free per number per month ([ThisDay](https://www.thisdaylive.com/2026/08/30/meta-to-charge-businesses-for-whatsapp-messages-from-october-1/), [SleekFlow](https://sleekflow.io/blog/whatsapp-business-price)) | Proof of concept runs inside the 1,000 free messages; after that ₦14 per customer message is built into the service fee; agents who choose WhatsApp pay their own message cost |
| 72-hour free entry window | Still true: all messages are free for 72h inside a free entry point window opened from a Click-to-WhatsApp ad ([Meta](https://developers.facebook.com/docs/whatsapp/pricing)) | Make CTWA ads the primary acquisition channel; track window expiry per customer |
| "One-time" Paystack virtual account per order | Paystack DVAs are dedicated to a customer, cost 1% capped at ₦300, need name + phone, and default to 1,000 accounts per business ([Paystack](https://support2.paystack.com/hc/en-us/articles/360009881760)) | One persistent DVA per customer ("your Runns account number"), matched to the open order by amount + time; request a limit increase before launch |
| Escrow releases item cash per photo | Every Paystack transfer costs ₦10–₦50 and transfers of ₦10,000+ carry ₦50 stamp duty since 18 Feb 2026 ([Paystack](https://support.paystack.com/en/articles/7573314)) | Split-Milestone Escrow: tranches capped by agent tier, so most orders need one or two transfers (Section 5) |
| AI chatbot on WhatsApp | General-purpose AI chatbots are banned on the Business API since 15 Jan 2026; task-specific bots are allowed | Keep the bot strictly on shopping/orders; refuse off-topic chat |
| Voice notes in Ibibio | Ibibio is not a supported language in common speech models | Voice notes in English only; typed lists keep local item names through price-index aliases |
| KPIs (completion, disputes, turnaround, 30 agents) | All supply/ops; no demand or money KPIs | Add funded rate, CAC per funded order, contribution margin, 30-day repeat |

### Missing data you need before you scale spend

- **Demand size:** how many Uyo households buy online today, typical market spend per trip, and trip frequency. Run 20 customer interviews and a 2-week wa.me test before the build finishes.
- **Competition:** Chowdeck now lists local market produce among its categories ([Chowdeck](https://help.chowdeck.com/en/articles/16876603-what-is-chowdeck)); confirm whether it serves Uyo and at what fee. Also map the Instagram/WhatsApp errand runners already operating in Uyo.
- **Price index source:** who collects the weekly Itam and Akpan Andem prices, how often, and for which 60 items. Without it, Type B buffers are guesses.
- **Portion reference for Type A:** "best portion for ₦1,000" is subjective. Publish a weekly reference (e.g. what ₦1,000 of ugwu bought this week) or disputes will cluster here.
- **Operating hours and market days:** market opening and closing times, Sunday trading, rainy-season impact, and cold-chain for fish and meat.
- **Loss policy:** who pays when the customer is unreachable at the door, rejects perishables, or the agent abandons mid-run.
- **Diaspora payments:** a diaspora sponsor cannot easily make a naira bank transfer. Offer a Paystack card checkout link for that segment (international cards cost 3.9% + ₦100).
- **Supply before payment:** the PRD collects money before an agent is confirmed. If no agent accepts within the SLA, you refund and pay fees twice. Check agent availability before issuing the account number.
- **Data protection:** NIN, selfies and guarantor data are sensitive personal data under the Nigeria Data Protection Act 2023. You need a privacy notice, consent capture in the flow, retention limits and NDPC registration.

### Unit economics: self-funded pricing

Pricing rule: **Runns earns about ₦200 per order after every cost.** The service fee is cost-plus, worked out for each order before the customer pays:

```latex
\text{service fee} = \text{collection fee} + \text{tranche transfer fees} + \text{stamp duty} + \text{payouts} + \text{messages} + \text{AI} - 15\%\,(\text{shopping} + \text{delivery fees}) + 200
```

It is rounded to the nearest ₦10. Collection is the DVA fee (1% capped at ₦300). Each tranche costs ₦25, plus ₦50 stamp duty when it is ₦10,000 or more. Payouts are batched daily (\~₦10 per order), there are 6 customer messages at ₦14, and AI parsing costs ₦30. Tranches are priced on the worst case the dispatch rule allows: T0 caps (₦10,000) for baskets up to ₦20,000, T1 caps (₦25,000) up to ₦50,000, T2 above. A higher-tier agent therefore never lowers the margin; it only raises it. Calculated in code. The baskets below are illustrative samples, not forecasts: the live system computes the fee from each order's real basket value and item count, so one ₦8,000 item and four items worth ₦8,000 in total are priced by the same rule.

| Basket | Tranches priced | Variable cost | Service fee | Customer pays on top of food | Runns profit |
| --- | --- | --- | --- | --- | --- |
| Small: 4 items, ₦8,000, bicycle | 1 | ₦248 | ₦190 | ₦1,890 (23.6%) | ₦197 |
| Typical: 8 items, ₦20,000, bicycle | 2 (T0 plan) | ₦501 | ₦350 | ₦2,650 (13.3%) | ₦194 |
| Typical, served by a T1 agent | 1 | ₦425 | ₦350 | ₦2,650 (13.3%) | ₦270 |
| Large: 15 items, ₦50,000, motorbike | 2 (T1 plan) | ₦574 | ₦250 | ₦3,750 (7.5%) | ₦201 |

What this means:

- **Every order earns about ₦200, never less**, because every cost (stamp duty included) is priced into that order's own fee.
- **Fixed costs need about 35 orders a day.** With a lean ₦210,000 a month (an assumption: hosting ₦0 on free tiers until traction (Section 3), AI and tools ₦40k, data and airtime ₦20k, a part-time dispatcher ₦120k, buffer ₦30k; the founder unpaid at first), break-even is 1,050 orders a month. Below that, keep fixed costs lower: the founder dispatches, and there is no paid staff until about 30 orders a day.
- **Free message tier.** Prices include the ₦84 message cost from day one, so the fee does not jump mid-month. While the 1,000 free messages last, that ₦84 is extra profit (about ₦284 per order) and becomes the float for same-day runs (Section 5). A setting can switch it off if you prefer cheaper POC prices.
- **Customer price stays low.** A ₦20,000 basket costs ₦2,650 extra, and most of that is agent and rider income. Measure in the pilot what a household's own trip to Itam really costs; the last published fares for short Uyo trips ([AllAfrica, 2024](https://allafrica.com/stories/202410040102.html)) are out of date.
- **Small baskets still look expensive** (24% on ₦8,000). Keep the ₦5,000 minimum basket and push weekly scheduled runs.
- **Agents who choose WhatsApp pay their own message cost**, metered at about ₦14 per Runns reply (roughly ₦110 per run, shown on every payout). The PWA is free for them.
- Holding customer change as "Runns credit" may count as stored value; confirm with counsel, and always offer a cash refund on request.

## 3. System architecture

Build one FastAPI modular monolith with a background worker; it is the cheapest design that survives the move to a full web and mobile app later. Every channel talks to the same domain services, so a future mobile app is just another client of the same API.

![Architecture](diagrams/architecture.png)

Diagram note: the Redis + arq worker box is now the job worker inside the API (Postgres queue), media is stored on Cloudinary, and database backups on Cloudflare R2.

Webhooks are acknowledged in under 200 ms and processed by the worker, so a slow LLM or Paystack call never makes Meta retry and duplicate a message.

### Technology choices

| Layer | Choice | Why |
| --- | --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic | Your stated stack; typed schemas double as the OpenAPI contract for the dashboard and future apps |
| Jobs | Postgres job queue (procrastinate), run inside the API service | Async-native, no extra service; handles retries, timers (payment expiry, assignment timeouts) and periodic jobs; LISTEN/NOTIFY wakes the worker |
| Database | PostgreSQL with PostGIS on Supabase Free | Transactions for the ledger; PostGIS for zones and distance |
| Cache / session | Postgres (no Redis in Phase 1) | Conversation state, rate limits and idempotency keys in tables; row and advisory locks on order transitions |
| Media | Cloudinary (behind a `MediaStore` interface); Cloudflare R2 for database backups only | WhatsApp media URLs expire, so every photo and voice note is copied on arrival; private media (receipts, delivery proof, KYC, voice notes) is served only through signed URLs that expire within 15 minutes |
| Messaging | Meta WhatsApp Cloud API, direct, Graph API pinned version | No BSP markup; webhook signature verified with the app secret |
| AI | Free tiers only during the MVP (10 Dec 2026): Groq (text, vision, Whisper) first, Cloudflare Workers AI as backup, Gemini only if it needs no card; JSON-schema output for list parsing | Behind the `ParserProvider` and `SpeechProvider` interfaces, so vendors swap on cost and Pidgin accuracy. Replaces Anthropic and Deepgram everywhere (see section 11) |
| Payments | Paystack primary, Monnify as fallback, behind a `PaymentProvider` interface | Avoids single-provider downtime on market mornings |
| KYC | NIN + selfie liveness from a Nigerian KYC vendor; bank name match via Paystack Resolve Account | Shortlist Smile ID, Dojah, Prembly, QoreID, YouVerify on price per check |
| Admin + agent web | Next.js (App Router, TypeScript), Tailwind, shadcn/ui, TanStack Query | Dashboard and agent PWA in one Next.js repo as separate route groups |
| Hosting | Free tiers until traction: Render (API + worker, kept awake by cron-job.org), Vercel (web and DNS), Supabase, Cloudinary (media), Cloudflare R2 (backups) | ₦0 until traction. Only services that need no dollar card or deposit are added (10 Dec 2026). Open point for the founder: Vercel's free Hobby plan is for non-commercial use, and Vercel Pro needs a card; before public launch, decide between Vercel Pro and a free host that allows commercial use; one API instance with its job worker and periodic tasks, one web app; the API container moves unchanged to a VPS later |
| Observability | Sentry, structured JSON logs, OpenTelemetry traces, uptime checks on webhooks | A silent webhook outage is the worst failure mode for a chat-only product |

### Hosting: free tiers until traction

The deciding requirement is always-on: WhatsApp and Paystack webhooks and the 90-second offer timers cannot wait for a sleeping server.

| Need | Service (free tier) | How Runns uses it |
| --- | --- | --- |
| API + job worker | Render free web service (a workspace used only for Runns), region Frankfurt, defined by `render.yaml` | One web service from `backend/Dockerfile`: FastAPI with the procrastinate worker in the same process. The free instance has 512 MB RAM and an ephemeral filesystem, and the free plan has no cron jobs, pre-deploy command or shell, so migrations run in the entrypoint and scheduled work runs as procrastinate periodic tasks (nightly backup, daily maintenance, later reconciliation). No Render Postgres, Key Value or disks |
| Keep-awake | cron-job.org | `GET https://runns.onrender.com/healthz` every 5 minutes, 24/7. Render's free services sleep after 15 minutes without traffic; the ping prevents it |
| Web app (admin, agent portal, tracking page, landing) | Vercel (Hobby for build and pilot) | Next.js from `web/` at `https://runns.vercel.app`, built by Vercel's GitHub integration; preview deployments for PRs show the UI only (their `/api` answers 503) |
| Database | Supabase Free Postgres with PostGIS (500 MB), region eu-west-1 (Ireland), close to Render's Frankfurt region | Session-mode pooler (port 5432, IPv4, supports LISTEN/NOTIFY) for both SQLAlchemy and procrastinate. The worker's heartbeat keeps the project active (Free pauses after a week of low activity); no automatic backups on Free, so the nightly task streams a dump to R2; prune data to stay under 500 MB |
| Queue, timers, cache, locks | Postgres itself (procrastinate, row and advisory locks). No Redis | The worker needs a direct or session-mode connection, because LISTEN/NOTIFY does not work through a transaction pooler |
| Photos and voice notes | Cloudinary | Signed server-side uploads; receipts, proof of delivery, KYC and voice notes are `authenticated` with signed URLs ≤ 15 minutes; product and item images public; the database keeps only the `public_id` and metadata |
| Database backups | Cloudflare R2 (private bucket) | Nightly streamed `pg_dump` |
| Domains and TLS | `runns.kopkad.ng` (permanent, decided 8 Dec 2026) | Runns lives under Kopkad, as one product in the Kopkad Suite. The website and the customer app share `https://runns.kopkad.ng` (website at `/`, app at `/order`); `https://runns.vercel.app` stays as a fallback host. No separate Runns domain will be bought. The API stays `https://runns.onrender.com` (Render's free plan takes no custom domain), with no proxy in front of it. The web app reaches the API through a Vercel rewrite (`/api/:path*`, Production only), which keeps the `SameSite=Strict` refresh cookie first-party. Webhooks and the keep-awake ping use the API's public URL (`API_PUBLIC_URL`, else Render's URL). Domains live only in env and config; `docs/runbooks/switch-domain.md` is the checklist for the switch |

Move to a VPS (the Dosebooks pattern: Docker Compose, Nginx, nightly backups) when any one is true: database over 400 MB, API over 70% CPU for a week, or about 35 orders a day.

### Design rules

- **Channel adapters.** Domain code never imports WhatsApp code. A `ChannelAdapter` (WhatsApp now, web and app later) turns inbound events into commands and renders outbound messages.
- **Idempotency everywhere.** Dedupe WhatsApp `message.id`, Paystack `reference` and every transfer by a stored key before acting.
- **Money in kobo, integers only.** All balances move through a double-entry ledger (Section 5).
- **Event log.** Every order transition writes an `order_events` row; the dashboard, analytics and disputes read from it.

## 4. Conversation design

Customers stay on WhatsApp with a budget of six business messages per order; agents and riders choose WhatsApp (paying their own message cost) or the free PWA; admins use the dashboard. Anything rich (item photos, live status, receipts) goes on a free tracking page linked from the chat, not as extra messages.

### Customer flow (target: 6 business messages)

| # | Trigger | Runns sends | Interactive elements |
| --- | --- | --- | --- |
| 1 | Customer says "Hi" (or arrives from an ad with a ref code) | Welcome, how it works in 2 lines, privacy notice link, ask for list + location pin | List message: Itam / Akpan Andem / Nearest to me |
| 2 | List (text or voice) + pin received | Parsed list split into Type A (₦ cap) and Type B (quantity + buffer), market, fees, delivery options | Buttons: Bicycle ₦X · Motorbike ₦Y · Edit list |
| 3 | Option chosen and agent availability confirmed | Total, account number on its own line for easy copying, 30-minute expiry, tracking link | Button: I have paid |
| 4 | Paystack webhook confirms funds | Paid, agent name and photo, ETA | None (tracking page shows item photos as they arrive) |
| 5 | Rider leaves market | Out for delivery, rider name, 4-digit delivery PIN | None |
| 6 | Rider marks arrived | Confirm delivery, receipt, change returned or credited | Buttons: Confirm · Report a problem |
| + | Only if a Type B item exceeds the buffer | Extra amount needed, item photo link | Buttons: Approve ₦Z · Skip item |

Conversation rules:

- **Free text first, buttons second.** Customers can always type; buttons are shortcuts. Every state accepts "cancel", "help" and "agent" (human handover).
- **Echo-back before money.** Message 2 is the contract. Nothing is charged until the customer taps an option on it.
- **Off-topic guard.** The parser only answers shopping, order and Runns questions, which keeps you inside Meta's task-specific bot policy.
- **24-hour window.** Orders finish well inside the window, so no templates are needed for customers mid-order. Re-engagement ("Repeat last list?") needs an approved marketing template and opt-in.
- **Copy button caveat.** The PRD's 1-tap copy-code button exists on template types such as authentication and coupon templates, not on ordinary replies. Do not misuse an authentication template for account numbers; put the number on its own line instead and test on Android and iOS.

### Agent and rider flow: their choice of WhatsApp or PWA

Both modes run the same steps on the same backend; only the screen differs. Until Meta approves the Runns number, agents sign in to the PWA with an SMS code (not the WhatsApp magic link), and WhatsApp mode is built and tested on Meta's test number behind `features.agent_whatsapp_mode`, off in production (Phase 4B). The board is `whatsapp-agent`. Agents pick a mode at onboarding and can switch any time, even run by run. Whichever mode they use for runs, every agent also has the agent portal (Section 8) for history, wallet and profile; only customers are limited to WhatsApp.

| Step | WhatsApp mode (agent pays \~₦14 per Runns reply) | PWA mode (free) |
| --- | --- | --- |
| Job alert | Interactive message with Accept / Skip buttons; a utility template if the agent's 24-hour window is closed (charged to the agent) | Web push, WhatsApp template only as fallback |
| Accept | Tap Accept within 90 seconds | Tap Accept within 90 seconds |
| M1 check-in, tranche 1 | Send current location pin + a selfie holding the order's 3-digit proof code | Live selfie in the app; the location is recorded and refused only when far from the run (`checkin.slack_km`, Phase 4B §3.17) |
| Each item | Photo showing the proof code card, caption "item, price" (e.g. "pepper 1500") | In-app camera (gallery disabled) + price field |
| Hand-off (foot → rider) | Rider types the foot agent's 4-digit hand-off code | Same, in the app |
| Delivery | Rider types the customer's delivery PIN | Same, in the app |
| Earnings | Payout message once a day, message cost itemised | Wallet screen |

Rules for WhatsApp mode:

- Runns replies are consolidated (one acknowledgement per batch of photos, one tranche notice) to keep the agent's cost near 8 replies, about ₦110 per run. Messages the agent sends are free.
- WhatsApp cannot prove a photo was taken live, so each order carries a random proof code the agent writes on a card in every photo; a photo without today's code does not count towards the next tranche.
- WhatsApp-mode agents can reach T1 but not T2 (₦60,000 tranches need the PWA's live GPS and camera).

### Rider matching and live tracking

Foot agents find riders by location, and customers watch their rider live on a free tracking page. WhatsApp carries only links and one-off location pins, because the WhatsApp Business API does not deliver live-location shares at all ([Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users)).

| Need | In the agent portal | On WhatsApp |
| --- | --- | --- |
| Foot agent finds a rider | "Find a rider" uses the phone's GPS, shows online riders nearby with distance and ETA, and suggests the nearest market gate as the meeting point; request one or auto-request the nearest | Agent sends "rider"; the bot replies with a Send location button (location request message); the backend runs the same search and replies with the matched rider and a live-map link |
| Rider shares live position | Trip mode: GPS every 10 s while moving (30 s when still), screen kept awake | Bot sends a Trip mode link; the rider taps it once and the same free web page shares GPS. No WhatsApp message per update |
| Foot agent watches the rider arrive | Live map on the hand-off screen | Live-map link from the bot |
| Customer watches the order | Not needed (customers stay on WhatsApp) | The tracking link already in message 3 becomes a live map once the rider leaves the market, with agent progress and item photos before that. No extra messages |
| Admin oversight | A table of live orders (stage, agent or rider, age of the last fix, ETA) is enough until about 20 orders run at once; the live map of all active riders comes in Phase 5 | — |

When a rider is used:

- An order has one or two **legs**: a shopping leg and a delivery leg. One agent usually holds both (4A). Dispatch splits the order only when the customer's vehicle is bicycle or motorbike and no agent of that vehicle is free within its distance limit, but a walker is free within reach of the run. The walker shops; a rider of the customer's vehicle delivers.
- The customer pays the same quote either way. The order's shopping fee goes to the shopping leg and its delivery fee to the delivery leg; commission is taken from each.
- A foot agent can also tap **Hand off to a rider** after Done shopping when the load is too heavy for them; the same rules apply.
- Riders are ordinary agents with transport bicycle or motorbike who accept delivery-only offers. They receive no item money, so a delivery leg needs no tier above T0.
- The hand-off code is stored like the delivery PIN (an HMAC of a server key and a per-leg salt). The rider entering it closes the shopping leg and moves custody of the bags to the rider. Disputes about handling after that point are the rider's fault, before it the foot agent's.
- Boards: `agent-find-rider`, `rider-offer`, `rider-pickup`, `rider-trip`, `customer-tracking-rider`.

Matching rules:

- Only riders who are online, inside the zone and not on another run are offered. Run type decides the vehicle (for example 5.8 km and 9 kg means motorbike only).
- Offers go to the nearest rider for 90 seconds, then the next. A foot agent can also pick a named rider from the list.
- The hand-off code closes the foot agent's leg and starts the rider's trip.

Trade-offs to accept:

- **Web pages cannot track in the background.** If the rider locks the phone or leaves Trip mode, sharing stops and the customer sees "last seen 3 min ago". True background tracking needs a native Android app (Phase 2). Until then, riders must keep Trip mode open during delivery, and dispatch rating counts the gaps.
- **Data and battery:** about 1–2 MB and a noticeable battery draw per hour of Trip mode; riders should carry a power bank.
- **Privacy:** rider location is visible to the customer only from pickup to delivery, and to the foot agent only until hand-off. Location history is kept 30 days for disputes, then deleted.
- **Maps cost:** see Maps and places below. Tracking maps use free OpenStreetMap tiles, so a live view costs nothing per load.

Backend: riders' latest positions in a `rider_presence` table with a PostGIS index (fast "nearest rider" queries), sampled breadcrumbs in a `rider_positions` table, a `handoff_requests` table for agent-to-rider requests, and viewers (tracking page, portal and admin map) polling every 10 seconds on the free tier; Server-Sent Events fed from Postgres LISTEN/NOTIFY return on a VPS.

### Payment confirmation

The Paystack popup's success callback never funds an order. Only the signed webhook, or the server's own verify call after `payments.verify_after_seconds`, moves an order to Funded.

### Maps and places

Decided 4 Dec 2026 after testing providers on real Uyo streets.

**How markets and places are named** (founder, 11 Dec 2026). Most open markets in Akwa Ibom, and across Nigeria, have no name of their own: they are known by the community they sit in ("Itam", where Itam market is). Only a few have a proper name (Akpan Andem in Uyo, Watt Market in Calabar). So:

- a market stores its `community` and an optional `proper_name`; it is shown as the proper name when there is one, otherwise "{community} market" ("Itam market", "Akpan Andem market"), and search matches either;
- a bare community is never used as a location: offers name the nearest market ("near Itam market"), and meeting points use landmarks people actually use (a junction, a bus stop, a well-known shop or church: "Itam Junction"), from admin Places;
- markets are not assumed to have named gates. The rider meeting point is the nearest such landmark.


| Screen | Map and search | Why |
| --- | --- | --- |
| Delivery location (pin, address search, "Delivering to") | OpenStreetMap tiles + Runns' own places list (admin Places). Google Maps stays built behind the `maps.provider` switch but is **not part of the MVP** | Google needs a billing account with a one-time $30 prepayment for Nigerian accounts, and the founder is using only services that need no dollar card or deposit (10 Dec 2026). Revisit after traction |
| Tracking, agent, rider and admin live maps | OpenStreetMap tiles (`maps.tracking_provider = osm`) | Main roads are named; no per-load cost; no licence limit on showing a moving agent |
| Fallback | Self-hosted Protomaps tiles on R2, then a static card | A map outage never stops an order |

Rules:

- **Never mix providers on one screen.** Google results appear only on a Google map (Google's terms). HERE is not used: its free plan excludes "Asset Management", which covers showing a moving person or vehicle on a map.
- **The pin and the landmark are the delivery address.** The landmark is required on the web. Runns stores only its own coordinates, an optional Google `place_id`, the address text the customer confirmed, and the landmark.
- **Delivery distance** is straight-line × road factor (`geo.road_factor_bp`); no routing API.

**Places.** Runns keeps its own `places` table of roads, areas and landmarks. It has two sources:

1. **OpenStreetMap**, imported by `import-places` (265 names on 4 Dec 2026). OpenStreetMap has almost every Uyo road drawn, but only about 200 of some 6,500 road segments carry a name.
2. **Admin additions** from the admin Places screen. A road is entered as a series of points along it (tapped on the map, or added from the phone's GPS while walking or riding the road) and stored as a line, so the whole road is matched, not one spot.

The table powers three things, at no per-request cost:

- **address search** on the location screen whenever the provider is `osm`, or when Google falls back;
- **the name under the pin** ("Ewet Housing Estate");
- **the tracking street line** ("Aniekan is on Aka Road"): the nearest active named road within 150 m of the agent.

An admin can hide any place, including an OpenStreetMap one with a wrong name. A hidden place leaves search, the pin label and the street line. Re-running the import never un-hides a place or overwrites an admin's edit. Admins add public places only (streets, estates, churches, schools, junctions), never a customer's home or anything taken from an order.

### Templates to submit to Meta before launch

| Template | Category | Used for |
| --- | --- | --- |
| `agent_new_job` | Utility | Job alert when web push fails |
| `kyc_status` | Utility | Agent approval or rejection |
| `payout_sent` | Utility | Agent and rider earnings paid |
| `order_followup` | Utility | Late updates if a dispute runs past 24 hours |
| `repeat_list_offer` | Marketing | Weekly "repeat last market list" to opted-in customers |

Rules for every template (founder decision, 11 Dec 2026):

- **No business name is written into a template.** Where the brand appears, it is a variable filled from the setting `whatsapp.brand_name` ("Runns by Kopkad"), so the product always reads as a Kopkad product and a rename never needs a new Meta review.
- The sender's display name (set on the number in WhatsApp Manager) is the main brand signal; it should read "Runns" or "Runns by Kopkad", consistent with the website.
- Meta's own rules still apply: a template can't start or end with a variable, and too many variables for its length gets it rejected, so each body keeps enough fixed words around them.
- Language code `en`, matching what the code sends.
- `agent_new_job` (approved wording, Utility, 11 Dec 2026): "Job alert for your agent account: run order {{1}} near {{2}} is waiting for you. Fee: ₦{{3}} for {{4}} items. Reply ACCEPT within 90 seconds to take it.", with a quick-reply button "Accept". {{1}} = order code, {{2}} = where the shopping happens, {{3}} = the agent's fee, {{4}} = item count. The order code is what makes Meta treat it as Utility; an earlier "New order… You earn…" wording was flagged as Marketing.
- `{{2}}` in offers is the display name of the market closest to the delivery spot ("Itam market"), or the customer's "Buy from" place. Never a bare community, the city, or the customer's own landmark or address (founder, 11 Dec 2026).

## 5. Order, payment and dispute design

Every naira moves through a double-entry ledger, and agents earn only when the order reaches Completed. The order is a strict state machine: each transition is one database transaction, guarded by a row lock, and writes an event.

![Order state machine](diagrams/order-state-machine.png)

Settled means all payouts, refunds and fees for the order have posted and the order's holding account is back to zero.

### Collection

1. On the first quote, create a Paystack customer (WhatsApp profile name + phone) and one dedicated virtual account (DVA) for that customer. Reuse it for every future order.
2. Issue the account number only after an agent in the zone has soft-accepted, so you never collect money you cannot fulfil.
3. `charge.success` webhook: verify the HMAC signature, dedupe on `reference`, match to the customer's single open order. Exact or higher amount → Funded (excess becomes credit). Lower → ask for the balance.
4. Diaspora and card payers get a Paystack checkout link instead of the DVA.

### Working capital without funding

Paystack credits Nigerian collections to the transfer balance on the next working day ([Paystack](https://support.paystack.com/hc/en-us/articles/11399428430108-Manual-payouts)), and a transfer fails if the balance is short. So the money a customer pays today cannot fund their agent's tranches today unless Runns already holds a float. The self-funded path:

1. **Weeks 1–4: next-day runs only.** Order and pay by 21:00, delivered the next day in a chosen slot (morning, afternoon or evening). The customer's money has settled before the agent shops, so Runns needs no float. This also fits the core customer: a working household that plans tonight and receives tomorrow evening.
2. **Build the float from profit.** Keep the extra ₦84 per order earned while the free 1,000 messages last, plus any profit above break-even (35 orders a day), in the Paystack balance as the float.
3. **Open same-day runs up to the float.** The dispatcher accepts same-day orders only while today's open tranches fit inside the float; above it, the bot offers the next-day slot. Same-day can carry a small express premium.
4. **Ask Paystack and Monnify** whether a PT account or an instant-settlement option lets collections fund same-day transfers; if yes, step 3 arrives sooner.

### Releasing item money: Split-Milestone Escrow

Agents never spend their own cash, and traders are never registered. Runns releases the item budget to the agent's bank account in tranches; the agent pays any trader by transfer or cash, and each new tranche unlocks only when the last one is proven spent. "Escrow" is the internal name only; customers see "Your money is held safe until you confirm delivery."

![Split-Milestone Escrow](diagrams/split-milestone-escrow.png)

| Tier | Qualifies after | Tranche cap | Worst-case loss if the agent vanishes |
| --- | --- | --- | --- |
| T0 New | KYC, bank name match and guarantor call | ₦10,000 | ₦10,000 |
| T1 Trusted | 15 completed orders, no upheld fraud dispute | ₦25,000 | ₦25,000 |
| T2 Lead | 60 orders, under 2% disputes, guarantor re-verified | ₦60,000 | ₦60,000 |

Rules (all values live in `settings`):

- **M1 unlock:** a live selfie in the PWA (or a selfie holding the proof-code card in WhatsApp mode). The location is recorded with a place label and refused only when it is far from the run (`checkin.slack_km`). Runs are not tied to a market (Phase 4B §3.17): there is no shopping area. Tranche 1 = the item budget or the tier cap, whichever is smaller.
- **Where agents buy:** anywhere that meets the list and the budget, with nothing to tap. The customer may name a place ("Buy from a specific place?"); then the agent is told "Customer wants it from {label}", prices come from that market if it is a known one, and the delivery fee uses the distance bands from that place. Otherwise items are priced at the city-wide median and the delivery fee is a flat amount per vehicle for the customer's zone (Phase 4B §3.17). Every purchase still needs a camera photo and a price; a price over the limit still needs the customer's OK.
- **M2 unlock:** item photos (in-app camera only) with prices entered that account for at least 90% of the money released so far. Any item more than 20% above the weekly median pauses the next tranche for an ops check.
- **Extra approval:** when a Type B item runs over its buffer and the customer taps Approve, the extra amount is released as its own small tranche.
- **M3 reconcile:** money released but not proven spent stays in `agent_float` and is netted from the agent's fees at completion.
- **Recovery order for a shortfall:** agent fees on the order, then the agent's trust reserve, then the guarantor. The trust reserve is 10% of each payout, held until it reaches ₦5,000 and refunded when the agent leaves in good standing.
- **Dispatch rule:** a basket larger than 2 × an agent's tranche cap goes to a higher-tier agent. This keeps tranche costs (₦25 + ₦50 stamp duty on each tranche of ₦10,000 or more) and risk down at the same time.
- **Phase 2 bonus:** agents can tag a stall number when they buy, giving you a ranked list of the stalls to recruit as "Runns Verified".

WhatsApp-mode agents follow the same milestones; their M1 and M2 proof is a location pin and photos showing the order's proof code (Section 4), and they are capped at T1.

### Payouts and refunds

- Shopping and delivery fees post to agent and rider wallets at Completed. Pay out in one daily batch at 18:00 (one transfer per agent per day instead of per order); instant withdrawal on request with the fee passed on.
- Unused budget: default to Runns credit on the next order, with a one-tap "Refund to my bank" that pays the sender account captured from the DVA webhook. Confirm the credit model with counsel first.

### Ledger accounts

| Account | Holds |
| --- | --- |
| `customer_funds:{order}` | Money received for one order until it settles |
| `agent_float:{agent}` | Item money released to an agent and not yet receipted |
| `agent_wallet:{agent}` / `rider_wallet:{rider}` | Earned fees awaiting payout |
| `customer_credit:{customer}` | Change kept as credit |
| `platform_revenue` | 15% commission + service fee |
| `provider_fees` | Paystack, transfer and stamp duty costs |
| `agent_reserve:{agent}` | Agent trust reserve (10% of early payouts, refundable) |
| `dispute_losses` | Refunds Runns pays for upheld disputes, until recovered from the at-fault agent's later earnings |
| `agent_debt:{agent}` | What an agent owes Runns after an at-fault dispute; reduced by `disputes.recovery_share_bp` of each later order's earnings |

Nightly reconciliation compares the ledger with the Paystack balance and transfer list; any gap opens an admin alert.

### Disputes

Decided by the founder on 11 Dec 2026 and built in Phase 4B. Runns doesn't sell goods: the customer checks the items at the gate, and the delivery PIN accepts them.

- **Only at the gate, before the PIN.** The customer taps Report a problem instead of giving the PIN (`arrived → disputed`). There is no report after delivery.
- **Rules:** bought items only; reasons spoiled, wrong item or short quantity; a camera photo; items bought within the customer's limit cannot be disputed for preference; the refund is at most what the item cost.
- **Replies:** the agent (and the rider, if the bags changed hands) gets `disputes.reply_minutes` (10) to give their side. Admin decides within `disputes.sla_minutes` (30) inside 07:00–19:00, from an evidence pack (in-market photo, time and place, price, hand-off time, the customer's photo, a chat excerpt).
- **Outcomes:** upheld, partial or rejected, with a fault on the shopping agent or the rider. With no one at fault (the trader or the produce), the report can only be rejected: no refund without an at-fault agent.
- **Penalties:** three upheld at-fault disputes in 30 days suspend the agent (a critical guarantor alert while they owe money); three rejected reports put a customer on card-only payments.

Money:

- An upheld or partial refund is paid by Runns from `dispute_losses`, back the way the customer paid (Runns credit only if `refunds.credit_enabled` is on).
- The at-fault agent is still paid for the order in full, and **owes** the refund (`agent_debt:{agent}`). Runns keeps `disputes.recovery_share_bp` (50%) of each later order's earnings until it is cleared.
- The wallet and the trust reserve are never touched for a dispute, nothing is held from payouts, and a debt does not block withdrawals. Guarantor recovery, when needed, is recorded by owner or finance.
- Boards: `customer-report`, `customer-report-sent`, `agent-dispute`, `disputes` (admin); the "You owe Runns" account card and the after-delivery wording still need redrawing (Phase 4B handoff §5).

Naming rule: "escrow" and "Split-Milestone Escrow" are internal engineering terms only and must never appear in the bot, the tracking page, ads or the landing page. Public copy says "Your money is held safe until you confirm delivery." Holding customer funds is regulated whatever it is called, so a fintech lawyer should still review the flow and Paystack's terms before launch.

## 6. Data model and API surface

Thirty-three tables (including \`rider\_positions\` and \`handoff\_requests\`, Section 4) cover Phase 1; all use UUID keys, `created_at`/`updated_at`, money as `BIGINT` kobo, and soft delete only where audit requires it.

| Domain | Tables | Key fields and rules |
| --- | --- | --- |
| Identity | `customers`, `customer_addresses` | `wa_phone` unique (E.164), `wa_name`, `dva_account_no`, `credit_kobo` (derived from ledger), `acquisition_source`, `ctwa_clid`, `ref_code`; addresses store `geom POINT`, landmark, zone\_id |
| Supply | `agents`, `agent_kyc`, `guarantors`, `agent_availability` | `transport_mode` (foot, bicycle, motorbike), `tier` (T0–T2), `status` (pending, active, suspended), home market, bank account (name-matched), NIN result, selfie URL, liveness score, rating, penalty points |
| Geography | `markets`, `zones`, `places` | Markets registry (point + radius, status pending/active/rejected; internal only, never shown to customers); zone polygon, fee bands; places = roads (lines), areas and landmarks from OpenStreetMap or admins, with `hidden` and admin-edit flags that survive re-imports |
| Pricing | `price_index_items`, `price_observations`, `fee_rules` | Item name + aliases (English, Pidgin, Ibibio), unit (paint bucket, mudu, bunch), weekly median from agents' receipts; fee rules versioned with effective dates |
| Orders | `orders`, `order_items`, `order_legs`, `order_events` | Order `status`, market, zone, totals, `quote_version`; item `type` (A or B), budget or quantity, buffer, actual price, photo, tranche id, optional stall tag; legs = shop and deliver, each with its own agent |
| Money | `payments`, `transfers`, `ledger_accounts`, `ledger_entries` | Provider reference unique; transfer `idempotency_key`; entries always balanced per `journal_id` |
| Trust | `disputes`, `dispute_evidence`, `media` | Reason enum, outcome, resolver, SLA timestamps; media with SHA-256, EXIF/GPS, capture source (in-app camera or WhatsApp) |
| Messaging | `conversations`, `wa_messages`, `wa_templates` | Conversation state + context JSON, window expiry, free-entry expiry; every message logged with direction, type, pricing category, cost estimate |
| Growth | `campaigns`, `ref_codes`, `attribution_events` | Ref code → campaign, channel, creative; events sent to Meta Conversions API with status |
| Admin | `admin_users`, `audit_log`, `settings` | Roles: owner, ops, finance, support, marketing; TOTP required; every admin write logged with before/after |

### API surface (versioned under `/v1`)

| Group | Endpoints | Consumer |
| --- | --- | --- |
| Webhooks | `GET/POST /webhooks/whatsapp`, `POST /webhooks/paystack`, `POST /webhooks/monnify` | Meta, payment providers |
| Agent app | `POST /agent/auth/link`, `GET /agent/jobs`, `POST /agent/jobs/{id}/accept`, `POST /agent/orders/{id}/checkin`, `POST /agent/orders/{id}/items/{item}/purchase`, `POST /agent/orders/{id}/handoff`, `POST /agent/orders/{id}/deliver`, `GET /agent/home, GET /agent/runs, GET /agent/runs/{id}, GET /agent/wallet, GET /agent/wallet/transactions, POST /agent/withdrawals, GET/PATCH /agent/profile, GET /agent/statements/{month}` | Agent PWA |
| Onboarding | `POST /onboarding/agents`, `POST /onboarding/agents/{id}/selfie`, `POST /onboarding/agents/{id}/bank` | Agent PWA, landing page |
| Public | `GET /track/{token}`, `POST /leads` | Tracking page, landing page |
| Admin | `/admin/overview`, `/admin/orders`, `/admin/orders/{id}/actions`, `/admin/agents`, `/admin/kyc`, `/admin/disputes`, `/admin/finance/*`, `/admin/pricing/*`, `/admin/campaigns`, `/admin/broadcasts`, `/admin/settings`, `/admin/audit` | Next.js dashboard |

Agent sign-in uses a one-time magic link sent inside an open WhatsApp window (free) rather than an SMS OTP. Admins use email + password + TOTP. Dashboard live views poll every 10 seconds in Phase 1; move to Server-Sent Events when order volume justifies it.

## 7. Dispatch, fraud controls, security and operations

Dispatch is a simple scored queue in Phase 1; fraud controls matter more than clever matching at 30 agents.

### Dispatch

- **Run type by load and distance.** Under 4 km and under \~15 kg estimated weight → bicycle end-to-end. Otherwise foot agent shops and a motorbike rider takes the delivery leg. Thresholds live in `settings`, not code.
- **Score = proximity to market + tier + acceptance rate + rating − active load.** Offer to the top agent for 90 seconds, then the next; after 3 misses, alert ops.
- **Hand-off.** Foot agent and rider meet at a named gate; the rider enters the foot agent's 4-digit code to take custody, which closes the shopping leg.
- **Batching (Phase 1.5).** Two orders from the same market to nearby pins within 20 minutes can share a rider; this is your biggest margin lever after the service fee.

### Fraud controls

| Risk | Control |
| --- | --- |
| Agent pockets item money | Split-Milestone tranches capped by tier, trust reserve, guarantor called on first offence (Section 5) |
| Recycled or fake item photos | In-app camera only, location and place label recorded, timestamp, perceptual-hash check against past photos; WhatsApp-mode photos must show the order's proof code |
| Inflated prices on Type B items | Compare against the weekly price index; flag items more than 20% above median for review |
| Fake agent identity | NIN match + selfie liveness + bank account name match; reject if names differ |
| Customer false dispute | Evidence pack; per-customer dispute rate; three rejected disputes = card-only payments |
| Collusion between agent and trader | Rotate traders flagged by repeated over-median prices; spot-check calls from ops |

### Security and compliance

- Verify every webhook signature (Meta `X-Hub-Signature-256`, Paystack HMAC-SHA512) and reject unsigned calls.
- Secrets in the host's secret manager; never in the repo. Rotate the WhatsApp system-user token on a schedule.
- Encrypt NIN and bank numbers at the column level; store selfies in a private bucket with signed URLs that expire in 5 minutes.
- Rate-limit per phone number to stop abuse of the AI parser and DVA creation.
- NDPA 2023: privacy notice in message 1, consent logged, retention policy (KYC kept while active + statutory period), data subject deletion on request.

### Operations and observability

- **Alerts:** webhook silence over 5 minutes in operating hours; payment received with no state change in 2 minutes; order stuck in any state past its SLA; ledger imbalance.
- **Runbooks:** Paystack down (switch to Monnify), WhatsApp number flagged (quality rating drops), agent no-show, customer unreachable at the door.
- **WhatsApp number health:** monitor the quality rating and messaging limit tier daily; a blocked number stops the whole business, so register a second verified number as a standby.

## 8. Admin dashboard scope and KPIs

The admin dashboard has ten screens and one job: let two ops people run the day and let you see whether each order and each ad naira made money. The wireframes are in the separate Design artifact.

| Screen | What it answers | Key actions |
| --- | --- | --- |
| Overview | Are we healthy right now and this week? | Date range, market filter |
| Live orders | Which orders are stuck or late? | Reassign agent, message customer, cancel and refund |
| Order detail | What exactly happened on this order? | Timeline, photos, ledger lines, manual state override (logged) |
| Agents | Who is online, performing, risky? | Approve KYC, change tier, suspend, set float limit |
| Disputes | What needs a decision in the next 30 minutes? | Side-by-side market vs doorstep photo, uphold, reject, partial |
| Finance | Does the ledger match Paystack? | Payout batch approval, refunds, reconciliation report |
| Pricing | Is the price index fresh? | Edit items and aliases, approve weekly medians, fee rules |
| Growth | Which campaign brings funded orders at what cost? | Ref codes, campaign spend entry, broadcast templates |
| Places | Can customers find their street, and does tracking name the road? | Search places, add a road (points along it), area or landmark, edit admin additions, hide or unhide any place; duplicate warning within 200 m |
| Settings | Platform controls | Markets, zones, operating hours, SLAs, feature flags, admin users |

### Agent portal (mobile web, same Next.js app, agent role)

Agents and riders sign in to a phone-first view of their own data. The wireframes are the four Agent screens on the canvas.

| Screen | What it answers | Key actions |
| --- | --- | --- |
| Home | What did I earn today, and what is my current run? | Online/offline toggle; money-for-this-run card (released, proven, left to unlock); add item photo or continue on WhatsApp; tier progress |
| My runs | What have I done, and what did each run pay? | Filter by week, month, disputed; per-run breakdown (fees, WhatsApp message cost, money released vs proven, rating, photos); download statement |
| Wallet | What will I be paid, and when? | Available balance, 18:00 auto payout, instant withdrawal (transfer fee shown), run money still with the agent, trust reserve, itemised transactions, payout history |
| Profile | Am I verified, and how do I work? | Verification status, bank account, run channel (WhatsApp bot or app, with the cost and tier trade-off), transport, home market, job alert channel, help, sign out |

The portal is read-mostly and free to use; it sends no WhatsApp messages, so viewing it costs the agent nothing.

### KPI set (replaces the PRD's four)

| KPI | Definition | Phase 1 target |
| --- | --- | --- |
| Funded rate | Funded orders ÷ quotes sent | Set after week 2 baseline |
| Completion rate | Completed ÷ funded | >92% (PRD) |
| Dispute rate | Upheld + rejected disputes ÷ completed | <3% (PRD) |
| Turnaround | Funded → completed, median | <75 min bicycle, <90 min motorbike (PRD) |
| Contribution per order | Runns revenue − variable costs, from the ledger | About ₦200 on every order, never below ₦190 |
| CAC per funded order | Ad spend ÷ first funded orders, by campaign | Paid back by the customer's contribution within 90 days |
| 30-day repeat rate | Customers with a 2nd funded order within 30 days | Set after first cohort |
| Message cost per order | Billable customer-side WhatsApp messages × rate ÷ completed orders (agent-side is billed to agents) | ≤ ₦90 |
| Active verified agents | Agents with ≥ 1 completed order in 7 days | 30+ by day 60 (PRD) |
| Agent earnings per active day | Fees paid ÷ active agent-days | Track; falling earnings predict churn |

## 9. Go-to-market and campaign plan

Recruit supply before you buy demand, then put most paid spend into Click-to-WhatsApp (CTWA) ads optimised on funded orders, not on clicks. CTWA is the right channel twice over: it opens a 72-hour free messaging window, and its click ID lets you send funded orders back to Meta so the algorithm learns who actually pays.

### What I can run for you, and what needs a connection

| Task | Status today | To unlock |
| --- | --- | --- |
| Ad copy, creative briefs, scripts, landing page | Ready now | Nothing |
| Organic scheduling and analytics (Facebook, Instagram, TikTok) | Metricool is connected, but only to your "Grow wealth" brand | Add Runns pages as a new Metricool brand |
| Paid Meta ads: build, read, pause, scale | No ads connector in this account | Connect a Meta Ads connector (e.g. Adspirer Social Ads or Windsor.ai for Paid Media); you keep budget approval and billing |
| Weekly optimisation report | Possible as a scheduled task once ads data and the dashboard's Growth export are reachable | One of the above + dashboard API key |

I cannot sit on campaigns minute by minute. The realistic loop is a weekly scheduled review plus on-demand changes when you ask.

### Sequence

| Phase | Window | Goal | Main channels |
| --- | --- | --- | --- |
| Supply recruiting | 3 weeks before launch | 30 KYC-approved agents (10 foot, 12 bicycle, 8 motorbike) | Facebook/Instagram lead ads to the agent form, market-association meetings, flyers at Itam and Akpan Andem gates, okada park visits |
| Waitlist and pilot | 2 weeks before launch | 300 waitlist numbers, 20 paid concierge orders | Landing page, organic "market price today" posts, office and campus outreach |
| Launch | Weeks 1–4 | Baseline CAC and funded rate | CTWA ads within \~8 km of the two markets, referral code for pilot customers |
| Growth | Weeks 5–12 | CAC below 3 × contribution, 35% 30-day repeat | Scale winning ad sets, diaspora campaign, estate and church partnerships |

### Audiences

- **Uyo households:** adults 24–55 within \~8 km of Itam and Akpan Andem; interest layers for cooking, groceries, parenting, working professionals. Test broad targeting against interest stacks.
- **Students and young workers:** University of Uyo area, smaller baskets; push minimum order value or scheduled weekly runs.
- **Diaspora sponsors:** people in the UK, US, Canada and other Nigerian cities with Akwa Ibom or Uyo interests; offer "send a market run to Mama" with card checkout.
- **Retargeting:** people who messaged but did not pay (needs consented marketing templates) and landing-page visitors (Meta Pixel).

### Creative angles to test first

| Hook | Example line | Format |
| --- | --- | --- |
| Market without the stress | "Itam market don reach your door. Send your list for WhatsApp." | 15-second Reel: agent shopping, doorstep hand-over |
| You set the price | "₦1,000 pepper means ₦1,000 pepper. No surprise." | Static carousel showing Type A items |
| Proof you can see | "See photo of every item before e reach you." | Screen recording of the tracking page |
| Diaspora love | "Mama's market list, paid from London, delivered in Uyo." | Testimonial-style video (real customers only) |
| Earn with us (supply) | "No okada? No problem. Shop for Runns inside Itam and earn daily." | Lead ad + short agent story |

Organic engine: a daily "Itam price today" post (5 staple items with photo and price) built from agents' receipts. It feeds the price index, earns trust, and gives you content every day for free.

Lead story: Runns exists because its founder's wife gets home late from work and the household has no help, while delivery apps such as iDeliver lean on supermarkets and partner stores that do not match how Uyo actually shops. Tell that story in the founder's own voice (a 30–45 second video and a pinned post). It names the core customer better than any targeting: working couples and parents who finish late, cannot reach Itam before it closes, and want market prices, not supermarket prices. Add "working couples with late shifts" as the first audience to test.

### Tracking and attribution

- Every ad and link carries a ref code in the pre-filled WhatsApp text (e.g. "Hi Runns RX-IG-07"); the bot strips it and stores it on the customer.
- CTWA messages carry a `referral` object with the ad ID and `ctwa_clid`; store both on the first message.
- Send `LeadSubmitted` when a list is submitted and `Purchase` (with naira value) when an order is funded, via the Conversions API for Business Messaging (`action_source: business_messaging`).
- Landing page: Meta Pixel + server-side Conversions API, UTMs mapped to the same ref codes.

### Budget proposal (for you to approve)

Start with a 14-day test of about ₦300,000: 60% customer CTWA, 25% agent recruiting, 15% diaspora. Optimise for conversations until a campaign logs roughly 50 Purchase events a week, then switch to purchase optimisation. Do not scale before Gate 3 in Section 10. Because Runns is chasing volume on a thin margin, judge ads on CAC payback within 90 days rather than first-order profit.

### Optimisation rules (weekly)

1. **Kill:** pause an ad set that has spent 3 × the target CAC with no funded order.
2. **Scale:** raise budget about 20% every 3 days on ad sets below target CAC; never double overnight, it resets learning.
3. **Refresh:** replace a creative when frequency passes 3 or its click-through rate falls 30% below its first-week level.
4. **Fix the funnel before the ads:** if funded rate drops, look at message 2 (quote) and message 3 (payment) wording before touching targeting.
5. **Report:** spend, conversations, funded orders, CAC, contribution, repeat rate by campaign, plus three changes for next week.

## 10. Build plan, scale path and open questions

Run a manual concierge pilot in December while the software is built, and launch publicly only after three gates are passed. December is peak market season in Akwa Ibom; serving it by hand gives you real prices, real objections and 20 paying customers before a line of payment code ships.

![Roadmap](diagrams/roadmap.png)

Dates assume one engineer working with Claude Code; each phase ends with a handoff, not a calendar date.

### Build phases and the handoff loop

Five phases, each built spec-first by Claude Code and handed back to Claude (claude.ai) before the next one starts.

| Phase | Scope | Done when |
| --- | --- | --- |
| 1 · Foundation | One repo: FastAPI API with an in-process Postgres job worker, Next.js web, Postgres/PostGIS, object storage, local Docker stack, deployment to the free tiers (API on Render, web on Vercel, Supabase, Cloudflare R2), nightly backups to R2, CI/CD (CI API with image build, CI web, dev→main guard, Render and Vercel deploy on merge to main with a post-deploy health check), admin login with TOTP, settings and fee rules seeded, docs and wireframes in the repo | `make up` runs everything, CI is green, the production API on Render answers `/healthz` against Supabase, the web app on Vercel serves sign-in, an admin can sign in |
| 2 · WhatsApp ordering | Webhook, message log, conversation engine, English text and voice list parsing, markets, zones, price index, cost-plus quote, order state machine up to Awaiting payment | A sandbox customer gets a correct quote for a typed or voiced list |
| 3 · Money | Paystack DVA and webhooks, ledger, Split-Milestone Escrow, payouts, refunds, float guard, reconciliation, unit-economics test | A test order goes from Funded to Settled with a balanced ledger and ₦200 profit |
| 4 · Agents and delivery | Onboarding and KYC, dispatch, WhatsApp agent mode, agent portal, rider matching, Trip mode, live tracking page, disputes | A full order runs end to end with a foot agent and a rider |
| 5 · Admin, growth, launch | Admin dashboard screens, landing page, ref codes and Conversions API, hardening, runbooks, launch checklist | Ops can run a day from the dashboard; launch checklist signed off |

The loop for every phase:

1. Claude provides the phase prompt.
2. Claude Code writes `docs/specs/phase-N-<name>.md` and stops for approval.
3. After approval, Claude Code builds on `feat/phase-N-<name>` and opens a PR into `dev`.
4. Claude Code writes `docs/handoff/phase-N-handoff.md`: what was built, deviations, decisions needed, suggested PRD and wireframe changes.
5. The founder shares the handoff with Claude (or Claude reads it from the repo), and Claude updates this doc and the wireframes if needed, then writes the next phase prompt.

### Scale path to full web and mobile apps

- **Phase 2:** add `channel = web | app` customers with optional accounts (phone OTP); reuse the same order, payment and ledger services. A React Native or Expo app can share TypeScript types generated from the OpenAPI schema.
- **When to split services:** only when one module needs independent scaling (likely the WhatsApp gateway or dispatch). Until then the monolith with a worker is cheaper and faster.
- **Data:** add a read replica and a daily export to a warehouse (BigQuery or ClickHouse) once dashboards slow the primary database.
- **Stall marketplace:** the stall tags agents log when they buy become the shortlist for "Runns Verified" stalls.

### Open questions for you

- [ ] Which Paystack business category will Runns register under, and does it trigger mandatory customer BVN validation for DVAs?
- [ ] Will you hold change as Runns credit, or always refund? Needs a legal opinion.
- [ ] Who collects the weekly price index, and is that paid work for agents?
- [ ] Operating hours and Sunday policy for each market.
- [ ] Minimum basket (₦5,000 suggested); service fee set at a flat ₦200.
- [ ] Which KYC vendor, and the budget per agent check.
- [ ] Do Chowdeck, iDeliver or local runners already serve open-market orders in Uyo, and at what price? Check each against the ₦2,650 Runns charges on a ₦20,000 basket.
- [ ] Brand assets: logo, colours and domain for the landing page and dashboard. Domain decided: `runns.kopkad.ng`, listed in the Kopkad Suite on kopkad.ng (that link also supports the WhatsApp display-name review).

## 11. Intelligence layer: Runns decides, people choose

Decided with the founder, 10 Dec 2026. Runns is meant to work like an assistant, not a form. The system does the coordinating and the routine decisions; people see one recommended choice and can change it. Every feature is judged by one test: **does the customer or agent tap less, or think less?** If neither, it is not built.

### Principles

- **Recommend, don't interrupt.** Each decision point shows a pre-filled answer with a one-line reason and a way to change it. No screen asks the customer to compare options the system can rank.
- **Act only inside the customer's own rules.** The AI never moves money on its own judgement. It acts within standing instructions the customer has set (below), and asks only outside them. Money rules from section 5 (tranches, PIN, ledger) are unchanged.
- **No price advice during shopping.** The agent buys what the customer listed, within the customer's limits; market prices are agreed face to face, so Runns does not guide agents on price. Interrupting the customer while the agent waits at a stall slows the order, so the customer gets price guidance only when writing the list and after the order. During shopping they see an approval only when a price is outside their own rules.
- **Every AI decision is explainable and logged**: input, output, model or rule, reason shown, and whether a person overrode it.
- **Cost is a budget, not an afterthought.** Order profit is about ₦200, so AI spend is capped per order (below).

### Customer: ordering in about two taps

1. **"What do you need?"** One box: type, speak, photograph a handwritten list, or "Same as last time". The parser turns it into items, units and quantities.
2. **One ready card**: items with estimated prices for today, a suggested budget, delivery to the default place, As soon as possible, and the agent already chosen. The customer taps Pay, or changes any line.

- **The agent is chosen, not picked.** The best match is shown with a one-line reason ("4 min away · 4.9 from 120 orders · bicycle"), with Change for people who care. The separate agent step is removed.
- **List-time price guidance**: "Tomatoes cost about ₦1,800–2,200 a basket in Uyo this week" (the city-wide median, or the named market's prices when the customer names one). Shown as information, not a warning.
- **Standing instructions**, the customer's own rules:
  - auto-approve up to ₦X (or Y%) over an item's estimate;
  - substitutes allowed, per item or category ("plum tomatoes if salad tomatoes are bad; never change the rice brand");
  - skip, or ask, when an item is missing;
  - default delivery place and time.

  Approvals inside these rules are decided automatically and shown in the order timeline. Only those outside them reach the customer.

- **How rules get set: one question at a time, at the right moment** (founder decision, 10 Dec 2026). There is no setup screen to fill in. Each rule is asked as a one-tap question, triggered by what the customer just did, so the answer is obvious:
  - after they approve an overage by hand: "Approve differences like this automatically next time? Up to ₦300 · Up to ₦500 · Always ask me";
  - after they accept a substitute: "When salad tomatoes are bad, is plum tomatoes always OK?";
  - after an item was missing: "Next time something's missing: skip it, or ask me?";
  - after a delivery to a new place: "Make this your usual delivery place?";
  - after repeats (the same kind of decision 3 times), the question offers their own numbers ("You've approved small differences 3 times. Do it automatically up to ₦300?").

  Rules for the questions:
  - never before payment on a first order, and never while an agent is waiting: the question appears after the answer has gone to the agent, or on the order page after delivery;
  - at most one question per order; "Not now" stops that rule being asked about for 30 days;
  - each question ends with a **More about rules** link (founder decision, 10 Dec 2026) to a rules page in the customer's account:
    - what rules are and what Runns does with them, in plain words ("Runns only decides for you inside rules you set; everything else still asks you");
    - the rules the customer has set, each with when it was set and a Remove button;
    - **Add a rule**: the rule kinds not set yet, each asked as its usual one question;
    - "Turn off all automatic decisions", which makes every approval ask again;
  - undo also happens where a rule acts: every automatic decision in the order timeline reads "Approved by your rule · Change", and Change asks that rule's question again (including "Always ask me", which switches it off);
  - every answer is stored with when and where it was given (`customer_rules`, with `source` = the question it came from).

### Agent: less typing, fewer mistakes

The agent never changes what the customer listed, and Runns gives no price guidance at the stall (founder decision, 10 Dec 2026: prices are agreed face to face and market realities differ).

- **Photo check before it reaches the customer**: is it the item on the list, does it look fresh, is the quantity plausible? No price check. A doubtful photo goes back to the agent first ("This looks like water leaf, not ugwu").
- **The list arrives sorted by where items are usually bought** (learned from agents' purchase places and photo times), since agents may buy anywhere.
- **Voice item recording**: "tomatoes two thousand" plus the photo fills the item, as in WhatsApp mode.

### After the order: the Kopkad layer (financial wellbeing)

Runns is a Kopkad product, so it helps people spend and save well.

- **Personal budgeting insights** (allowed; uses the customer's own orders):
  - "This order came in ₦1,400 under your budget";
  - "Your soup ingredients cost 12% less than last month";
  - "Tomato prices usually rise in January; buying your usual 3 baskets now has saved others about ₦2,400". Once price history exists, this is phrased as information, never pressure.
- **Save the difference**: one tap to move an under-budget amount into Kopkad Wealth savings (a link to the Kopkad Wealth product; Runns never holds savings).
- **Investment education** (general only):
  - sector or asset-class topics only: what money-market funds, treasury bills or stocks are, and how they work;
  - never a specific company, fund, brand or security, never timing ("buy now"), and never tied to the customer's personal data as a recommendation;
  - every such card carries the disclaimer: *"For general education only. This is not financial advice. Investments can lose value. Do your own research or speak to a licensed adviser before you invest."*
- Before this ships, Kopkad's counsel confirms the wording sits outside SEC Nigeria's investment-adviser rules. A disclaimer does not turn personal advice into education; the content itself must stay general.

### Guardrails

- The AI never initiates a transfer, refund or payout, and never changes a price limit. It decides only approvals that fall inside a customer's written rule, and the ledger records them as `auto_approved` with the rule id.
- Off-topic guard and rate limits as in section 4 and section 7.
- A customer can switch off auto-decisions with one setting; then every approval asks.
- Models never see PINs, OTPs, bank details or NIN data.

### Cost budget per order

- Target ≤ ₦15 of AI spend per order, hard cap ₦25 (setting `ai.order_budget_kobo`), tracked per order on the admin finance screen.
- Order of preference: rules and lookups first, a small model second, a large model only for hard cases (handwritten-list photos, unclear voice notes).
- Cache repeat lists and item matches. Batch the photo checks.

### AI providers for the MVP: free tiers first (founder decision, 10 Dec 2026)

No paid AI subscription until order volume pays for it. The code today supports only Anthropic for parsing and Deepgram for speech (`PARSER_PROVIDER`, `SPEECH_PROVIDER`, both off in production). **The free providers replace them for every AI use in the app, now, not only in the intelligence stage** (founder decision, 10 Dec 2026):

| Use | Interface | Was | Now |
| --- | --- | --- | --- |
| Typed list lines matched to the catalogue (web and WhatsApp) | `ParserProvider.map_lines` | Anthropic | Groq text → Cloudflare → Gemini (if set up) |
| List photos, scans and PDF pages read | `ParserProvider.read_list` | Anthropic vision | Groq vision → Cloudflare → Gemini (if set up) |
| Voice notes transcribed, with market words as hints | `SpeechProvider.transcribe` | Deepgram | Groq Whisper (`prompt` carries the key terms) → Cloudflare Whisper |
| WhatsApp agent photos: proof code read (Phase 4B) | `ParserProvider.read_code` | Anthropic vision (built in 4B) | Groq vision → Cloudflare |

This is a standalone change (prompt `ai-free-providers`), done after Phase 4B. The intelligence stage then reuses the same adapter. The details:

- **Only services that need no dollar card, prepayment or deposit** (founder decision, 10 Dec 2026):
  - **Groq** free tier (main provider): no card; text, vision (item photos) and Whisper speech-to-text;
  - **Cloudflare Workers AI** on the Workers Free plan (backup): 10,000 Neurons a day, no card;
  - **Google Gemini** (optional): only if a Google AI Studio key can be created without Google asking for a card or the $30 prepayment at any step. Google Cloud billing in Nigeria needs a card and a $30 (or naira-equivalent) prepayment, which the founder will not make (it blocked Maps). If AI Studio asks for billing, Gemini is skipped; nothing depends on it.

  Not used: Anthropic (paid), Deepgram after its trial credit, OpenRouter (50 free requests a day; more needs a $10 dollar-card top-up), and any paid tier. Moving to a paid tier is a later founder decision, once orders pay for it.
- **One OpenAI-compatible adapter** behind `ParserProvider` (and the speech and vision ports). Groq, Gemini and Cloudflare Workers AI all expose that interface, so each provider is configuration (base URL, model, key), not code.
- **A fallback chain per task**, moving to the next provider on a rate-limit or error:
  - text (list parsing, rule questions): rules → Groq → Cloudflare → Gemini (if set up) → none;
  - photos (item and freshness check): Groq vision → Cloudflare vision → Gemini (if set up) → none;
  - voice notes: Groq Whisper → Cloudflare Whisper → none.
- **Works with AI off.** When every quota is used up, customers edit the list by hand and agents' photos go through unchecked. No order or money step depends on a model.
- **Personal data stays in Runns.** Only list text, item photos and voice audio are sent; never names, phones, addresses, PINs, bank or NIN data. This matters more on free tiers, whose terms can let the provider use the data.
- **Track usage per provider and per day** (calls, 429s, fallbacks) on the admin finance screen. Free limits change without notice; when they start refusing calls regularly, that is the signal to consider a paid tier (a founder decision; paid tiers need a card).
- Estimated MVP load: 20–50 orders a day × 3–5 model calls after the rules ≈ 100–250 calls a day, which fits the free tiers spread over two or three providers.

### Data to record from now (so predictions are possible later)

A `decision_log` for every recommendation and its outcome:
- price asked, price paid, seller location, item, market and time;
- approvals: kind, amount, decided by rule, customer or timeout;
- substitutions and skips;
- ETA predicted vs actual;
- the agent picked vs the agent who completed;
- photo-check verdicts and overrides.

These, plus the prices agents record, become the **price index** (item × market × day) behind the customer's list estimates and after-order insights. It is never shown to agents as advice. Until it has enough data, estimates come from the seeded price list (the Phase 2 price CSV, now a launch dependency) and admin updates.

### Stages

| Stage | When | What |
| --- | --- | --- |
| Stage 1 · assisted ordering | Before or right after launch (founder to decide); phase number set once the current Phase 4 work is pushed | One-box list, one ready card, agent auto-chosen, standing instructions with auto-approvals, list-time estimates from the seeded price list, photo check (item and freshness only), voice item recording, `decision_log`, AI cost tracking |
| Stage 2 · learning | After a few hundred orders | Price index from real purchases, predicted ETAs, agent quality scores in matching, buy-ahead tips, monthly spending insights, Save the difference, investment education cards |

## Sources

- [Meta: Pricing on the WhatsApp Business Platform](https://developers.facebook.com/docs/whatsapp/pricing)
- [ThisDay: Meta to charge businesses for WhatsApp messages from 1 October](https://www.thisdaylive.com/2026/08/30/meta-to-charge-businesses-for-whatsapp-messages-from-october-1/)
- [SleekFlow: WhatsApp Business API pricing](https://sleekflow.io/blog/whatsapp-business-price)
- [TechCrunch: WhatsApp bars general-purpose chatbots](https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform)
- [Paystack: Dedicated virtual accounts](https://support2.paystack.com/hc/en-us/articles/360009881760)
- [Paystack: Pricing](https://paystack.com/pricing)
- [Paystack: Stamp duty on NGN transfers](https://support.paystack.com/en/articles/7573314)
- [Meta: Conversions API for Business Messaging](https://developers.facebook.com/docs/marketing-api/conversions-api/business-messaging)
- [Chowdeck: What is Chowdeck](https://help.chowdeck.com/en/articles/16876603-what-is-chowdeck)
