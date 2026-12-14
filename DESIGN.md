# DESIGN.md - Frappe Multibench

## Context (from discovery)

- Artifact type: dashboard / settings-admin hybrid. An operational control surface for a single technical operator.
- Positioning: technical, utilitarian. Infrastructure tooling, not a product marketing surface.
- Audience: one expert operator on a desktop, working through benches, services, ports and job logs. Primary action: get a bench from "installed" to "serving" and prove what happened.
- Adjectives: documentary, precise, mechanical, unsentimental.
- Visual word translations:
  - documentary -> the UI behaves like a service record: stencilled caps labels, hairline rules, values printed in mono, no decoration.
  - precise -> tabular numerals, one radius, one accent, aligned columns, 1px rules instead of soft shadows.
  - mechanical -> services and ports drawn as a faceplate of labeled sockets, not as generic pill chips.
  - unsentimental -> flat paper, no glows, no gradients, no hover lift. State is stated, not dramatised.
- Aesthetic essence (3 words): annotated service record.
- Single-minded proposition: this app knows exactly what is running, where, and on which port.
- Archetype: Sage / ruler (record keeper).
- References: admire the printed faceplate of rack hardware (label above, value below, lamp beside) and the field layout of a paper service dossier (rule, caps label, mono value). Avoid SaaS admin templates with tinted stat cards and gradient buttons.
- Mode: light and dark. Light is the paper dossier; dark is the same record printed at night on warm charcoal. Auto follows the OS, with a three-position switch (Auto / Light / Dark) in the Appearance panel on the Settings page.
- Constraints: Flask + Jinja + hand-written CSS. No build step, no framework, no Tailwind. Mobile edit surface is out of scope but the layout must not break below 900px. Self-hosted fonts only, no CDN calls at runtime.

## Aesthetic

- Direction: Service dossier, light. Paper stock, printer's ink, safety orange as the only chromatic signal.
- Defining trait: every grouped region is separated by a 1px rule, and every label is a stencilled mono caps label. Colour is reserved for state, never for decoration.
- Signature move: the port faceplate. Services render as hairline-divided plate cells with a caps label, a mono port number and a solid lamp. It appears at four scales: the bench health strip, the dashboard service row, the new-bench port preview, and the runtime pins on the presets register. On the presets page each preset is a ruled band with a condensed series stamp, a three-socket runtime faceplate and its default apps.

## Typography

- Display: Archivo (variable, wght 400 to 800, wdth 75 to 125) | source: Google Fonts | license: OFL
- Body: Archivo, same file | source: Google Fonts | license: OFL
- Mono: IBM Plex Mono, 400 and 500 | source: Google Fonts | license: OFL
- Files: `manager/static/fonts/archivo-400800-latin.woff2` (90 KB), `ibm-plex-mono-400-latin.woff2` (15 KB), `ibm-plex-mono-500-latin.woff2` (15 KB). Latin subset only, preloaded in `base.html`, served immutable. `font-display: optional` so a slow face never swaps in after first paint; metric-matched local fallbacks (`size-adjust`, ascent/descent overrides) keep the first paint the same size as the webfont.
- Scale: 1.2 minor third variant, base 13px (operational density, not reading density)

  | step | size | line-height | use |
  |------|------|-------------|-----|
  | metric | 30px | 1.0 | summary numbers, condensed to 82% width |
  | h1 | 22px | 1.15 | page title, condensed to 88% |
  | h2 | 15px | 1.3 | panel and section titles, condensed to 92% |
  | h3 | 13.5px | 1.35 | card and item titles |
  | body | 13px | 1.5 | default text |
  | table | 11.5px | 1.45 | dense rows |
  | small | 10.5px | 1.45 | helper and meta text |
  | label | 9px | 1.4 | stencilled caps label, mono 500, tracking .07em |
  | micro | 9px | 1.4 | faceplate, chip and badge detail, mono 500 |

- Weights: 400 body, 500 labels and mono values, 600 to 700 titles. No 800.
- Width axis is part of the voice: display type at 82 to 92%, body at 100%. Kickers use the mono at 500.
- Measure: 76ch maximum on prose, unrestricted on tables and logs.
- Tracking: display -0.01em, caps labels +0.07em, kickers +0.16em. Never letter-space lowercase body text.

## Color

