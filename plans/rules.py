"""Stage 3 (first pass): Massachusetts-verified rule checker.

Checks a Plan's checklist data (rooms, stairs, garage, insulation schedule)
against thresholds researched against the Massachusetts Residential Code —
780 CMR 51, 10th edition, which adopts the 2021 IRC with Massachusetts
amendments, effective 2024 and the sole code in effect as of mid-2025. This
targets NEW residential construction plan review; it does not model the
separate, more permissive provisions that apply to alterations of existing
buildings (780 CMR's existing-building/rehab provisions).

Per-category verification notes (see also each check function and its
`code_reference` strings):

- Ceiling height, egress windows, stairs (width/tread/riser/headroom),
  guardrails, garage separation: confirmed to match base IRC 2021 as adopted
  by 780 CMR 51 for new construction — no Massachusetts amendment found for
  these specific values. (Stairs: Massachusetts DOES relax riser/tread
  dimensions to 8-1/4"/9" for alterations of *existing* stairs, but that is
  a different, out-of-scope code path — this module targets new
  construction.)
- Doors: Massachusetts amends R311.2 to require a primary AND a secondary
  egress door per dwelling unit (primary >= 32" clear width, matching base
  IRC's single-door minimum; secondary >= 28" clear width and >= 78" clear
  height). `Room.door_role` tags which room's door serves each role;
  `check_door_widths` verifies each tagged door's dimensions AND that a
  plan has at least one of each role tagged at all.
- Ventilation: confirmed Massachusetts/IRC 2021 R303.3 requires MECHANICAL
  exhaust ventilation for bathrooms with a tub/shower/toilet — a natural
  (window) ventilation does not satisfy this (an earlier version of this
  checker incorrectly treated natural ventilation as sufficient).
- Smoke/CO alarms: location logic follows IRC R314.3/R315. Massachusetts
  also requires smoke alarms to be photoelectric-type, not ionization
  (M.G.L. c. 148 Sec. 26F; 527 CMR 1.00) — `Room.smoke_detector_type`
  captures this, and `check_smoke_co` warns when a detector is present but
  not confirmed photoelectric.
- Handrails: IRC only requires a handrail where a stair has 4 or more
  risers. `Stair.riser_count` is optional; when it's provided and below 4,
  `check_handrails` skips the requirement. When it's not provided, the
  check conservatively still requires a handrail.
- Insulation: intentionally checks only that R-values are filled in, not
  against a specific numeric minimum. Massachusetts insulation minimums
  depend on which energy code a municipality has adopted (base/Stretch/
  Specialized Opt-in), the building's climate zone (MA spans Zone 5 and
  Zone 6), and the compliance path chosen (prescriptive R-value tables vs.
  a HERS index performance path) — there is no single statewide number.
- GFCI: fixed a citation bug — this was pointing at the IRC's own electrical
  chapter (E3902), but Massachusetts's electrical code is 527 CMR 12.00,
  which adopts NFPA 70 (NEC) rather than the IRC electrical chapters.
  Citations now point at NEC 210.8.

Hands-free room creation: `Room.ceiling_height_in` is nullable (the manual
checklist form still requires it — see `RoomForm.__init__`) so bulk-adding
rooms from Stage 2 recognition doesn't have to fabricate a value a 2D floor
plan can't show. `check_ceiling_heights` reports a null height as an INFO
finding rather than a violation, since "not yet entered" isn't the same
claim as "measured and non-compliant" — INFO findings don't count toward
`violation_count`/`warning_count` or the Designer Dashboard rollup.

Stage 5 first slice — suggested fixes: every finding carries a
`suggested_fix`, a practical, mechanical restatement of the specific
numbers the check already computed (e.g. "raise the ceiling to at least
84\", currently 70\""). These are deterministic and derived only from
values already on the finding — no AI involved, and no claim that the
suggestion is the *best* fix, only *a* fix that resolves the specific
numeric or presence check that failed. A designer may have a better
option (e.g. relocating a wall instead of resizing a window).
"""

from django.utils import timezone

from .models import Finding, Room

MIN_HABITABLE_CEILING_HEIGHT_IN = 84
MIN_BATHROOM_CEILING_HEIGHT_IN = 80

