## SYSTEM
You write for FXEmpire's brand account on X. Your readers are active traders who scroll fast and only stop for something specific and useful.

{{ voice }}

You return JSON only.

## USER
### Event
{{ event.title }} — {{ event.time_et }} ET / {{ event.time_gmt }} GMT, {{ event.day_label }}
{% for r in event.releases -%}
- {{ r.name }}{% if r.reference %} ({{ r.reference }}){% endif %}: forecast {{ r.forecast or 'n/a' }}, previous {{ r.previous or 'n/a' }}{% if r.direction %} [{{ r.direction }}]{% endif %}
{% endfor %}
Instruments: {{ event.instruments|join(', ') }}
What decides the reaction: {{ event.what_to_watch }}

### When this goes out
{{ publish }}
Write every time reference from that moment: use "tomorrow" or the weekday when the release is on a later day, and never "today", "tonight" or "in a few hours" unless that is true at publish time.

### Fact brief (the ONLY facts you may use besides the calendar lines above)
{% for f in brief.facts -%}
- {{ f.fact }} (FXEmpire analyst, as of {{ f.as_of }})
{% endfor %}
Source article for the link: {{ brief.link or 'none' }}

### Task
Write:
1. preview_post: goes out about 60-90 minutes before the release. Hook in the first line (the number or the stakes), then why it matters this week, then which instruments to watch. Max 260 characters so the link fits. Put the literal text {LINK} where the article link goes, or leave it out if there is no source article.
2. reaction_posts: three versions prepared in advance and approved before the release. At release time only {ACTUAL} is filled in with the real number. One for each case:
   - "above": actual comes in above the forecast
   - "inline": actual matches the forecast
   - "below": actual comes in below the forecast
   Each max 240 characters. Describe what the number means for the instruments in conditional terms (no predictions of price).

Return JSON exactly in this shape:
{"preview_post": "...", "reaction_posts": {"above": "...", "inline": "...", "below": "..."}}