- Strategy: appropriateness over novelty. A record-keeping tool should look like paper and ink, which also removes the app from the dark teal and violet AI-dashboard default it previously occupied. One warm accent (safety orange) carries interaction and live state. Status colours are semantic only and never used for decoration.
- Distribution: 85 neutral paper and ink / 10 hairline and sunken surfaces / 5 accent and status.
- Palette (role -> OKLCH | hex), all values verified against `--paper`:
  - paper (app bg): `oklch(0.974 0.004 85)` | `#f8f6f3`
  - surface (panels, cards, inputs): `oklch(0.994 0.002 85)` | `#fefdfc`
  - sunken (sidebar, table head, wells): `oklch(0.955 0.005 85)` | `#f2f0ec`
  - ink (fg): `oklch(0.235 0.008 70)` | `#211d1a`, 15.48:1
  - ink-2 (secondary fg): `oklch(0.405 0.008 70)` | `#4c4844`, 8.38:1
  - muted: `oklch(0.470 0.008 70)` | `#5e5a56`, 6.34:1
  - faint (meta, placeholders): `oklch(0.520 0.008 70)` | `#6c6864`, 5.12:1
  - border: `oklch(0.885 0.006 80)` | `#dbd9d5`
  - border-strong: `oklch(0.800 0.008 80)` | `#c0bdb8`
  - accent (safety orange, graphics and lamps): `oklch(0.665 0.190 48)` | `#ec6500`, 3.03:1 (graphics only)
  - accent-ink (links, accent text): `oklch(0.520 0.160 42)` | `#b03f00`, 5.48:1
  - accent-tint: `oklch(0.960 0.030 55)` | `#ffeddf`
  - ok: `oklch(0.500 0.120 150)` | `#21763c`, 5.26:1
  - ok-tint: `oklch(0.960 0.030 150)` | `#e4f8e7`
  - warn (olive, deliberately not orange): `oklch(0.470 0.105 80)` | `#795300`, 6.41:1
  - warn-tint: `oklch(0.965 0.045 88)` | `#fff2d2`
  - bad: `oklch(0.500 0.170 25)` | `#b02a2d`, 6.08:1
  - bad-tint: `oklch(0.960 0.030 25)` | `#ffebe8`
  - terminal bg: `oklch(0.200 0.008 70)` | `#181512`
  - terminal fg: `oklch(0.860 0.010 80)` | `#d4d0ca`, 11.83:1 on terminal bg
  - terminal muted: `oklch(0.600 0.010 80)` | `#83807a`, 4.59:1 on terminal bg
  - terminal accent: `oklch(0.780 0.150 55)` | `#ff9b50`, 8.67:1 on terminal bg
- Two variants, one system. Light prints on paper; dark prints the same record on warm charcoal. The mapping is a straight lightness inversion of the neutral ramp, not a separate theme: `paper` 0.974 to 0.185, `surface` 0.994 to 0.228, `sunken` 0.955 to 0.158, `ink` 0.235 to 0.935. The terminal panes remain dark in both, and in dark mode gain a visible `--term-border` so they still read as a separate material rather than a hole.
- One deliberate dark surface exists in light mode: log, job and command panes, so machine output reads as a separate material from the paper UI.
- Semantic rule: orange means "interactive" or "live now". Green means healthy. Olive means degraded. Crimson means failed or destructive. Never swap these.

## Spacing, radius, shadow

- Spacing base: 4px. Scale: 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 32, 48.
- Radius: 4px for panels, cards, modals. 2px for controls, chips, badges, inputs, cells. Nothing is a pill, nothing exceeds 4px.
- Shadow approach: defined edge, not elevation. Panels, cards, tables and inputs use 1px borders and no shadow. A single soft shadow is allowed only for floating layers (modal card, job drawer, toast) so they detach from the page.
- Background: flat. No radial glows, no grid overlay, no noise texture.

## Layout and composition