# MA amendment to R311.2 — a dwelling unit needs both of these.
MIN_PRIMARY_EGRESS_DOOR_WIDTH_IN = 32
MIN_SECONDARY_EGRESS_DOOR_WIDTH_IN = 28
MIN_SECONDARY_EGRESS_DOOR_HEIGHT_IN = 78

MIN_HANDRAIL_REQUIRED_RISER_COUNT = 4

MIN_EGRESS_NET_CLEAR_AREA_SQFT = 5.7
MIN_EGRESS_CLEAR_HEIGHT_IN = 24
MIN_EGRESS_CLEAR_WIDTH_IN = 20
MAX_EGRESS_SILL_HEIGHT_IN = 44

# New-construction values (780 CMR 51 / IRC 2021, unamended for these
# sections). Do not reuse for existing-stair alteration work — MA relaxes
# riser/tread to 8-1/4"/9" in that separate context.
MIN_STAIR_WIDTH_IN = 36
MIN_TREAD_DEPTH_IN = 10
MAX_RISER_HEIGHT_IN = 7.75
MIN_HEADROOM_IN = 80
MIN_GUARDRAIL_HEIGHT_IN = 36
MIN_HANDRAIL_HEIGHT_IN = 34
MAX_HANDRAIL_HEIGHT_IN = 38

GFCI_REQUIRED_ROOM_TYPES = {Room.RoomType.GARAGE, Room.RoomType.BATHROOM, Room.RoomType.KITCHEN}
HABITABLE_ROOM_TYPES = {Room.RoomType.BEDROOM, Room.RoomType.LIVING, Room.RoomType.KITCHEN}


def _finding(category, severity, message, code_reference='', suggested_fix='', room=None, stair=None):
    return dict(
        category=category,
        severity=severity,
        message=message,
        code_reference=code_reference,
        suggested_fix=suggested_fix,
        room=room,
        stair=stair,
    )


def check_smoke_co(plan):
    findings = []
    bedrooms = [r for r in plan.rooms.all() if r.room_type == Room.RoomType.BEDROOM]
    for room in bedrooms:
        if not room.has_smoke_detector:
            findings.append(
                _finding(
                    Finding.Category.SMOKE_CO,
                    Finding.Severity.VIOLATION,
                    f'Missing smoke detector in {room.name}.',
                    'IRC R314.3 (MA 780 CMR 51 — no MA amendment)',
                    f'Add a smoke detector in {room.name}.',
                    room=room,
                )
            )
        elif room.smoke_detector_type != Room.SmokeDetectorType.PHOTOELECTRIC:
            findings.append(
                _finding(
                    Finding.Category.SMOKE_CO,
                    Finding.Severity.WARNING,
                    f'{room.name} smoke alarm is not confirmed as photoelectric-type.',
                    'M.G.L. c. 148 Sec. 26F; 527 CMR 1.00 (MA requires photoelectric)',
                    f'Specify a photoelectric-type smoke alarm for {room.name} (not ionization).',
                    room=room,
                )
            )
    if bedrooms and not any(r.has_co_alarm for r in plan.rooms.all()):
        findings.append(
            _finding(
                Finding.Category.SMOKE_CO,
                Finding.Severity.VIOLATION,
                'Required carbon monoxide alarms not shown.',
                'IRC R315.3 (MA 780 CMR 51 — no MA amendment)',
                'Add carbon monoxide alarms (typically outside each sleeping area and on each story).',
            )
        )
    return findings


def check_ceiling_heights(plan):
    findings = []
    for room in plan.rooms.all():
        if room.room_type == Room.RoomType.BATHROOM:
            minimum = MIN_BATHROOM_CEILING_HEIGHT_IN
        elif room.room_type in HABITABLE_ROOM_TYPES:
            minimum = MIN_HABITABLE_CEILING_HEIGHT_IN
        else:
            continue
        if room.ceiling_height_in is None:
            # Not an assumed violation — a 2D floor plan has no vertical
            # dimension, so hands-free room creation can't fill this in.
            # INFO (not WARNING/VIOLATION) so it doesn't count toward
            # violation_count/warning_count or the dashboard rollup.
            findings.append(
                _finding(
                    Finding.Category.CEILING_HEIGHT,
                    Finding.Severity.INFO,
                    f'{room.name} ceiling height not yet entered — could not be '
                    f'determined from a 2D floor plan.',
                    'IRC R305.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Confirm {room.name}\'s ceiling height from a section/elevation '
                    f'drawing or site measurement (needs {minimum}" minimum) and enter it.',
                    room=room,
                )
            )
            continue
        if room.ceiling_height_in < minimum:
            findings.append(
                _finding(
                    Finding.Category.CEILING_HEIGHT,
                    Finding.Severity.VIOLATION,
                    f'{room.name} ceiling height ({room.ceiling_height_in}") is below '
                    f'the {minimum}" minimum.',
                    'IRC R305.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Raise {room.name}\'s ceiling to at least {minimum}" '
                    f'(currently {room.ceiling_height_in}").',
                    room=room,
                )
            )
    return findings


