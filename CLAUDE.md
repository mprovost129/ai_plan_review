# AI Building Inspection Assistant

## Concept

An AI Building Inspection Assistant that acts like a spell checker for residential
construction drawings. It reviews plans, identifies potential code and design
issues, explains why they matter, and suggests possible corrections. It is
intended to assist designers — **not** replace professional judgment or code
officials.

### Core Vision

- Automatically review residential plans before submission.
- Flag potential code violations and missing details.
- Provide explanations and suggested fixes.
- Integrate directly into the design workflow.

### Development Roadmap

1. **Rule Checker** — check smoke/CO detectors, stair geometry, ceiling
   heights, door widths, egress windows, guardrails, handrails, ventilation,
   garage separation, insulation schedules, and other rule-based items.
2. **Drawing Understanding** — read PDF, DWG, or DXF files and recognize
   walls, windows, doors, rooms, stairs, beams, foundations, and roof framing.
3. **Code Checking** — support a specific jurisdiction (start with
   Massachusetts) and run thousands of automated checks against the
   applicable residential code.
4. **Explain Findings** — highlight issues directly on the plan, explain the
   applicable requirement, and reference the relevant code section.
5. **Suggest Fixes** — recommend practical design changes such as resizing
   windows, adjusting stairs, or relocating framing to resolve issues.

### Example Findings (illustrative)

- Missing smoke detector outside Bedroom 3.
- Stair headroom appears below minimum requirement.
- Bedroom egress window may be undersized.
- Beam span may require engineering review.
- Missing GFCI protection in garage.
- Required carbon monoxide alarms not shown.

### Designer Dashboard

- Overall Plan Health score.
- Structure, Code, Energy, and Accessibility status.
- Live issue updates as drawings change.

### Integration Opportunities

Draw house → generate wall assemblies → estimate lumber → run AI inspection
→ review correction list → export permit-ready plans.

### Why This Has Potential

- Reduces repetitive plan review.
- Helps catch common errors before permit submission.
- Improves quality and consistency.
- Fits naturally with existing residential design and estimating software.

### Recommendation

Begin with Massachusetts residential code and build a highly accurate review
assistant before expanding to additional jurisdictions.

## Current State

This repo is an early-stage Django project for the assistant above. Stage 1
(Rule Checker) has a first pass in code, now with Stage 3's first pass of
Massachusetts-verified thresholds/citations layered in (see below); Stage 2
(Drawing Understanding) has a narrow first slice (PDF text/table extraction
only — no geometry recognition); the rest of Stages 3-5 (on-plan findings
UI, fix suggestions, dashboard) have not been started. What's in place
today:

- **Stack**: Django 6.0, PostgreSQL, Redis (cache), Gunicorn + Whitenoise
  (prod serving), django-axes (login brute-force protection), pytest +
  pytest-django, ruff for lint/format.