- Grid: dynamic bench grid (`auto-fill`, 360px minimum), 4-up summary strip, 2-up panel splits, 300px log list beside a flexible log pane. The sidebar is a fixed 232px rail.
- Spacing rhythm: tight within a group (4 to 8px), one rule or 14 to 16px between groups, 24 to 32px between page sections.
- Signature layout move: the summary row is one ruled strip divided by 1px gutters rather than four detached cards. The same gutter technique builds the health faceplate and the service row, so the page reads as one continuous record.
- Density: dense. Desktop-first. Scanning pattern: F, left label column then values.
- Header contract: one top bar on every page, identical on every page. Left: the section kicker above the page title. Right: the refresh utility, nothing else. Page actions live once, in the content where the task happens (a sticky create bar on New bench, the add-preset control on Presets, hero controls on a bench), so no page repeats a control that already exists in the sidebar, the content or the job drawer. The inner column reuses the 1560px content measure, so the title aligns with the first panel at every width. Kickers stay stable section names (Control room, Provision, Audit trail, System); live state lives in the page body, never in the kicker.
- Responsive: desktop-first. Breakpoints at 1280 (summary 2-up, health 3-up), 1080 (splits stack), 900 (sidebar becomes an overlay), 720 (single column grid, 2-up summary), 460 (single column summary). Page-specific: 1440 is the minimum for the presets register beside its entry form, so the four-column band and the runtime plate never squeeze on laptop widths; 820 and 560 restack a preset row (series and Frappe version, then runtime plate, apps). Custom rows keep their delete control beside the name.

## Wayfinding and guidance

- Vocabulary: the interface says "bench", "site", "preset", "service" and "job". Internal words such as matrix and pin are kept out of primary labels; bench, preset and site are defined the first time each appears. A preset is a tested combination of Frappe and its toolchains; a bench is one isolated install; a site is the address opened in a browser.
- Page intro: task pages open with one plain sentence on a 2px rule, stating what the screen is for and what it cannot do. It is a caption, not another panel.
- First run: a dashboard with no benches replaces the empty state with a three-step checklist (authorize the helper, create a bench, open the site). The first incomplete step carries the accent edge; completed steps carry the ok colour. New bench repeats the provisioning outcome in its preview panel.
- Next move: a bench card that is stopped, unhealthy or unreachable prints one sentence under its chips saying what to do next. Bench tabs open with a short note connecting the tab to its real-world object (a site has its own database and files; apps are installed once and attached to sites; a backup captures one site).
- Empty states: every empty state names the object that will appear and offers the one action that creates it. "No jobs yet" links to New bench; "No custom presets" links to the seed chips; "No benches to probe" links to New bench.
- Navigation: a bench detail page keeps Dashboard active, because the bench is a child of the control room. Every nav link carries `aria-current="page"` when active. A skip link jumps to `#main-content`, and bench tabs expose `role="tab"`, `aria-selected` and arrow / Home / End keys.
- Errors: a broken field rule is reported as a toast in the same voice as API errors, and focus returns to that field. There are no inline red labels, matching the rest of the app.

## Components and states

- Button hierarchy: primary = solid ink on paper (the stamp), secondary = hairline outline on surface, tertiary = ghost text with icon, danger = solid crimson, danger-ghost = pale crimson fill with crimson text. Heights 32 / 28 / 24 / 40 for lg. States: hover shifts background one surface step and border one step, active translates 1px, focus shows a 2px accent ring with 2px offset, disabled drops to 45% opacity, loading uses the job drawer and toast rather than a spinner button.
- Inputs: caps mono label above, 32px control, 2px radius, white surface with a strong hairline. Focus = ink border plus a 3px accent-tint ring. Errors surface through toast and banner, not inline red labels, matching the existing app behaviour.
- Tables: left aligned text, right aligned numerics, tabular numerals, 1px row rules, no zebra striping. Header is a caps mono label with a stronger rule underneath. Row hover uses the sunken surface only.
- Register rows: the presets page sets one preset per ruled band. A fixed series cell stamps the key in condensed Archivo, the Frappe version and its note take the flexible cell, the toolchain versions render as a three-socket faceplate, and default apps sit as mono chips. The band has no trailing action column; choosing a preset happens on New bench. Custom rows reuse the band with the preset name in the stamp cell and a single delete icon at the end. Seed chips above the form copy a verified preset's versions without its name.
- Overlays: modal for destructive confirmation (paper card, crimson confirm revealed by `can-confirm`), right drawer for live job logs, toast stack bottom right with a 3px status edge. No backdrop blur.
- Empty, loading, error: empty states use a dashed rule on a surface fill with one action; loading is the job drawer with streaming log; errors are a crimson-edged callout plus a toast.
- Focus ring: `outline: 2px solid var(--accent); outline-offset: 2px` on all interactive elements. Inputs use the ring described above instead.
- Theme switch: a three-position segmented control in the Appearance panel on the Settings page (Auto / Light / Dark). Segments sit in a 1px-gutter strip like the faceplate, the active position is a solid ink stamp, and `aria-pressed` marks it. Auto is the default and follows the OS live.
- Live state: only a running job's dot pulses (2s ring fade). Static state is never animated.

