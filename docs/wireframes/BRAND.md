# Runns brand: wordmark, logo, icons and loader

The product is **Runns**. In running text the name is written "Runns"; only the wordmark is lowercase.
The wordmark is used for the brand name only, nowhere else. See `png/brand.png` and `html/brand.html`.

## Wordmark (this is the logo)

- The lowercase word **runns** set in **Gluten** (Google Fonts, weight 700).
- Each letter is tilted and nudged off the baseline so the word never sits straight:

  | Letter | Transform | Colour |
  | --- | --- | --- |
  | r | `rotate(-8deg) translateY(1px)` | base |
  | u | `rotate(6deg) translateY(-2px)` | base |
  | n | `rotate(-4deg) translateY(2px)` | base |
  | n (second) | `rotate(7deg) translateY(-1px)` | **accent** |
  | s | `rotate(-6deg) translateY(1px)` | base |

- Two tones:

  | Tone | Background | Base letters | Accent n |
  | --- | --- | --- | --- |
  | light | white or `#F7F6F1` | ink `#17201B` | `#1DA851` (3:1 on white) |
  | dark | `#075E54` | cream `#FBF8F0` (or white) | `#25D366` (3.9:1 on `#075E54`) |

  `#25D366` is never used for the accent n on light backgrounds: it measures only 2:1 there.
- In the web app the accent colours are the CSS tokens `--accent-on-light` (`#1DA851`) and `--accent-on-dark` (`#25D366`), and `<Wordmark tone="light" | "dark">` picks them.
- Letter-spacing `0.03em`, line-height `1`. Fallback fonts: `'Comic Sans MS', cursive`.
- Accessibility: one element with `role="img"` and `aria-label="Runns"`; the letters are `aria-hidden`.
- There is no separate logo tile any more. The old "r" tile is retired.

## Icons

Icons must use the glyphs converted to vector paths, never `<text>`: icons and favicons cannot load web fonts.

| Icon | Design |
| --- | --- |
| App / PWA icon (192, 512, maskable 512, apple-touch 180) | Dark-tone wordmark centred on `#075E54`, rounded square; maskable keeps it inside the 80% safe zone |
| WhatsApp Business profile photo (640 × 640) | Dark-tone wordmark centred on `#075E54`, sized to survive the circle crop |
| Favicon (SVG, 32, 16) | The accent n alone, `#25D366` on a `#075E54` rounded tile, rotated 7deg |

## Loader

- The wordmark animates: letters drop in one by one (0.1 s stagger) and settle into their tilts with a slight overshoot. Then the accent n hops and wiggles, and the word sinks and fades. It loops every 2.4 s.
- CSS keyframes only, with per-letter variables `--r` (rotation) and `--y` (offset). The keyframes are in `html/brand.html`.
- `role="status"`, `aria-label="Loading"`. Under `prefers-reduced-motion` it only fades opacity.
- Shown only after 300 ms, so fast loads don't flash it. Sizes: full page and splash about 72px; inline about 28px.
- The agent PWA splash is the dark tone on `#075E54`, and the manifest `background_color` is `#075E54` too, so a launch reads green → green → the light app.

## Sizes

| Where | Size | Tone |
| --- | --- | --- |
| Admin sidebar | 24px | light |
| Admin sign-in | 30px | light |
| Agent PWA header | 24px | light |
| Landing header | 30px | dark |
| Tracking page header | 22px | dark |

## Wording: runs

"Runs" is Nigerian slang for errands and getting things done. It appears **only in headlines and captions**, and on screen it is set as slang: italic, about 10% larger, in a shade of the brand colours (`<Slang>`), never in quotation marks.

- Allowed (the list lives in `web/copy-allowlist.json`): "Your market runs, done for you", "Send market runs to family in Uyo".
- Everywhere else, use plain words, never "run" or "runs": labels, buttons, counts and explanations say **order, shopping, delivery or trip**.
  - "Market shopping", "Who should shop for you?", "Current order", "My orders", bottom tab "Orders", "212 orders", "Money for goods", "Same-day delivery is coming soon".
- One order is "an order" (RN-2046). The brand name Runns is unaffected.
- Enforced: the web `check:copy` and the backend copy test flag "run"/"runs" in user-facing strings outside the allow-list (website, customer app, agent PWA, admin, WhatsApp templates, API messages). Code names such as `run_type` are not copy and are left alone.

## Other type

All other text keeps **Inter** (body) and **Space Grotesk** (headings and numbers).

## WhatsApp button

- Use Meta's **official WhatsApp logo** file, unmodified: no recolouring, effects or added elements, with Meta's clear space around it. The icon drawn in the wireframes is a stand-in and must not ship.
- No text label. The accessible name is `aria-label="WhatsApp"` only, so nothing changes when the human line becomes the bot.
- Customer web: one icon button, top right on every screen. Link from `NEXT_PUBLIC_WHATSAPP_CHAT_URL` (a one-to-one `wa.me` link, never a group).
- Modes, from `NEXT_PUBLIC_WHATSAPP_MODE`:

  | Mode | Look |
  | --- | --- |
  | `human` (now) | The official logo only |
  | `assistant` (after the bot goes live) | A glowing ring **around** the button, outside the logo's clear space and never touching it: Runns colours `#075E54` to `#25D366`, soft outer glow, slow pulse about 2 s; under reduced motion a still ring |

- The logo is identical in both modes. Only the ring outside it changes.