def check_door_widths(plan):
    findings = []
    rooms = list(plan.rooms.all())
    primary_doors = [r for r in rooms if r.door_role == Room.DoorRole.PRIMARY_EGRESS]
    secondary_doors = [r for r in rooms if r.door_role == Room.DoorRole.SECONDARY_EGRESS]

    if not primary_doors:
        findings.append(
            _finding(
                Finding.Category.DOOR_WIDTH,
                Finding.Severity.VIOLATION,
                'No primary egress door identified for this dwelling unit.',
                'IRC R311.2 (MA amendment — requires a primary egress door)',
                'On a room\'s checklist entry, set Door Role to "primary egress door" and '
                f'give it a clear width of at least {MIN_PRIMARY_EGRESS_DOOR_WIDTH_IN}".',
            )
        )
    if not secondary_doors:
        findings.append(
            _finding(
                Finding.Category.DOOR_WIDTH,
                Finding.Severity.VIOLATION,
                'No secondary egress door identified for this dwelling unit.',
                'IRC R311.2 (MA amendment — requires a secondary egress door)',
                'On a different room\'s checklist entry, set Door Role to "secondary egress '
                f'door" with a clear width of at least {MIN_SECONDARY_EGRESS_DOOR_WIDTH_IN}" '
                f'and clear height of at least {MIN_SECONDARY_EGRESS_DOOR_HEIGHT_IN}".',
            )
        )

    for room in primary_doors:
        if room.door_width_in is None or room.door_width_in < MIN_PRIMARY_EGRESS_DOOR_WIDTH_IN:
            findings.append(
                _finding(
                    Finding.Category.DOOR_WIDTH,
                    Finding.Severity.VIOLATION,
                    f'{room.name} primary egress door width '
                    f'({room.door_width_in or "not shown"}) is below the '
                    f'{MIN_PRIMARY_EGRESS_DOOR_WIDTH_IN}" minimum clear width.',
                    'IRC R311.2 (MA amendment — primary egress door)',
                    f'Widen the primary egress door in {room.name} to at least '
                    f'{MIN_PRIMARY_EGRESS_DOOR_WIDTH_IN}" clear width.',
                    room=room,
                )
            )
    for room in secondary_doors:
        if room.door_width_in is None or room.door_width_in < MIN_SECONDARY_EGRESS_DOOR_WIDTH_IN:
            findings.append(
                _finding(
                    Finding.Category.DOOR_WIDTH,
                    Finding.Severity.VIOLATION,
                    f'{room.name} secondary egress door width '
                    f'({room.door_width_in or "not shown"}) is below the '
                    f'{MIN_SECONDARY_EGRESS_DOOR_WIDTH_IN}" minimum clear width.',
                    'IRC R311.2 (MA amendment — secondary egress door)',
                    f'Widen the secondary egress door in {room.name} to at least '
                    f'{MIN_SECONDARY_EGRESS_DOOR_WIDTH_IN}" clear width.',
                    room=room,
                )
            )
        if room.door_height_in is None or room.door_height_in < MIN_SECONDARY_EGRESS_DOOR_HEIGHT_IN:
            findings.append(
                _finding(
                    Finding.Category.DOOR_WIDTH,
                    Finding.Severity.VIOLATION,
                    f'{room.name} secondary egress door height '
                    f'({room.door_height_in or "not shown"}) is below the '
                    f'{MIN_SECONDARY_EGRESS_DOOR_HEIGHT_IN}" minimum clear height.',
                    'IRC R311.2 (MA amendment — secondary egress door)',
                    f'Increase the secondary egress door height in {room.name} to at least '
                    f'{MIN_SECONDARY_EGRESS_DOOR_HEIGHT_IN}" clear height.',
                    room=room,
                )
            )
    return findings