## Motion

- Duration scale: 90ms press, 140ms hover and colour, 200ms drawer and modal, 220ms toast.
- Easing: `--ease: cubic-bezier(.2, .6, .2, 1)` for entering layers, `--ease-out: cubic-bezier(.16, 1, .3, 1)` for sheets.
- What animates: opacity, transform, background and border colour. No layout properties. No bounce, no scale-on-hover on cards, no fade-up on sections.
- Reduced motion: `prefers-reduced-motion: reduce` removes all animation and transition durations.

## Iconography

- Set: custom 24px outline set (already in `_icons.html` and `fm.js`), 1.8px stroke, round caps and joins, drawn on the same grid. No mixed sets.
- Sizing: 14px inline in buttons and rows, 16 to 18px in headers and cells, 20 to 30px only in empty states.
- Colour: icons inherit `currentColor` and stay neutral (muted) unless the row itself carries a state colour.
- Radius match: icon containers use the 2px control radius, never a circle.

## Imagery and illustration

- Mode: none. This is a data tool; the only imagery is the icon set and the type.
- Rules: no decorative SVG, no abstract blobs, no screenshots of Grafana-style charts.
- Avoid: gradient orbs, grid-line hero backgrounds, neon-on-black.

## Dark mode

- Direction: the same service dossier printed at night. Warm charcoal stock, chalk ink, the orange signal lifted to amber so it still reads as a signal rather than a glow. Not a neon-on-black console, and not `#000`.
- Activation: `Auto` / `Light` / `Dark` segmented switch in the Appearance panel on the Settings page. `Auto` is the default and follows `prefers-color-scheme` live; a manual choice is stored in `localStorage` (`fm-theme`). `Auto` removes the key. The choice resolves in an inline head script before the stylesheet loads, so a dark session never flashes paper.
- Implementation: `[data-theme="dark"]` re-declares the same tokens. No component rules change except two deliberate overrides: the brand stamp stays a dark tile, and terminal panes take `--term-border`. `color-scheme: dark` is declared so native controls, scrollbars and file pickers follow.
- Dark values (role -> OKLCH), all verified against dark `--paper` `#141210`:
  - paper `oklch(0.185 0.006 70)`, surface `oklch(0.228 0.006 70)`, sunken `oklch(0.158 0.006 70)`
  - ink `oklch(0.935 0.006 85)` 15.41:1, ink-2 `0.800`, muted `0.728` 8.6:1, faint `0.662` 6.03:1
  - border `oklch(0.322 0.006 80)`, border-strong `oklch(0.432 0.008 80)`
  - accent `oklch(0.745 0.165 55)` `#fa8c31`, accent-ink `oklch(0.800 0.145 55)` 9.47:1, accent-tint `oklch(0.278 0.046 55)`
  - ok `0.782`, warn `0.822`, bad `0.705`, each on its own tint at 0.282 / 0.298 / 0.286
  - terminal bg `oklch(0.132 0.006 70)`, fg `0.880`, muted `0.640`, accent `0.820`, border `0.318`
- Scrims, rail shadow, pulse ring, focus ring and the on-terminal hover are tokens, so they invert with the rest. No literal colours remain outside the token blocks.
- The one place dark mode is deliberately not a pure inversion: primary buttons are still ink stamps, which become near-white on dark, and status tints stay low-chroma washes rather than glowing fills.

## Accessibility

- Contrast: every text pair verified at AA or better on paper, surface, sunken and the terminal background, in both themes. The accent is only used at 3:1 for graphics, lamps, spines and focus; accent text uses `--accent-ink` (5.48:1 light, 9.47:1 dark).
- Theme: both palettes are audited for contrast; the switch is a real `role="group"` of three buttons with `aria-pressed`, and the resolved theme is set on `<html data-theme>` for assistive tech and future selectors.
- Focus: visible 2px accent ring with offset on every interactive element, including icon buttons and table links.
- Keyboard: native controls throughout; the sidebar toggle, tabs, modal and drawer keep their existing handlers.
- Targets: controls are at least 24px; primary actions are 32 to 40px. Table row actions are 24px by design.
- Color independence: every state also carries a text label (`stack running`, `healthy`, `open`, status words in jobs), so colour is never the only channel.
- Reduced motion: honoured globally.

## Tokens (source of truth)

