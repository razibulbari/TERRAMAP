# Quality evidence

## Mission 007 — map workspace

| File | What it records |
|---|---|
| `mission-007-map-browsers.json` | One run of `frontend/scripts/check-map.mjs` in Chromium, Firefox and WebKit |

The map script signs in, opens Map Explorer, waits for the engine, zooms, reads
the cursor and zoom readouts, toggles the fixture layer, sets opacity to 40%,
scans both themes with axe, checks two smaller viewports, and records every
request: any host other than `127.0.0.1` is a failure, which proves that no
basemap provider is contacted.

## Mission 006 — interface and sessions

| File | What it records |
|---|---|
| `mission-006-browsers.json` | One run of `frontend/scripts/check-browsers.mjs` in Chromium 160, Firefox 162 and WebKit 27.2 |

## What the script does

For each engine it signs in through the form, visits all seven sections, and
records:

- the `h1` of each section,
- axe violations (axe-core, injected into the page),
- horizontal overflow at 1440 × 900 and 820 × 1000,
- the keyboard focus order for eight Tab presses on the catalogue,
- console errors that are not the expected `401` from the session probe,
- whether sign-out returned to the sign-in page, which also proves that the
  CSRF header is sent in that engine.

## Known WebKit difference

In WebKit the first Tab lands on the header buttons instead of the skip link,
because WebKit skips links in the tab order unless full keyboard access is on.
This is engine behaviour, not an application defect; the skip link is the first
focusable element in Chromium and Firefox.

## Limits

- axe-core checks structural rules, not meaning. A human screen-reader session
  has not been run.
- No Safari on macOS, no mobile browsers, no zoom or text-resize pass.
- Playwright headless uses a software WebGL renderer. A hardware GPU may behave
  differently, and the map check does not compare rendered pixels.