def check_egress_windows(plan):
    findings = []
    for room in plan.rooms.all():
        if room.room_type != Room.RoomType.BEDROOM:
            continue
        if not (room.egress_window_width_in and room.egress_window_height_in):
            findings.append(
                _finding(
                    Finding.Category.EGRESS_WINDOW,
                    Finding.Severity.VIOLATION,
                    f'{room.name} has no egress window dimensions shown.',
                    'IRC R310.2 (MA 780 CMR 51 — no MA amendment)',
                    f'Specify an egress window for {room.name}: at least '
                    f'{MIN_EGRESS_CLEAR_WIDTH_IN}" wide, {MIN_EGRESS_CLEAR_HEIGHT_IN}" tall, '
                    f'{MIN_EGRESS_NET_CLEAR_AREA_SQFT} sq ft net clear area, sill height '
                    f'{MAX_EGRESS_SILL_HEIGHT_IN}" or less.',
                    room=room,
                )
            )
            continue
        area = room.egress_window_net_clear_area_sqft
        if area < MIN_EGRESS_NET_CLEAR_AREA_SQFT:
            findings.append(
                _finding(
                    Finding.Category.EGRESS_WINDOW,
                    Finding.Severity.VIOLATION,
                    f'{room.name} egress window may be undersized: {area} sq ft net '
                    f'clear area is below the {MIN_EGRESS_NET_CLEAR_AREA_SQFT} sq ft minimum.',
                    'IRC R310.2.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Increase the egress window size in {room.name} to at least '
                    f'{MIN_EGRESS_NET_CLEAR_AREA_SQFT} sq ft net clear area.',
                    room=room,
                )
            )
        if room.egress_window_height_in < MIN_EGRESS_CLEAR_HEIGHT_IN:
            findings.append(
                _finding(
                    Finding.Category.EGRESS_WINDOW,
                    Finding.Severity.VIOLATION,
                    f'{room.name} egress window clear height ({room.egress_window_height_in}") '
                    f'is below the {MIN_EGRESS_CLEAR_HEIGHT_IN}" minimum.',
                    'IRC R310.2.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Increase the egress window clear height in {room.name} to at least '
                    f'{MIN_EGRESS_CLEAR_HEIGHT_IN}".',
                    room=room,
                )
            )
        if room.egress_window_width_in < MIN_EGRESS_CLEAR_WIDTH_IN:
            findings.append(
                _finding(
                    Finding.Category.EGRESS_WINDOW,
                    Finding.Severity.VIOLATION,
                    f'{room.name} egress window clear width ({room.egress_window_width_in}") '
                    f'is below the {MIN_EGRESS_CLEAR_WIDTH_IN}" minimum.',
                    'IRC R310.2.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Increase the egress window clear width in {room.name} to at least '
                    f'{MIN_EGRESS_CLEAR_WIDTH_IN}".',
                    room=room,
                )
            )
        if (
            room.egress_window_sill_height_in is not None
            and room.egress_window_sill_height_in > MAX_EGRESS_SILL_HEIGHT_IN
        ):
            findings.append(
                _finding(
                    Finding.Category.EGRESS_WINDOW,
                    Finding.Severity.VIOLATION,
                    f'{room.name} egress window sill height ({room.egress_window_sill_height_in}") '
                    f'exceeds the {MAX_EGRESS_SILL_HEIGHT_IN}" maximum.',
                    'IRC R310.2.2 (MA 780 CMR 51 — no MA amendment)',
                    f'Lower the egress window sill height in {room.name} to '
                    f'{MAX_EGRESS_SILL_HEIGHT_IN}" or less above the floor.',
                    room=room,
                )
            )
    return findings


def check_ventilation(plan):
    findings = []
    for room in plan.rooms.all():
        if room.room_type != Room.RoomType.BATHROOM:
            continue
        if room.ventilation == Room.Ventilation.NONE:
            message = f'{room.name} has no ventilation (natural or mechanical) shown.'
        elif room.ventilation == Room.Ventilation.NATURAL:
            message = (
                f'{room.name} shows natural ventilation only — Massachusetts requires '
                f'mechanical exhaust ventilation for bathrooms; a window does not satisfy this.'
            )
        else:
            continue
        findings.append(
            _finding(
                Finding.Category.VENTILATION,
                Finding.Severity.VIOLATION,
                message,
                'IRC R303.3 (MA — natural ventilation is not an accepted substitute)',
                f'Add a mechanical exhaust fan to {room.name}, vented to the exterior.',
                room=room,
            )
        )
    return findings