```css
:root {
  --font-display: "Archivo", "Archivo Fallback", "Helvetica Neue", Arial, sans-serif;
  --font-body: "Archivo", "Archivo Fallback", "Helvetica Neue", Arial, sans-serif;
  --font-mono: "IBM Plex Mono", "IBM Plex Mono Fallback", ui-monospace, "Cascadia Code", Menlo, Consolas, monospace;

  --paper: oklch(0.974 0.004 85);
  --surface: oklch(0.994 0.002 85);
  --sunken: oklch(0.955 0.005 85);

  --ink: oklch(0.235 0.008 70);
  --ink-2: oklch(0.405 0.008 70);
  --muted: oklch(0.470 0.008 70);
  --faint: oklch(0.520 0.008 70);

  --border: oklch(0.885 0.006 80);
  --border-strong: oklch(0.800 0.008 80);

  --accent: oklch(0.665 0.190 48);
  --accent-ink: oklch(0.520 0.160 42);
  --accent-tint: oklch(0.960 0.030 55);

  --ok: oklch(0.500 0.120 150);
  --ok-tint: oklch(0.960 0.030 150);
  --warn: oklch(0.470 0.105 80);
  --warn-tint: oklch(0.965 0.045 88);
  --bad: oklch(0.500 0.170 25);
  --bad-tint: oklch(0.960 0.030 25);
  --bad-deep: oklch(0.440 0.160 25);

  --term-bg: oklch(0.200 0.008 70);
  --term-fg: oklch(0.860 0.010 80);
  --term-muted: oklch(0.600 0.010 80);
  --term-accent: oklch(0.780 0.150 55);

  --radius: 4px;
  --radius-sm: 2px;
  --shadow: 0 24px 48px -32px oklch(0.235 0.008 70 / 0.55);

  --dur-fast: 90ms;
  --dur: 140ms;
  --dur-slow: 200ms;
  --ease: cubic-bezier(0.2, 0.6, 0.2, 1);
  --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
}

[data-theme="dark"] {
  color-scheme: dark;

  --paper: oklch(0.185 0.006 70);
  --surface: oklch(0.228 0.006 70);
  --sunken: oklch(0.158 0.006 70);

  --ink: oklch(0.935 0.006 85);
  --ink-hover: oklch(0.985 0.004 85);
  --ink-2: oklch(0.800 0.006 85);
  --muted: oklch(0.728 0.008 80);
  --faint: oklch(0.662 0.008 80);

  --border: oklch(0.322 0.006 80);
  --border-strong: oklch(0.432 0.008 80);

  --accent: oklch(0.745 0.165 55);
  --accent-ink: oklch(0.800 0.145 55);
  --accent-tint: oklch(0.278 0.046 55);
  --ring: 0 0 0 3px oklch(0.745 0.165 55 / 0.25);
  --pulse: oklch(0.745 0.165 55 / 0.45);

  --ok: oklch(0.782 0.128 150);
  --ok-tint: oklch(0.282 0.046 150);
  --warn: oklch(0.822 0.120 85);
  --warn-tint: oklch(0.298 0.050 85);
  --bad: oklch(0.705 0.158 25);
  --bad-tint: oklch(0.286 0.055 25);
  --bad-deep: oklch(0.632 0.150 25);

  --term-bg: oklch(0.132 0.006 70);
  --term-fg: oklch(0.880 0.008 80);
  --term-muted: oklch(0.640 0.010 80);
  --term-accent: oklch(0.820 0.140 55);
  --term-border: oklch(0.318 0.006 70);

  --shadow: 0 24px 48px -32px oklch(0 0 0 / 0.85);
  --scrim: oklch(0 0 0 / 0.62);
  --scrim-soft: oklch(0 0 0 / 0.48);
  --rail-shadow: 12px 0 40px oklch(0 0 0 / 0.55);
}
```

- Adapter: plain CSS. `manager/static/fm.css` is the only projection. Tokens are declared at the top of that file; templates and `fm.js` are unchanged in behaviour and keep every existing class name. The only new behaviour is the theme resolver, which writes `data-theme` and `data-theme-mode` on `<html>` and never touches layout.
- Delivery: `/static/fm.css` and `/static/fm.js` are linked with a fingerprint query (`?v=…`) derived from the static bundle's mtimes and sizes. A versioned URL is served `immutable`; an unversioned one is `no-cache`. A cached old script can therefore never pair with a new template, and a new deploy never needs a hard refresh.

## Cards and surfaces

