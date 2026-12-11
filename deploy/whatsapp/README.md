# WhatsApp Cloud API

Runns runs fine without WhatsApp: until all five `WA_*` secrets are set, the webhook answers 503 and nothing is sent. Customers use the web. Turn WhatsApp on in two stages: Meta's **test number** first (no business verification needed), then the real number **+2349079095259** once Meta has approved the business.

## 0. Try it locally first (no Meta account)

```
# backend/.env
WA_APP_SECRET=sim-secret
WA_VERIFY_TOKEN=sim
WA_ACCESS_TOKEN=sim
WA_PHONE_NUMBER_ID=100000000000001
WA_BUSINESS_ACCOUNT_ID=sim
WA_GRAPH_BASE_URL=http://localhost:8099
SPEECH_PROVIDER=fake        # for the voice scenario

make up                     # API with its in-process worker on :8000
make wa-simulate            # --scenario happy (default)
make wa-simulate ARGS="--scenario voice"
make wa-simulate ARGS="--scenario no-pin"     # waits for the pin request (45 s)
make wa-simulate ARGS="--scenario offtopic"
make wa-simulate ARGS="--scenario outside"    # a pin in Lagos: polite decline + lead
```

The script runs a fake Graph API on `localhost:8099`, prints what Runns sends, posts signed customer messages to the webhook and posts Meta-style "delivered" statuses (with pricing) back. It ends with the number of business messages the order took (happy path: 3).

## 1. The Meta app and the test number (sandbox)

1. **Meta Business portfolio.** At business.facebook.com, create the Runns portfolio (or use the existing one).
2. **App.** At developers.facebook.com → My Apps → Create app → type **Business** → add the **WhatsApp** product, linked to the portfolio. Meta creates a WhatsApp Business Account (WABA) and a **test phone number**.
3. **Recipients.** WhatsApp → API Setup: add up to 5 phone numbers that may receive messages from the test number (yours, and anyone testing with you). Each confirms with a code.
4. **A permanent token.** Business settings → Users → **System users** → Add (role Admin) → *Add assets*: the app (full control) and the WhatsApp account (full control) → **Generate token** for the app with the permissions `whatsapp_business_messaging` and `whatsapp_business_management`, expiry **Never**. Copy it once.
5. **IDs.** WhatsApp → API Setup shows the **Phone number ID** and the **WhatsApp Business Account ID**.
6. **App secret.** App settings → Basic → **App secret** (Show).
7. **Verify token.** Any random string you make up (`openssl rand -hex 24`); you type it into Meta in step 9.
8. **Render** (dashboard → runns → Environment), all five or none:

   | Variable | Value |
   | --- | --- |
   | `WA_APP_SECRET` | app secret (step 6) |
   | `WA_VERIFY_TOKEN` | your random string (step 7) |
   | `WA_ACCESS_TOKEN` | system user token (step 4) |
   | `WA_PHONE_NUMBER_ID` | step 5 |
   | `WA_BUSINESS_ACCOUNT_ID` | step 5 |

   `WA_GRAPH_VERSION` is in `render.yaml`; leave `WA_GRAPH_BASE_URL` unset in production. Deploy. `/healthz` stays green; the API refuses to start if only some of the five are set.
9. **Webhook.** WhatsApp → Configuration → Webhook → Edit:
   - Callback URL: `{API_PUBLIC_URL}/v1/webhooks/whatsapp` (today `https://runns.onrender.com/v1/webhooks/whatsapp`)
   - Verify token: the string from step 7 → **Verify and save** (Meta calls `GET` with `hub.challenge`; Runns echoes it).
   - Webhook fields: subscribe to **messages** (this carries inbound messages and the delivery statuses with pricing).
10. **Smoke test from a real phone** (a recipient from step 3): send "Hi" to the test number, then the checklist below.

### Smoke-test checklist (record for the phase handoff)

- [ ] "Hi" → one welcome with the market list and the privacy link.
- [ ] A typed list → nothing yet (waiting for the pin); then a location pin (📎 → Location) → one quote message with options.
- [ ] Tap an option → "Order RN-…: … Payment is not live yet" with the order link; the link opens the order page.
- [ ] A voice note in English (needs `SPEECH_PROVIDER=chain` and `GROQ_API_KEY`), then one in another language → "please type your list".
- [ ] "agent" → "A person from Runns will reply here soon"; the chat shows in `GET /v1/admin/conversations?handover=open`.
- [ ] In the database: `wa_messages` rows for every message, outbound ones with `billable`, `pricing_category` and `pricing_model` filled from Meta's statuses; 3 rows with `counts_toward_budget` for the order.

## 2. Moving +2349079095259 to the Cloud API (after Meta approves the business)

The number is on the WhatsApp Business **app** today. A number can be on the app or the Cloud API, not both; moving it deletes the app account and its chat history on the phone.

1. **Business verification** approved in Business settings → Security centre, and the display name "Runns" approved.
2. **Export chats** you want to keep (in the Business app: Settings → Chats → Chat history → Export chat, per chat).
3. **Delete the WhatsApp Business app account** on the phone (Settings → Account → Delete my account). Wait a few minutes.
4. **Add the number to the WABA**: WhatsApp Manager → Phone numbers → Add phone number → +234 909 709 5259 → verify by SMS or voice call → set a **6-digit two-step PIN** and keep it in the password manager.
5. **Register it on the Cloud API** (once, with the PIN):
   ```
   curl -X POST "https://graph.facebook.com/v23.0/<NEW_PHONE_NUMBER_ID>/register" \
     -H "Authorization: Bearer $WA_ACCESS_TOKEN" -H "Content-Type: application/json" \
     -d '{"messaging_product":"whatsapp","pin":"<6-digit PIN>"}'
   ```
6. **Render:** set `WA_PHONE_NUMBER_ID` to the new number's ID and deploy. The webhook and token stay the same (same app and WABA).
7. **Smoke test** with the checklist above from a phone that isn't on the test recipient list.
8. **Web button:** in Vercel set `NEXT_PUBLIC_WHATSAPP_CHAT_URL=https://wa.me/2349079095259` and `NEXT_PUBLIC_WHATSAPP_MODE=assistant` (the ring around the logo shows the assistant is live).

## What Runns does with the channel

- **Webhook** (`/v1/webhooks/whatsapp`): checks `X-Hub-Signature-256` (HMAC-SHA256 with the app secret) before anything else; stores the raw body and defers a job in one transaction; answers in well under 200 ms. Raw bodies are deleted after 30 days.
- **Messages per order:** 2 to the quote and 3 to the payment step on the happy path, never more than 6; replies to "help" and "agent" are on Runns.
- **24-hour window:** Runns only replies inside it (no templates yet); anything outside is logged as `skipped`.
- **Cost is measured, not guessed:** every outbound row gets Meta's `billable`, `pricing_category` and `pricing_model` from the status callbacks.
- **Rate limit:** above `wa.inbound_per_minute` (20) messages from one phone, messages are stored but not answered.