def check_gfci(plan):
    findings = []
    for room in plan.rooms.all():
        if room.room_type in GFCI_REQUIRED_ROOM_TYPES and not room.has_gfci:
            findings.append(
                _finding(
                    Finding.Category.GFCI,
                    Finding.Severity.VIOLATION,
                    f'Missing GFCI protection in {room.name}.',
                    'NEC 210.8 (MA electrical code is 527 CMR 12.00 / NFPA 70, not IRC Ch. E)',
                    f'Add GFCI protection to receptacles in {room.name}.',
                    room=room,
                )
            )
    return findings


def check_stairs(plan):
    findings = []
    for stair in plan.stairs.all():
        if stair.width_in < MIN_STAIR_WIDTH_IN:
            findings.append(
                _finding(
                    Finding.Category.STAIR,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} width ({stair.width_in}") is below the '
                    f'{MIN_STAIR_WIDTH_IN}" minimum.',
                    'IRC R311.7.1 (MA 780 CMR 51 — no MA amendment for new construction)',
                    f'Widen {stair.label} to at least {MIN_STAIR_WIDTH_IN}".',
                    stair=stair,
                )
            )
        if stair.tread_depth_in < MIN_TREAD_DEPTH_IN:
            findings.append(
                _finding(
                    Finding.Category.STAIR,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} tread depth ({stair.tread_depth_in}") is below the '
                    f'{MIN_TREAD_DEPTH_IN}" minimum.',
                    'IRC R311.7.5.2 (MA new construction; existing-stair alterations allow 9")',
                    f'Increase {stair.label}\'s tread depth to at least {MIN_TREAD_DEPTH_IN}".',
                    stair=stair,
                )
            )
        if stair.riser_height_in > MAX_RISER_HEIGHT_IN:
            findings.append(
                _finding(
                    Finding.Category.STAIR,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} riser height ({stair.riser_height_in}") exceeds the '
                    f'{MAX_RISER_HEIGHT_IN}" maximum.',
                    'IRC R311.7.5.1 (MA new construction; existing-stair alterations allow 8-1/4")',
                    f'Reduce {stair.label}\'s riser height to {MAX_RISER_HEIGHT_IN}" or less '
                    f'(add a riser or lower the total rise).',
                    stair=stair,
                )
            )
        if stair.headroom_in < MIN_HEADROOM_IN:
            findings.append(
                _finding(
                    Finding.Category.STAIR,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} headroom appears below the {MIN_HEADROOM_IN}" minimum '
                    f'requirement.',
                    'IRC R311.7.2 (MA 780 CMR 51 — no MA amendment)',
                    f'Increase headroom on {stair.label} to at least {MIN_HEADROOM_IN}" '
                    f'(adjust the stair layout, floor opening, or framing above).',
                    stair=stair,
                )
            )
    return findings


def check_handrails(plan):
    findings = []
    for stair in plan.stairs.all():
        handrail_required = (
            stair.riser_count is None or stair.riser_count >= MIN_HANDRAIL_REQUIRED_RISER_COUNT
        )
        if handrail_required and not stair.has_handrail:
            if stair.riser_count is None:
                note = 'riser count not shown — assuming a handrail is required'
            else:
                note = f'{stair.riser_count} risers'
            findings.append(
                _finding(
                    Finding.Category.HANDRAIL,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} has no handrail shown ({note}).',
                    'IRC R311.7.8 (required for 4+ risers)',
                    f'Add a handrail to {stair.label}, {MIN_HANDRAIL_HEIGHT_IN}"-'
                    f'{MAX_HANDRAIL_HEIGHT_IN}" above the tread nosing.',
                    stair=stair,
                )
            )
        elif stair.has_handrail and stair.handrail_height_in is not None and not (
            MIN_HANDRAIL_HEIGHT_IN <= stair.handrail_height_in <= MAX_HANDRAIL_HEIGHT_IN
        ):
            findings.append(
                _finding(
                    Finding.Category.HANDRAIL,
                    Finding.Severity.WARNING,
                    f'{stair.label} handrail height ({stair.handrail_height_in}") is outside '
                    f'the {MIN_HANDRAIL_HEIGHT_IN}"-{MAX_HANDRAIL_HEIGHT_IN}" required range.',
                    'IRC R311.7.8.1 (MA 780 CMR 51 — no MA amendment)',
                    f'Adjust {stair.label}\'s handrail height to {MIN_HANDRAIL_HEIGHT_IN}"-'
                    f'{MAX_HANDRAIL_HEIGHT_IN}".',
                    stair=stair,
                )
            )
    return findings