- Cards and panels: 1px border on the surface fill, 4px radius, 16px padding, no shadow. Hover changes border colour only. Nesting is avoided; inner groupings use rules and sunken fills instead of nested cards.
- The one exception is the bench card, which carries a 3px left spine: border-strong when stopped, accent when running. The bench hero repeats that spine.

## Slop audit

- Date: 2026-12-13 | Result: pass. Rendered verification in Chromium against a live server, not inspection of source alone.
- Measured invariants
  - Gradients in computed styles: 0 on dashboard, bench, new-bench, settings and jobs.
  - Border radii in use: 2px and 4px only (plus 50% on 5px status lamps). No radius above 4px.
  - Fonts resolved: Archivo (variable 400-800) and IBM Plex Mono 400/500, both loading from `/static/fonts`. No element resolves to Arial or a system fallback.
  - Smallest rendered type: 9px. No 8px text.
  - Text contrast: 0 failures below 4.5:1 across every page and every bench tab, measured against the element's actual composited background.
  - Horizontal page overflow: 0 at 1440, 1280, 1080, 900, 720, 460 and 390px on dashboard, bench, new-bench and jobs.
  - Targets: every button and field is at least 24px tall; only 13px checkboxes and radios are smaller by design.
  - Focus: 2px accent ring with 2px offset resolves on tabs, buttons and inputs.
  - Console errors across all five views: 0.
  - Dark theme: 0 contrast failures on every page and every bench tab; 0 horizontal overflow at all seven widths; only intentional bright surfaces are primary buttons, the active theme segment and status lamps.
  - Theme resolution: `<html data-theme>` is already `dark` at `DOMContentLoaded` when a dark mode is stored, so there is no flash of paper on reload.
  - Theme switch: 3 buttons, one `aria-pressed` at a time, 26px tall, sitting in the Appearance panel head on Settings with room for the panel title.
- Tells caught and corrected:
  - Inter as the primary face, replaced with Archivo plus a real mono data face.
  - Three radial gradient glows and a fixed grid overlay on the body, removed. Flat paper.
  - Six accent hues (teal, sky, lime, amber, rose, violet), reduced to one accent plus four semantic colours.
  - Gradient primary and danger buttons, replaced with solid ink and solid crimson stamps.
  - 16px card radius and 20px pill radius, reduced to 4px and 2px.
  - Glowing status dots and pulsing everywhere, reduced to solid lamps with one pulse reserved for a genuinely live job.
  - Glassmorphism, backdrop blur and -2px hover lifts, removed.
  - Colored text on colored backgrounds, replaced with ink text on tint plus a coloured edge or lamp.
  - Four equal stat cards with corner orbs, replaced with one ruled summary strip.
  - Dimensionless "chart" bars in four unrelated hues, replaced with ink bars and a single accent bar for the filesystem.
- Defects caught by rendering the pages, not the source:
  - `button` and `input` did not inherit the type stack, so icon buttons and bare inputs rendered in Arial at 13.33px. Fixed with a control reset.
  - Inline `code` inside 9px labels shrank to 8.1px. Code now matches its context size.
  - `#advanced` on the new-bench form would have been permanently visible, because author `display` overrides the `[hidden]` attribute. Explicit `[hidden]` reset added.
- Date: 2026-12-14 | Scope: presets page | Result: pass. Measured in Chromium against the live server.
  - Horizontal overflow: 0 at 1440, 1366, 1321, 1320, 1280, 1080, 900, 820, 720, 560, 460, 390 and 320px. The register becomes one column under 1440px, so the side form never squeezes the runtime plate or a custom matrix note.
  - Clipped cells: 0 after app chips were allowed to wrap inside their column; the pinned ref no longer runs into the action column.
  - Radii: 2px controls and 4px panels only. Fonts: series stamps resolve to Archivo (width axis at 82%), pins and labels to IBM Plex Mono. Smallest rendered type: 9px.
  - Contrast on the register, both themes: lowest pair 5.44:1 (9px caps label on surface, light); notes at 6.73:1 light and 7.09:1 dark.
  - Row heights: verified bands 91 to 135px in the side-form tier at 1440px and above, 226 to 240px stacked at 820px, 290 to 304px on phones. A custom band carrying a 150-character note measures 135px at 1440 and 312px once stacked at 820px, so a long note lengthens its own band instead of clipping.
  - Keyboard: Tab reaches every row action and seed chip with the shared 2px accent ring; Enter on a seed chip fills the form and moves focus to the name field.
  - Flows: row action preselects the preset on `/benches/new`; seed chips copy all six technical fields; the empty-state and section-head shortcuts focus the name; removal uses the shared confirmation modal. Console errors on load: 0; an intentionally invalid submit returns a 400 that the toast reports. (The per-row action was removed later the same day; see the register simplification audit below.)

