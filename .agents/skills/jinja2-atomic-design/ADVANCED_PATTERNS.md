# Advanced Jinja2 Patterns for HTMX 4

Companion to `SKILL.md`. Examples use the repository's
`src/web/templates/**/*.html` layout, PicoCSS, semantic HTML, and HTMX 4.0.2.

## 1. Page + Fragment Pair

Keep a complete page available for direct navigation and a focused fragment for
HTMX updates.

```jinja
{# src/web/templates/admin/connections.html #}
{% extends 'admin/base.html' %}

{% block content %}
  <section id="connections-content">
    {% include 'admin/_connections_status.html' %}
  </section>
{% endblock %}
```

```jinja
{# src/web/templates/admin/_connections_status.html #}
<div id="connections-grid" hx-swap="outerHTML">
  {% for connection in connections %}
    {% include 'admin/_platform_connection_card.html' %}
  {% endfor %}
</div>
```

The fragment has its own root ID. The route can render the same partial for
`/admin/connections/status`; the full page includes it for direct navigation.

## 2. Component Composition

Use macros for a repeated contract and `caller()` for arbitrary child content.

```jinja
{% macro task_card(task, title) -%}
  <article id="task-{{ task.id }}">
    <header><h3>{{ title }}</h3></header>
    <div class="task-card__body">{{ caller() }}</div>
  </article>
{%- endmacro %}
```

```jinja
{% call task_card(task, 'Daily Vertical') %}
  {% include 'admin/tasks/_task_card_meta.html' %}
  {% include 'admin/tasks/_task_actions_daily.html' %}
{% endcall %}
```

Do not pass rendered HTML strings. If optional structured data is needed, use
`None` and create an internal immutable/local structure instead of a mutable
parameter default.

## 3. `with context` for Top-Level Organisms

Use `with context` only when a layout-level component genuinely owns global
template state.

```jinja
{# src/web/templates/admin/_main_navigation.html #}
{% macro main_navigation() %}
  <nav aria-label="Administration">
    <a href="/admin" {% if request.url.path == '/admin' %}aria-current="page"{% endif %}>
      Dashboard
    </a>
  </nav>
{% endmacro %}
```

```jinja
{% from 'admin/_main_navigation.html' import main_navigation with context %}
{{ main_navigation() }}
```

Atoms and reusable molecules should receive explicit inputs.

## 4. OOB Swaps

OOB elements are regular HTML in the same response. Give every target a stable
ID; no special Jinja renderer is needed.

```jinja
{# Primary target #}
<article id="task-fetch" aria-live="polite">
  <p>Fetch started.</p>
</article>

{# Existing page target #}
<p id="tasks-summary" hx-swap-oob="outerHTML" aria-live="polite">
  {{ active_tasks }} tasks active
</p>
```

HTMX processes `#tasks-summary` out of band and removes that element from the
normal swap. A response containing only OOB elements can leave the primary
target unchanged.

Prefer OOB for one nearby action when the page already has stable duplicate
targets. Prefer a larger fragment only when the related UI is one coherent
region.

## 5. `<hx-partial>` Responses

`<hx-partial>` is an explicit multi-target response shape. Each wrapper has its
own target and optional swap:

```html
<hx-partial hx-target="#notifications">
  <li id="notification-42">Task started</li>
</hx-partial>

<hx-partial hx-target="#tasks-grid" hx-swap="outerHTML">
  <section id="tasks-grid">...</section>
</hx-partial>
```

A response containing only `<hx-partial>` elements performs those partial
updates without changing the request's main target. Use this when independently
named target regions are clearer than OOB response nodes.

## 6. HTMX 4 Explicit Inheritance

HTMX 4 does not implicitly inherit attributes the way v2 did. Mark the
ancestor-side attribute:

```jinja
<section
  hx-headers:inherited='{"X-CSRF-Token": "{{ csrf_token(request) }}"}'
  hx-target:inherited="#task-feedback"
  hx-swap:inherited="innerHTML">
  <button hx-post="/admin/tasks/daily/trigger">Daily</button>
  <button hx-post="/admin/tasks/weekly/trigger">Weekly</button>
</section>
```