- **Apps**:
  - `users` — custom `User` model (`users/models.py`), email as
    `USERNAME_FIELD`, no username field.
  - `core` — currently just a `HomeView` (`core/views.py`) rendering
    `templates/core/home.html`.
  - `plans` — Stage 1 rule checker. Models (`plans/models.py`):
    `Project` (owned by a `User`) → `Plan` revisions → `Room` / `Stair` /
    `Garage` / `InsulationSchedule` checklist entries → `Finding` results.
    The checklist is filled in manually — there's no drawing parsing yet, so
    this only works off of manually entered dimensions/flags. `plans/rules.py`
    holds the check functions (`run_all_checks(plan)` clears and regenerates
    a plan's findings) covering smoke/CO alarms, ceiling height, door width,
    egress windows, ventilation, GFCI, stair geometry, handrails, guardrails,
    garage separation, and insulation schedule completeness. Targets 780 CMR
    51 (Massachusetts Residential Code, 10th ed., IRC 2021 + MA amendments),
    for NEW construction only (not existing-building alterations). Each
    check's `code_reference` states whether the value is confirmed matching
    base IRC 2021 as adopted by MA, or is a Massachusetts amendment — see
    the module docstring in `plans/rules.py` for the full per-category
    verification writeup. The MA dual primary/secondary egress door
    requirement, the photoelectric smoke alarm requirement, and the
    handrail riser-count (4+) threshold are now modeled via `Room.door_role`
    /`door_height_in`, `Room.smoke_detector_type`, and `Stair.riser_count`
    respectively. Insulation R-values remain presence-checked only (not
    against a numeric minimum), since MA's actual minimums depend on
    municipal energy-code adoption, climate zone, and compliance path — no
    single statewide number applies. This was a research pass done via web
    search against secondary sources (UpCodes, Mass.gov, Cornell LII), not
    a licensed code official's review — treat it as a strong first pass,
    not a compliance guarantee.

    Stage 5 first slice — suggested fixes: every `Finding` has a
    `suggested_fix` (`plans/models.py`), populated at every finding call
    site in `plans/rules.py` (all threaded through the `_finding()` helper's
    new `suggested_fix` param). These are deterministic, mechanical
    restatements of the specific numbers the check already computed (e.g.
    "raise Bedroom 1's ceiling to at least 84\", currently 70\"") — no AI
    involved, and explicitly not a claim that it's the designer's *best*
    option (e.g. relocating a wall vs. resizing a window), just *a* fix
    that resolves that specific check. Shown in a "Suggested Fix" column on
    the plan detail page's findings table, with a caveat line above it.
    `plans/tests/test_rules.py::test_every_finding_has_a_suggested_fix` is
    a regression guard (comprehensive multi-violation plan, asserts every
    returned Finding has a non-empty `suggested_fix`) — easy to forget when
    adding a new finding call site later.
    Two ways to enter checklist data and trigger checks:
    - Django admin — inlines on the `Plan` change page, plus a
      "Run Stage 1 rule checks" bulk action.
    - End-user CRUD at `/plans/` (`plans/views.py`, `plans/urls.py`,
      `templates/plans/`) — owner-scoped (`LoginRequiredMixin` + queries
      filtered to `request.user`'s projects) create/edit/delete for
      projects, plans, rooms, and stairs, get-or-create edit pages for the
      one-to-one Garage/InsulationSchedule, and a "Run Rule Checks" button
      on the plan detail page that shows findings inline.

    A first cut of the concept doc's "Designer Dashboard" Plan Health idea:
    `Plan.checks_run_at` (set by `run_all_checks`) plus `violation_count`/
    `warning_count`/`health_status` properties (`not_checked`/`violations`/
    `warnings`/`clean`) — a rough qualitative signal, not a scored/weighted
    metric. Shown as a badge on both the plan detail header and each plan's
    row on the project detail page.

    Designer Dashboard, Structure/Code/Energy/Accessibility breakdown:
    `Plan.DASHBOARD_GROUPS` (`plans/models.py`) maps each `Finding.Category`
    into one of the concept doc's 4 headline groups (Structure: stair,
    guardrail, handrail; Code: smoke/CO, ceiling height, door width, egress
    window, ventilation, garage separation, GFCI; Energy: insulation).
    Accessibility maps to no categories on purpose — Stage 1 has no
    accessibility rules yet, so `Plan.dashboard_status` reports it as
    `not_applicable` rather than implying coverage that doesn't exist,
    matching how known gaps are flagged elsewhere (photoelectric alarm
    type, dual egress doors, handrail riser-count threshold). Same
    severity-priority logic as `health_status`, scoped per group:
    `not_checked` (before `run_all_checks`) / `violations` / `warnings` /
    `clean`, each with a `violation_count`/`warning_count`. Pure aggregation
    of existing `Finding` rows — no new model fields, no new AI calls. Shown
    as 4 color-coded cards at the top of the plan detail page, above the
    Drawing section. Verified against the real plan (Plan #6): Code shows 2
    violations (missing primary/secondary egress door, still using the
    plan's 2 known findings), Energy shows 1 warning (missing insulation
    schedule), Structure shows clean, Accessibility shows "no Stage 1 rules
    yet".

    Stage 2 first slice: `Plan.drawing_file` (PDF-only, validated by
    extension) plus `extracted_text`/`extracted_tables`/`text_extracted_at`.
    `plans/drawing_extraction.py`'s `extract_drawing_text(plan)` uses
    `pdfplumber` to pull embedded text/tables out of the uploaded PDF and
    persist them — it does **not** recognize walls, doors, rooms, or any
    other geometry, and scanned/rasterized PDFs with no embedded text will
    yield little or nothing (that needs OCR, still out of scope). An
    "Extract Text" button on the plan detail page (`plans:plan-extract-text`)
    triggers it and shows the raw text/tables read-only next to the
    checklist; nothing is auto-filled from it.

    Geometry recognition: `plans/geometry_recognition.py`'s
    `recognize_rooms(plan, page_number=1)` renders one page of the drawing
    to an image (`pypdfium2`) and sends it to Claude's vision API
    (`claude-opus-4-8`, structured JSON output) in a **single call** asking
    it to identify rooms, doors, AND windows with approximate bounding
    boxes — extending to doors/windows added no extra API cost, since it's
    the same call with a bigger schema. Real multi-sheet residential plan
    sets almost never have the floor plan on page 1 (it's usually a cover
    sheet, then site/foundation plans first) — the plan detail page has a
    page-number field next to the "Recognize Rooms" button so the user
    picks the sheet. Results are merged into `Plan.recognized_rooms` /
    `Plan.recognized_openings` per page (each entry carries a `page` key,
    openings also carry `element_type`: `'door'`/`'window'`; re-running a
    page replaces only that page's entries in each field), with
    `rooms_recognized_at` as the last-run timestamp for both. This is an
    LLM's visual interpretation, **not** precise CAD geometry — items can
    be missed, mislabeled, or placed approximately; door/window `label` is
    whatever tag/size text was legible (often blank) — dimensions are
    never estimated. Walls, beams, foundations, and roof framing (the rest
    of the concept doc's Stage 2 vision) are still not attempted — that
    was explicitly scoped out as a multi-week research-grade undertaking
    when this increment was decided. Requires `ANTHROPIC_API_KEY` in
    `.env`, and **each click bills a paid API call** — the button is
    labeled accordingly. This machine's outbound HTTPS goes through a
    TLS-inspecting local proxy, which broke the Anthropic SDK's requests
    with a connection error until `truststore.inject_into_ssl()` was added
    (module-level in `geometry_recognition.py`) to use the OS's native
    certificate store instead of the bundled one — harmless if no such
    proxy is present. Tests mock the Anthropic client
    (`plans/tests/test_geometry_recognition.py`) rather than calling the
    real API; verified against a real user-uploaded plan (Plan #6): page 1
    (cover sheet) correctly returned nothing, page 3 (first floor)
    returned 11-12 correctly-labeled rooms plus 5 doors and 7 windows in
    one call, with cropped-image inspection confirming a door and two
    windows landed on their actual drawn locations.

    Zero-input variant: `find_floor_plan_pages(pdf_path)` locates likely
    floor-plan sheets for free (no vision call) by searching each page's
    text layer for a title-block line containing both "floor plan" and
    "scale" (e.g. "FIRST FLOOR PLAN - SCALE: 1/4\" = 1'-0\"") — requiring
    both on the same line specifically excludes a cover sheet's sheet
    index (e.g. "A-2 FIRST FLOOR PLAN" with no scale), which would
    otherwise false-positive and waste a vision call recognizing a cover
    sheet. `recognize_all_floor_plan_pages(plan)` runs this, then calls
    `recognize_rooms` on every page found, merging all results. The "Auto-
    Detect Floor Plans" button on the plan detail page needs no page
    number — bills one API call per floor-plan page found. Verified against
    the same real plan: correctly found only pages 3 and 4 (not the cover
    sheet's index), recognizing 11 rooms on the first floor and 17 on the
    second (bedrooms, baths, closets, laundry, etc.) with zero manual input
    beyond clicking the button.

    Bridge from recognized rooms to the Stage 1 checklist: each recognized
    room on the plan detail page has an "+ Add as Room" link to
    `plans:room-create` with `label`/`room_type` query params;
    `geometry_recognition.guess_room_type(label)` is a keyword heuristic
    (e.g. "Bedroom 3" -> bedroom, "Two Car Garage" -> garage, unmatched ->
    `other`) that pre-fills the room type, and `RoomCreateView.get_initial()`
    reads both params (validating `room_type` against `Room.RoomType.values`
    before trusting it). Only name + room type are pre-filled — ceiling
    height, doors, alarms, etc. still require manual entry since vision
    recognition doesn't extract those.

    Stage 4 first slice — visual findings overlay: `plans/plan_visualization.py`'s
    `render_annotated_page(plan, page_number)` re-renders a recognized page
    (reuses `geometry_recognition.render_page_png`, now unprefixed since
    it's shared across modules) and draws a color-coded box + label around
    each room recognized on that page — no extra AI call, pure PIL drawing
    over existing data. Color comes from `_room_status_color`, which
    matches a recognized room's label to a checklist `Room` by exact
    case-insensitive name and looks at that Room's `Finding`s: red
    (violation) / yellow (warning) / green (no findings) / gray (no
    matching checklist Room yet — most rooms, until bridged via "+ Add as
    Room"). Also draws `Plan.recognized_openings` (doors/windows) in a
    fixed color by type (blue door, cyan window, thinner outline) — not
    finding-status-based, since openings aren't linked to a checklist
    entry. Served on demand (not stored) via `plans:plan-annotated-image`
    (`?page=N`, returns `image/png`); "View Page N Annotated" links appear
    under the recognized-rooms/openings tables with a color legend.
    Matching is by name only, not a stored FK — renaming either side after
    bridging breaks the match silently (shows gray instead of erroring).
    Verified against the real plan's page 3: gray boxes correctly drawn
    around Kitchen, Lav, Hall, and Pantry matching their actual drawn
    boundaries; after adding door/window recognition, cropped-image
    inspection also confirmed a door and two windows landed on their real
    locations.
    Hands-free bridge, step 2 — bulk-add + deterministic size-tag parsing:
    the concept doc's "0 user input" goal surfaced a real gap — the "+ Add
    as Room" bridge only carried name/room_type, so a recognized plan with
    a dozen rooms still needed a dozen manual clicks, and door/window
    dimensions still had to be retyped even though Stage 2 had already
    boxed and labeled them. Two additions close part of that:
    `plans/opening_parsing.py`'s `parse_opening_size(label)` deterministically
    reads the standard architectural door/window size-tag convention (e.g.
    "3068" -> 3'-0"x6'-8", "DH3050" -> 3'-0"x5'-0") off a recognized
    opening's `label` — pure string parsing of text already legible on the
    drawing, no AI call, returns `None` (never guesses) for anything that
    isn't a clean 4-digit `WWHH` tag. `plans/geometry_matching.py`'s
    `match_openings_to_room(room, openings)` pairs a recognized room with
    the first same-page door/window whose bounding box overlaps
    it — a cheap proxy for "this opening is in this room" using only
    data Stage 2 already produced; not authoritative (a room with several
    doors just gets the first list-order match), so it's presented as a
    hint to verify, not a fact.

    `AddAllRecognizedRoomsView` (`plans:plan-add-all-recognized-rooms`)
    bulk-creates a checklist `Room` for every recognized room not already
    matched by case-insensitive name, pre-filling `door_width_in`/
    `door_height_in` (and, for guessed bedrooms, `egress_window_width_in`/
    `egress_window_height_in`) from a matched opening's parsed size when
    available. The single "+ Add as Room" link gained the same query-param
    prefill (`RoomCreateView.get_initial()` now also reads
    `door_width_in`/`door_height_in`/`egress_window_width_in`/
    `egress_window_height_in`, validated as digits before trusting). The
    "Recognized doors & windows" table gained a "Parsed size" column, and
    the "Recognized rooms" table gained a "Matched door/window" column,
    both showing what will get pre-filled.

    This forced `Room.ceiling_height_in` to become nullable
    (migration `0009_alter_room_ceiling_height_in`) — a 2D floor plan has
    no vertical dimension, so bulk-add can't supply a ceiling height
    without fabricating one, and this project's rule against fabricating
    compliance-relevant numbers applies as much to deterministic code as to
    AI. `RoomForm.__init__` explicitly re-marks the field `required=True` so
    the manual single-room form's UX is unchanged — only bulk/hands-free
    creation can leave it blank. `check_ceiling_heights` (`plans/rules.py`)
    treats a null height as a new `Finding.Severity.INFO` finding ("not yet
    entered — could not be determined from a 2D floor plan"), not a
    violation or warning — INFO was already a defined severity choice but
    unused until now. INFO deliberately doesn't count toward
    `violation_count`/`warning_count`/`health_status` or the Designer
    Dashboard rollup, so a bulk-added room reads as "needs a value," not as
    a code failure that isn't real. Verified end-to-end against throwaway
    demo data (not the real plan, since this mutates checklist state): a
    recognized "Bedroom 3" with an overlapping "2668" door and "DH3050"
    window bulk-added correctly as 30"x80" door / 36"x60" egress window,
    ceiling height left blank and surfaced as an INFO finding after running
    checks, while a "Kitchen" with a blank-label door correctly got no
    pre-filled dimensions. Primary/secondary egress door *role* is still
    not inferred (a fuzzier judgment call, deliberately deferred) — a
    bulk-added plan's egress-door violations only clear once a human tags
    which room's door is primary/secondary, same as before this change.

    Hands-free bridge, step 3 — guessed egress door role: the previous step
    left one manual step even after bulk-adding rooms — Massachusetts's dual
    primary/secondary egress door requirement still needed a human to open
    each room and set Door Role, since nothing tagged *which* recognized
    door was which. `geometry_recognition.py`'s vision call now also asks
    for each door's `guessed_role` (`primary_egress`/`secondary_egress`/
    `interior`/`unknown`) in the same schema/call as before (no extra API
    cost) — the prompt tells it the primary is typically the street-facing
    front door (porch/stoop/walkway cues) and to guess at most one door per
    sheet as primary. `guess_door_role()` maps that to a `Room.DoorRole`
    choice ('interior'/'unknown'/anything else -> blank, never guessed).
    Both `AddAllRecognizedRoomsView` and the single "+ Add as Room" link
    (via a new `door_role` query param, validated against
    `Room.DoorRole.values` like `room_type` already was) now pre-fill this
    alongside the door dimensions from step 2. It's explicitly framed as a
    guess to confirm, not a fact: the plan detail page's recognized-rooms
    and recognized-openings tables show a "role?" badge / "Guessed role"
    column, and correcting a wrong guess is the same one-field edit
    (a room's Door Role dropdown on its "Edit" page) a human would've used
    anyway — no bespoke undo UI. No enforcement stops the AI from guessing
    the same role on two doors on one page; the prompt asks for at most one
    primary but a human still needs to notice and fix a double-guess.
    Verified end-to-end (throwaway demo project, not the real plan): a
    front door tagged "3068" bulk-added as Entry/primary_egress and a back
    door tagged "2668" bulk-added as Mudroom/secondary_egress correctly
    cleared both of Massachusetts's egress-door violations after
    `run_all_checks` with zero manual door-role tagging — the exact gap
    that motivated this step.

    Hands-free bridge, step 4 — recognized smoke/CO alarm symbols: the same
    false-violation pattern that motivated step 3 (egress door role) also
    applied to every bulk-added bedroom's smoke alarm — `has_smoke_detector`
    defaults to `False`, so `check_smoke_co` always flagged a VIOLATION even
    when the drawing clearly shows an alarm symbol. The vision call
    (`geometry_recognition.py`) now also recognizes smoke/CO alarm symbols
    (same schema/call, no extra cost) with an `alarm_type` guess
    (`'smoke'`/`'co'`/`'combo'`/`'unknown'`) — never a detector *type* guess
    (photoelectric vs. ionization isn't shown on a floor plan symbol, so
    `check_smoke_co`'s existing "not confirmed photoelectric" WARNING still
    applies after bulk-add). Persisted to a new `Plan.recognized_alarms`
    field (migration `0010_plan_recognized_alarms`), each entry page-scoped
    and merged like rooms/openings.

    Matching an alarm to a room needed different geometry than doors/
    windows: `geometry_matching.match_alarms_to_room()` uses point
    containment (the alarm's bounding-box center falls inside the room's
    bounding box) rather than edge overlap, since an alarm symbol is
    normally drawn well inside a room (ceiling-mounted), not straddling a
    wall like a door/window. `AddAllRecognizedRoomsView` sets
    `has_smoke_detector=True` for a `'smoke'`/`'combo'` match and
    `has_co_alarm=True` for a `'co'`/`'combo'` match on ANY matched room
    (not just bedrooms) — Massachusetts's CO-alarm check is plan-wide (any
    room with `has_co_alarm=True` satisfies it), matching where alarms are
    actually placed (hallways/common areas, not necessarily inside a
    bedroom). Same treatment as the earlier hands-free steps: the single
    "+ Add as Room" link gained matching `has_smoke_detector`/`has_co_alarm`
    query params (`RoomCreateView.get_initial()`, boolean `'1'` check), and
    the plan detail page shows a "Recognized smoke/CO alarms" table plus a
    "Matched alarm(s)" column on the recognized-rooms table — flagged as a
    guess to verify, no different from the door-role/dimension guesses.
    Verified end-to-end (throwaway demo project): a bulk-added bedroom with
    an overlapping "SD" symbol correctly cleared its VIOLATION-level missing
    smoke detector finding (leaving only the honest "not confirmed
    photoelectric" WARNING), and a hallway's "SD/CO" combo symbol correctly
    cleared the plan-wide missing-CO-alarm violation too.

- **Settings** live in `config/Settings/` split into `base.py`, `dev.py`,
  `prod.py`; `DJANGO_SETTINGS_MODULE` defaults to `config.Settings.dev` for
  tests (see `pyproject.toml`).
- **Auth**: standard Django auth + registration templates (login, password
  reset flow) are present; `AXES_FAILURE_LIMIT = 5` with a 1-hour cooloff.
- Secrets/config are loaded from `.env` via `python-dotenv`; `SECRET_KEY`,
  `DB_NAME`, `DB_USER`, `DB_PASSWORD` are required env vars with no defaults.

## Working Conventions

- Lint/format with `ruff` (line length 88, target py313); first-party import
  groups are `core`, `users`, and `plans` (see `pyproject.toml`).
- Tests run with `pytest` (`pytest-django`), settings module
  `config.Settings.dev`. Test files: `test_*.py` / `*_test.py` (see
  `plans/tests/test_rules.py` for the rule-engine test style/fixtures).
- When adding a new Django app for roadmap work, register it in
  `INSTALLED_APPS` in `config/Settings/base.py` and add it to the ruff
  `known-first-party` list.
- Keep jurisdiction-specific code logic (starting with Massachusetts,
  per the Recommendation above) isolated from the generic rule-checking
  engine so additional jurisdictions can be added later without a rewrite.

## Updating This File

This file should evolve as the project moves through the roadmap stages —
update "Current State" whenever a new stage's functionality lands, and
keep the roadmap section in sync if scope changes.