- Date: 2026-12-14 | Scope: guidance layer | Result: pass at the route level.
  - Routes: `/`, `/benches/new`, two live bench pages, `/presets`, `/jobs`, `/settings` and `/health` all return 200 with the new guidance blocks.
  - Templates compile under Jinja; `fm.js` passes `node --check`; the 30-test unit suite passes.
  - Tokens: the new page intro, first-run checklist, bench next-step note and tab panel notes use existing ink, muted, border, accent, ok, warn and bad tokens only. No new font family, radius above 4px or shadow.
  - Measure: page intros and panel notes cap at 84ch; first-run rows collapse to one column at 560px with the action under the copy.
  - Keyboard: skip link is first in the tab order; bench tabs are one tab stop with arrow / Home / End navigation; all new controls use the shared 2px accent ring.

- Date: 2026-12-14 | Scope: presets register simplification | Result: pass at the route and template level.
  - Change: verified and custom rows lost their trailing "New bench" link. Verified rows are a four-column band with no empty trailing cell; custom rows keep the delete icon as their only action. Choosing a preset now happens on New bench, which the page intro states.
  - Layout: the verified band drops from five columns to four at desktop and from three to two at 820px; at 560px it becomes a single column. No zero-width column or leftover gutter remains.
  - Copy: the "pinned" badge and "pins" prose now read "presets" and "versions"; `app:ref` help says the app is fixed to a branch or tag.

## Changelog

