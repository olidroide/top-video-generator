---
name: jinja2-atomic-design
description: "Jinja2 atomic SSR patterns for PicoCSS and HTMX 4.0.2. Triggers on: jinja, html, template, macro, atom, molecule, htmx, partial, ssr, pico, caller."
---

# Jinja2 Atomic Design (SSR + PicoCSS + HTMX 4)

## Project Structure

Templates live under `src/web/templates/**/*.html`; never invent a different
template-root or extension convention.

```text
src/web/templates/
  base.html
  index.html
  setup.html
  macros.html
  common/partials/async_content.html
  admin/base.html
  admin/*.html
  admin/tasks/_*.html
```

- Treat full pages as page/layout files and reusable fragments as underscore-prefixed
  partials when practical.
- Keep shared atoms/molecules in `common/partials/`. Keep admin/task components
  beside their domain templates under `admin/` or `admin/tasks/`.
- Extract a component only when it has a clear responsibility and real reuse.
  Do not create deep component taxonomies for one-off markup.
- Keep route handlers thin; templates receive canonical view data and render it.

## HTML and PicoCSS

- Use semantic HTML first: native forms, buttons, labels, headings, lists, tables,
  `<dialog>`, and valid link targets.
- Build on PicoCSS; prefer Pico classes/variables and small project-specific CSS
  over a utility-class design system.
- A macro exposes semantic variants and state, not arbitrary presentation markup.
- Do not pass trusted HTML strings; compose flexible content with `caller()`.
- Give every HTMX fragment root one stable, unique `id`.

Keep Jinja examples in [QUICK_REFERENCE.md](./QUICK_REFERENCE.md) and
multi-target/advanced flows in [ADVANCED_PATTERNS.md](./ADVANCED_PATTERNS.md).

## HTMX 4.0.2

Include HTMX once in the HTML layout:

```html
<script src="https://cdn.jsdelivr.net/npm/htmx.org@4.0.2" integrity="sha384-6NzMyCdh08UZ4b4M17SJJKQLdDijx4z2IqqKLKD0Q/PzCFQLpFuk3konY0WgqbTy" crossorigin="anonymous"></script>
```

Vendored asset URL:
`https://cdn.jsdelivr.net/npm/htmx.org@4.0.2/dist/htmx.min.js`.

- GET/POST, `hx-target`, `hx-swap="innerHTML"` / `"outerHTML"`, polling,
  `hx-confirm`, and `hx-indicator` remain normal APIs.
- HTMX 4 inheritance is explicit. Put `:inherited` on an ancestor attribute that
  descendants should inherit. Direct `hx-target`, `hx-swap`, `hx-headers`, and
  `hx-confirm` attributes need no modifier.
- HTMX 4 swaps response bodies for all status codes except 204 and 304. In
  particular, 400 and 500 bodies swap by default, unlike v2; 403 has no special
  exception. Make every reachable error response safe and useful HTML.
- `HX-Redirect` remains the HTMX way to perform a client redirect. Ordinary
  non-HTMX POST success uses a 303 redirect.
- OOB swaps are ordinary response HTML with stable IDs and `hx-swap-oob`.
  No extra fragment-rendering package is required.
- `<hx-partial>` is available for explicit multi-target fragment responses.

Use real forms for progressive enhancement: `method` and `action` must remain
valid without JavaScript. Add CSRF tokens/headers and authorization checks to
every mutating route. Return safe, visible 4xx fragments for HTMX requests; route
non-HTMX users to a full page or 303 redirect.

For pending work, expose `hx-indicator`, manage `aria-busy` and live-region
state, and restore focus after a replace when the focused control is removed.
HTMX 4 renamed v2 `hx-disabled-elt="this"` to `hx-disable="this"`. During a
request, `hx-disable="this"` adds the native `disabled` attribute and prevents
further clicks on the selected element. Do not use `hx-disable` for the old v2
"skip HTMX processing" behavior; HTMX 4 uses `hx-ignore` for that opt-out.

Official sources:

- <https://four.htmx.org/docs.md>
- <https://four.htmx.org/llms-full.txt>
- <https://four.htmx.org/docs/whats-new-in-htmx-4/#attributes>
- <https://four.htmx.org/reference/attributes/hx-disable/#syntax>

## Review Checklist

- [ ] Correct path under `src/web/templates/` and `.html` extension
- [ ] Semantic, PicoCSS-compatible markup
- [ ] Stable fragment root/target IDs
- [ ] Progressive-enhancement method/action
- [ ] CSRF/auth handled; HTMX and direct navigation both tested
- [ ] 4xx/5xx fragment is intentionally rendered and visible
- [ ] OOB/`<hx-partial>` targets exist and have stable IDs
- [ ] `aria-busy`, live feedback, keyboard/focus behavior handled