Use direct `hx-target`, `hx-swap`, `hx-headers`, and `hx-confirm` on a request
element without `:inherited`.

## 7. Progressive Enhancement and Redirects

A POST form keeps native behavior:

```jinja
<form
  method="post"
  action="/admin/tasks/daily/trigger"
  hx-post="/admin/tasks/daily/trigger"
  hx-target="#task-feedback"
  hx-swap="innerHTML"
  hx-confirm="Start the daily task?"
  hx-headers='{"X-CSRF-Token": "{{ csrf_token(request) }}" }'>
  <button type="submit">Start daily task</button>
</form>
<div id="task-feedback" aria-live="polite"></div>
```

Route behavior:

1. Authenticate and validate CSRF before the use case.
2. For an HTMX request, return the focused fragment and an intentional status.
3. For a successful direct POST, return 303 to a GET endpoint.
4. When an HTMX auth/session flow must navigate, send `HX-Redirect`.
5. For direct auth/session failures, return the normal redirect/full page.

Never put secrets or credentials in templates. Inject only the CSRF token and
non-sensitive display state.

## 8. Visible Errors in HTMX 4

HTMX 4 swaps every response code except 204 and 304. It swaps 400, 500, and
403 bodies by default; do not rely on v2's 4xx/5xx no-swap behavior.

```jinja
{# A 422/400 fragment, returned intentionally by the route #}
<section id="publish-result" role="alert" aria-live="assertive">
  <h2>Video was not published</h2>
  <ul>
    {% for error in errors %}
      <li>{{ error }}</li>
    {% endfor %}
  </ul>
</section>
```

Sanitize server messages and never render a traceback, credentials, or raw
exception details. If an error body is not designed for the active target,
configure the route/response deliberately rather than allowing accidental swap.

## 9. Polling

```jinja
<section
  id="task-logs"
  hx-get="/admin/tasks/logs/daily"
  {% if not task_complete %}hx-trigger="every 2s"{% endif %}
  hx-target="#task-logs"
  hx-swap="outerHTML"
  aria-live="polite"
  aria-busy="{{ 'true' if not task_complete else 'false' }}">
  ...
</section>
```

Stop polling when the state reaches a terminal condition. Do not return a new
polling trigger from a completed state.

## 10. Busy State, Announcements, and Focus

Use `hx-indicator` plus HTMX 4 request disabling:

```jinja
<button
  type="submit"
  hx-disable="this"
  aria-describedby="publish-progress"
>
  Publish
</button>
<span id="publish-progress" class="htmx-indicator" aria-live="polite">
  Publishing…
</span>
```

Request lifecycle handling should:

- Migrate v2 `hx-disabled-elt="this"` to `hx-disable="this"` on the initiating
  control. During the request, HTMX adds `disabled` and blocks further clicks.
- Use `hx-ignore` when replacing the old v2 `hx-disable` processing opt-out.
- Set `aria-busy="true"` on the owned result/form region.
- Keep `aria-live` text short and meaningful.
- Clear disabled/busy state for success and error paths.
- Restore focus to the replacement control or a visible result heading after
  `outerHTML`.

`hx-disable` is the v4 request-disabling attribute; it no longer means "skip
processing."

## 11. Official Inclusion

```html
<script src="https://cdn.jsdelivr.net/npm/htmx.org@4.0.2" integrity="sha384-6NzMyCdh08UZ4b4M17SJJKQLdDijx4z2IqqKLKD0Q/PzCFQLpFuk3konY0WgqbTy" crossorigin="anonymous"></script>
```

Vendored URL:
<https://cdn.jsdelivr.net/npm/htmx.org@4.0.2/dist/htmx.min.js>

Official documentation:

- <https://four.htmx.org/docs.md>
- <https://four.htmx.org/llms-full.txt>
- <https://four.htmx.org/docs/whats-new-in-htmx-4/#attributes>
- <https://four.htmx.org/reference/attributes/hx-disable/#syntax>
