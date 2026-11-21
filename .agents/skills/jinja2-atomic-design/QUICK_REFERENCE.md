# Jinja2 + PicoCSS + HTMX 4 Quick Reference

## Project Paths

```text
src/web/templates/
  base.html                         # shared public layout
  macros.html                       # shared macro collection
  index.html
  setup.html
  common/partials/async_content.html
  admin/base.html                   # admin layout
  admin/connections.html
  admin/_connections_status.html    # response fragment
  admin/tasks/_task_card_shell.html
```

Use `.html` consistently. Prefer `_name.html` for a response fragment when
that matches its neighbors, and keep domain fragments next to their pages.

## Small Component

```jinja
{# src/web/templates/common/partials/status_badge.html #}
{% macro status_badge(label, tone='neutral') -%}
  {% set tones = ['success', 'warning', 'danger', 'neutral'] %}
  {% set resolved_tone = tone if tone in tones else 'neutral' %}
  <span class="status-badge" data-tone="{{ resolved_tone }}">
    {{ label }}
  </span>
{%- endmacro %}
```

```jinja
{% from 'common/partials/status_badge.html' import status_badge %}
{{ status_badge('Connected', tone='success') }}
```

Prefer immutable scalar parameters. If a caller must supply optional structured
data, use `None` and construct a local value inside the macro; never use a
mutable mapping as a default.

## Caller Slot

```jinja
{% macro article_card(title) -%}
  <article>
    <header><h3>{{ title }}</h3></header>
    <div>{{ caller() }}</div>
  </article>
{%- endmacro %}

{% call article_card('Connection') %}
  <p>{{ connection.status_label }}</p>
{% endcall %}
```

## PicoCSS Form with HTMX

```jinja
<form
  id="publish-form"
  method="post"
  action="/publish"
  hx-post="/publish"
  hx-target="#publish-result"
  hx-swap="innerHTML"
  hx-headers='{"X-CSRF-Token": "{{ csrf_token(request) }}"}'
  aria-busy="false">
  <label>
    Video
    <input name="video_id" required>
  </label>
  <button type="submit">
    Publish
    <span class="htmx-indicator" aria-hidden="true">…</span>
  </button>
</form>

<div id="publish-result" aria-live="polite"></div>
```

The normal form submission remains a progressive-enhancement fallback. The
route returns a fragment only for an HTMX request; otherwise it returns a 303
after success or a complete page for validation errors.

## GET, POST, Polling, and Confirmation

```jinja
<section
  id="tasks-grid"
  hx-get="/admin/tasks/status"
  hx-trigger="every 3s"
  hx-target="#tasks-grid"
  hx-swap="outerHTML"
  aria-live="polite">
  {{ caller() }}
</section>

<button
  type="button"
  hx-post="/admin/tasks/daily/trigger"
  hx-headers='{"X-CSRF-Token": "{{ csrf_token(request) }}"}'
  hx-target="#task-feedback"
  hx-swap="innerHTML"
  hx-confirm="Start the daily task?">
  Start
</button>
```

`hx-target`, `hx-swap`, `hx-headers`, and `hx-confirm` are direct attributes
on the request element, so they need no suffix.

## Explicit HTMX 4 Inheritance

```jinja
<div hx-target:inherited="#task-feedback" hx-swap:inherited="innerHTML">
  <button hx-post="/admin/tasks/fetch/trigger">Fetch</button>
  <button hx-post="/admin/tasks/daily/trigger">Daily</button>
</div>
```

Inheritance is explicit in v4. Do not assume a plain ancestor attribute is
inherited.

## Fragment Shape

```jinja
<section id="tasks-grid" aria-live="polite">
  {% for task in tasks %}
    {% include 'admin/tasks/_task_card_shell.html' %}
  {% endfor %}
</section>
```

The fragment root ID must match its target for `outerHTML`; otherwise the next
poll or action cannot find its replacement.

## Response Codes

HTMX 4 swaps all response codes except 204/304. A 400 or 500 body therefore
swaps into the target, and 403 is handled the same way as other swappable
codes. Return sanitized, intentional HTML for errors. Use an `HX-Redirect`
response header when an HTMX request must navigate, and a normal 303 for direct
form submissions.

## Busy and Focus

- Add an `htmx-indicator` for visible progress.
- Replace v2 `hx-disabled-elt="this"` with HTMX 4 `hx-disable="this"` on the
  initiating control. During the request, HTMX adds native `disabled` and
  prevents further clicks.
- Use `hx-ignore` for the old v2 `hx-disable` meaning: opt the element out of
  HTMX processing.
- Set and clear `aria-busy` on the owned result region.
- Announce concise outcomes through an `aria-live` region.
- Prefer replacing the smallest stable fragment. If a focused control disappears,
  move focus to the corresponding replacement or a visible result heading.

## Quality Checklist

- [ ] Semantic page works without JavaScript
- [ ] GET/POST URL, method, and CSRF are correct
- [ ] Target exists and fragment root ID is stable
- [ ] 4xx/5xx body is a safe, visible fragment
- [ ] OOB/partial targets have existing stable IDs
- [ ] Polling has a clear stop condition
- [ ] Loading, live announcement, keyboard focus checked

## Official References

- <https://four.htmx.org/docs.md>
- <https://four.htmx.org/llms-full.txt>
- <https://four.htmx.org/docs/whats-new-in-htmx-4/#attributes>
- <https://four.htmx.org/reference/attributes/hx-disable/#syntax>
