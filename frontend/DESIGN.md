# TradeGuard — design brief (read before writing any UI)

**Product:** an assistant for compliance officers who check suppliers before a payment. It answers questions about
companies, who owns them, and sanction lists, and on request produces a PDF report. A second screen is a
full-screen, living 3D map of the ownership network. Users are bankers, not engineers.

## Voice and copy
- Calm, precise, confident. Short sentences. Sentence case for everything except the wordmark.
- Nouns users know: *assistant, records, owner, ownership, sanction lists, report, supplier*.
- **Never write** model or vendor names, "AI-powered", "LLM", "agent", "graph database", "Neo4j", "Cypher",
  "LangGraph", "demo", "synthetic", "beta", or any internal tool names. No marketing hype or emoji.
- Verdict words are exactly **Blocked**, **Review**, **Clear**.

## Visual system — "Ink & Signal"
- Colours come ONLY from `src/styles/tokens.css` (Tailwind names in `src/index.css`: `bg-bg`, `bg-sunken`,
  `bg-surface`, `bg-surface-2`, `border-line`, `border-line-strong`, `text-text`, `text-muted`, `text-faint`,
  `text-accent`, `bg-accent`, `bg-accent-soft`, `text-accent-ink`, `text-blocked`/`bg-blocked-soft`,
  `text-review`/`bg-review-soft`, `text-clear`/`bg-clear-soft`). No other hex values in components.
- One accent (signal teal). Status colours only for verdicts and graph status. No gradients, no rainbow,
  no purple, no glassmorphism, no neon glows on UI chrome, no drop-shadow stacks.
- Typography:
  - `font-display` (Bricolage Grotesque Variable) for expressive headlines and the wordmark. Headlines use optical size 96, weights 600–700, tight tracking and leading; use lighter accent-coloured type for emphasis.
  - `font-sans` (Geist Variable) for UI and body text (14.5–15px).
  - `font-mono` / `.num` (Geist Mono Variable) for numeric data and small uppercase labels (10.5–11px, letter-spacing 0.12em).
- Structure over decoration: hairline borders (`border-line`), generous whitespace, a tight 4px grid,
  radius 10px for cards, 6px for small controls, pill only for status badges.
- Motion (`motion` library): quiet and fast — 140–220ms, ease `[0.22, 1, 0.36, 1]`; fade + 4–8px rise for
  new messages; no bouncing; respect `prefers-reduced-motion`.
- Icons: `lucide-react`, 16–18px, stroke 1.5.
- Both themes must look intentional (dark = ink, light = warm paper). Theme is `data-theme` on `<html>`,
  stored in localStorage key `tg-theme`.

## Signature details (what makes it not look generic)
- Wordmark: "TradeGuard" in Bricolage Grotesque with a small teal node-and-link mark (3 dots, 2 lines) before it.
- Empty chat: a large display headline, an ambient ownership network, and 4 indexed prompt
  cards in a responsive grid, each with a tiny mono label (OWNERSHIP, SANCTIONS, REPORT, NETWORK).
- Assistant messages are not bubbles: full-width text column (max ~720px) with a small teal mark in the gutter;
  user messages are compact right-aligned blocks on `bg-surface`.
- Streaming status shows as a mono line with a shimmering label and the current step
  ("Tracing ownership…").
- Report card: hairline card, verdict pill, a circular risk-score ring (SVG, stroke in the verdict colour),
  supplier name in display font, 2–3 reasons, then actions.
- Numbers (percentages, scores) always in mono.

## Accessibility
- Every interactive element reachable by keyboard with visible focus (`:focus-visible` already styled).
- Buttons have `aria-label` when icon-only. Colour is never the only signal (pill text + colour).
- Contrast AA in both themes.