- 2026-12-13: Initial system. Rewrote `fm.css` from the dark teal and violet dashboard to the light service-dossier system. Self-hosted Archivo and IBM Plex Mono with preloads, light `color-scheme`, re-inked favicon, port numbers in the dashboard service row, and a running spine on the bench hero.
- 2026-12-13: Verification pass. Control font reset, code sizing, 9px minimum type, `[hidden]` reset for the advanced form section, and tokens for the crimson hover state.
- 2026-12-13: Dark mode. Added the night-ledger token block, a no-flash theme resolver and the Auto / Light / Dark switch. Tokenised every remaining literal so scrims, rail shadow, pulse and terminal edges invert with the theme.
- 2026-12-13: Asset delivery. Fingerprinted static URLs plus cache headers, after a stale `fm.js` left the theme switch visible but unwired in an existing browser session. The theme click handler is delegated on `document`, so it survives re-rendered markup as well as cache mismatches.
- 2026-12-13: Bench key suffix. `-bench` wrapped at the hyphen inside the fixed-width suffix, stacking the dash above the word. The suffix is now `flex: 0 0 auto; white-space: nowrap` and the input carries `min-width: 0`, so the affix stays on one line from 320px up.
- 2026-12-14: Presets register. Replaced the plain preset table and the full-width custom form with a register of ruled matrix bands and a compact entry form beside it. Verified rows stamp the series in condensed Archivo and draw the three runtime pins as a faceplate; notes are now visible, each row links into a bench with that preset preselected, and custom rows use the shared confirmation modal for removal. Added seed chips that copy a verified matrix's pins into the form, an empty state that focuses the name field, and a matching "Matrix saved" toast on submit.
- 2026-12-14: Brand mark. The sidebar stamp now draws the same F glyph as the page favicon, in `--accent` on the existing ink tile, instead of the generic spark icon. Geometry and proportions match the favicon exactly; dark mode keeps its documented surface tile and border, with the glyph lifting to the dark accent amber.
- 2026-12-14: Top bar. The page header is now one consistent block on every page: stable section kickers (Control room, Provision, Audit trail, System) replace state and id kickers, actions use the nav's names, a hairline separates the page actions from the refresh utility, the header column reuses the content measure so it stays aligned on wide screens, and every page takes the same two-row shape below 500px. The refresh control gained a real accessible label.
- 2026-12-14: Usability pass (Krug / Nielsen). The header is now the same on every page: title plus one global refresh, with per-page actions removed where they duplicated the sidebar or the content. "Dashboard" header links, the third "New bench" entry point, the duplicate job-row View button and the duplicate Credentials / clear-cache / migrate / build controls on a bench are gone; migrate, cache and build now exist only in Maintenance. "Open site" and site links are only active when the web port is open, otherwise they read as offline. "Restart services" is named "Restart DB + Redis". New bench sections lost their misleading Step 1-4 labels (it is one form, not a wizard) and the create bar is sticky. The stored-backup form is gone: the side panel now only uploads a file, and stored backups restore from their archive row, which preselects the site the backup came from. Overview dropped the site-ping panel that repeated the Sites tab, and Checks now shows only the probes the health strip does not.
- 2026-12-14: New bench apps. Preset apps and verified custom apps now share one picker: every app is the same card, with the same checkbox, accent tint and ref line, plus a compact remove control. Custom apps can be unchecked to leave them out without deleting them; preset apps can be unchecked or removed, and a removed preset app stays gone until the preset is switched. The three add fields and the button share one row, so the action sits with its inputs and stacks below 720px. Unchecked preset apps survive adding or removing a custom app, and the empty state appears only when both lists are empty.
- 2026-12-14: New bench helper callout. The side-panel "root helper required" callout now renders only when the helper is locked, so it no longer contradicts the sidebar's "Root helper ready" state.
- 2026-12-14: Theme placement. The Auto / Light / Dark switch moved out of the sidebar footer into an Appearance panel on the Settings page, leaving the sidebar footer for helper status and version meta. The delegated handler and pre-paint theme resolver are unchanged, so the chosen theme still applies on every page without a flash.
- 2026-12-14: Health page. The sidebar Health entry opened the raw `/healthz` JSON response in a new tab. It now opens `/health`, a proper System page: a four-cell summary strip, a host dependency checklist with pass/warn/fail verdicts, install-root and disk facts, and one live probe band per bench (three systemd units, database, web and Socket.IO ports, app stack) with a serving / web down / stack stopped / services down state. `/healthz` is unchanged for scripts and is linked from the page as the machine-readable endpoint.
- 2026-12-14: Guidance layer. Task pages now open with one plain sentence, and panel heads carry a short note before their controls. The dashboard's empty state became a three-step first-run checklist (authorize the helper, create a bench, open the site), and the sidebar footer explains what the helper unlocks instead of saying "locked". Bench cards print a next step when stopped, unhealthy or unreachable. Bench tabs gained plain-language intros plus `role="tab"`, `aria-selected` and arrow / Home / End navigation. The presets page says "preset" everywhere a person reads it rather than alternating matrix; labels now read "Frappe version" and "Toolchain versions". Service copy says "database + cache" rather than "DB + Redis". A skip link is first in the tab order, and a broken bench-name or site rule raises a toast and returns focus to the field instead of waiting for the API.
- 2026-12-14: Bench card footer. The next-step note only renders when a bench needs attention, so cards in one grid row had different content heights. Grid stretch then pushed the Manage / Start / Open row upward and left dead space below it on running cards. The footer now takes the free space with `margin-top: auto`, so every card's actions sit on its bottom edge whether or not the note is present.
- 2026-12-14: Section rule weight. The section separator above "Your benches", "Host checks" and "Bench health" was a 2px ink bar that read heavier than the rest of the record. It is now a 1px `border-strong` hairline, matching the panel and table rules while still marking a new section.
- 2026-12-14: Preset register simplification. Removed the per-row "New bench" button and the trailing action column it left on verified presets. The band now ends at default apps; custom rows keep only their delete icon. Preset choice is made on New bench, as the page intro already said. User-facing "pin" language became "preset" and "version".
- 2026-12-14: Live stack state. Start, stop and restart now repaint the affected card or bench hero immediately from the API response, then a 2.5-second status poll keeps the pill, service lamps, Open / Site down control, next-step note, summary counts and bench-page probes in sync as ports open and close. Previously only the dashboard pill polled (every 8s), so a running stack could keep showing "Site down" until a manual reload. The stack process probe now also reaps exited children and treats zombies as dead; `killpg(pid, 0)` succeeds for a zombie, which made every stop wait the full 12-second timeout and report the stack as running in the meantime.
- 2026-12-14: Type stability on reload. Fonts were the only static assets without a versioned URL, so each navigation revalidated them while the CSS and JS came straight from cache. With `font-display: swap` a late font painted Arial / Consolas first and then grew into Archivo / IBM Plex Mono. All three faces are now preloaded (including the 500 mono weight), served immutable, and use `font-display: optional` so a face can never swap in after first paint. Metric-matched local fallback faces (size-adjust, ascent / descent / line-gap overrides) keep the fallback and webfont the same size, so neither first load nor reload changes type size.