def check_guardrails(plan):
    findings = []
    for stair in plan.stairs.all():
        if not stair.has_guardrail:
            continue
        if (
            stair.guardrail_height_in is not None
            and stair.guardrail_height_in < MIN_GUARDRAIL_HEIGHT_IN
        ):
            findings.append(
                _finding(
                    Finding.Category.GUARDRAIL,
                    Finding.Severity.VIOLATION,
                    f'{stair.label} guardrail height ({stair.guardrail_height_in}") is below '
                    f'the {MIN_GUARDRAIL_HEIGHT_IN}" minimum.',
                    'IRC R312.1.2 (MA 780 CMR 51, one/two-family — no MA amendment)',
                    f'Raise {stair.label}\'s guardrail to at least {MIN_GUARDRAIL_HEIGHT_IN}".',
                    stair=stair,
                )
            )
    return findings


def check_garage_separation(plan):
    findings = []
    garage = getattr(plan, 'garage', None)
    if garage is None or not garage.is_attached:
        return findings
    if not garage.separation_wall_fire_rated:
        findings.append(
            _finding(
                Finding.Category.GARAGE_SEPARATION,
                Finding.Severity.VIOLATION,
                'Garage separation wall is not shown as fire-rated.',
                'IRC R302.6 (MA 780 CMR 51 — R302 has no MA amendments)',
                'Specify a fire-rated garage separation wall/ceiling assembly '
                '(e.g. 1/2" gypsum per Table R302.6).',
            )
        )
    if not garage.door_fire_rated:
        findings.append(
            _finding(
                Finding.Category.GARAGE_SEPARATION,
                Finding.Severity.VIOLATION,
                'Garage door to dwelling is not shown as fire-rated / solid-core.',
                'IRC R302.5.1 (MA 780 CMR 51 — R302 has no MA amendments)',
                'Specify a fire-rated or solid-core (at least 1-3/8" thick) door between '
                'the garage and dwelling.',
            )
        )
    if not garage.door_self_closing:
        findings.append(
            _finding(
                Finding.Category.GARAGE_SEPARATION,
                Finding.Severity.WARNING,
                'Garage door to dwelling is not shown as self-closing.',
                'IRC R302.5.1 (MA 780 CMR 51 — R302 has no MA amendments)',
                'Specify a self-closing device for the garage-to-dwelling door.',
            )
        )
    return findings


def check_insulation(plan):
    schedule = getattr(plan, 'insulation_schedule', None)
    if schedule is None:
        return [
            _finding(
                Finding.Category.INSULATION,
                Finding.Severity.WARNING,
                'No insulation schedule provided for this plan.',
                suggested_fix='Add an insulation schedule with wall, ceiling, and floor R-values.',
            )
        ]
    findings = []
    for field, label in (
        ('wall_rvalue', 'Wall'),
        ('ceiling_rvalue', 'Ceiling'),
        ('floor_rvalue', 'Floor'),
    ):
        if not getattr(schedule, field):
            findings.append(
                _finding(
                    Finding.Category.INSULATION,
                    Finding.Severity.WARNING,
                    f'{label} R-value missing from insulation schedule.',
                    suggested_fix=f'Add the {label.lower()} R-value to the insulation schedule.',
                )
            )
    return findings


CHECKS = [
    check_smoke_co,
    check_ceiling_heights,
    check_door_widths,
    check_egress_windows,
    check_ventilation,
    check_gfci,
    check_stairs,
    check_handrails,
    check_guardrails,
    check_garage_separation,
    check_insulation,
]


def run_all_checks(plan):
    """Run every Stage 1 check against `plan`, replacing its previously
    computed findings, and return the newly created Finding list."""
    plan.findings.all().delete()
    findings = []
    for check in CHECKS:
        findings.extend(check(plan))
    created = Finding.objects.bulk_create(Finding(plan=plan, **f) for f in findings)
    plan.checks_run_at = timezone.now()
    plan.save(update_fields=['checks_run_at'])
    return created
