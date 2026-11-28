# Runns brand: wordmark and logo tile

The product is **Runns**. In running text the name is written "Runns"; only the wordmark is lowercase.
The wordmark is used for the brand name only, nowhere else.

## Wordmark

- The lowercase word **runns** set in **Gluten** (Google Fonts, weight 700): soft and wobbly like play-dough letters.
- Each letter is tilted and nudged off the baseline so the word never sits straight:

  | Letter | Transform |
  | --- | --- |
  | r | `rotate(-8deg) translateY(1px)` |
  | u | `rotate(6deg) translateY(-2px)` |
  | n | `rotate(-4deg) translateY(2px)` |
  | n | `rotate(7deg) translateY(-1px)` |
  | s | `rotate(-6deg) translateY(1px)` |

- Letter-spacing `0.03em`, line-height `1`.
- Fallback fonts: `'Comic Sans MS', cursive`.
- Accessibility: render it as one element with `role="img"` and `aria-label="Runns"`; the individual letters are `aria-hidden`.

## Logo tile

A rounded square holding a single lowercase **r** in Gluten 700, rotated `-8deg`.

## Sizes and colours

| Where | Size | Colour |
| --- | --- | --- |
| Admin sidebar | 24px | ink `#17201B` |
| Landing header | 30px | cream `#FBF8F0` on `#075E54` |
| Tracking page header | 22px | white on `#075E54` |

## Other type

All other text keeps **Inter** (body) and **Space Grotesk** (headings and numbers).

## Older wireframes

The PNG and HTML wireframes in `docs/wireframes/` predate the rename. Wherever they show "Runs" as the brand, read the lowercase "runns" wordmark described here.
