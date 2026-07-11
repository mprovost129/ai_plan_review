from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse


class Project(models.Model):
    """A house/address being designed. Holds one or more Plan revisions."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='projects'
    )
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('plans:project-detail', kwargs={'pk': self.pk})


class Plan(models.Model):
    """One revision of a project's plan set, and the checklist data the
    rule checker runs against (see plans/rules.py)."""

    class Jurisdiction(models.TextChoices):
        MASSACHUSETTS = 'MA', 'Massachusetts (780 CMR 51, 10th ed. — IRC 2021 + MA amendments)'

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='plans')
    label = models.CharField(max_length=100, help_text='e.g. "Rev A", "Permit Set"')
    jurisdiction = models.CharField(
        max_length=2, choices=Jurisdiction.choices, default=Jurisdiction.MASSACHUSETTS
    )
    created_at = models.DateTimeField(auto_now_add=True)

    # Stage 2 — drawing ingestion (PDF only for now). Extraction pulls raw
    # text/tables out of the PDF for a human to read alongside the Stage 1
    # checklist; it does not parse or auto-fill anything yet.
    drawing_file = models.FileField(
        upload_to='plan_drawings/%Y/%m/',
        blank=True,
        validators=[FileExtensionValidator(allowed_extensions=['pdf'])],
    )
    extracted_text = models.TextField(blank=True)
    extracted_tables = models.JSONField(default=list, blank=True)
    text_extracted_at = models.DateTimeField(null=True, blank=True)

    # Stage 2 — geometry recognition: room, door, window, and smoke/CO alarm
    # symbol bounding boxes + labels, via a single Claude vision API call
    # per page (see plans/geometry_recognition.py). This is an LLM's visual
    # interpretation, not precise CAD geometry — treat it as a rough aid,
    # not authoritative. recognized_openings holds both doors and windows,
    # distinguished by each entry's "element_type" key. recognized_alarms
    # holds smoke/CO alarm symbols, each carrying an "alarm_type" key
    # ('smoke'/'co'/'combo'/'unknown'). rooms_recognized_at covers all
    # three fields — they're always populated together, one API call.
    recognized_rooms = models.JSONField(default=list, blank=True)
    recognized_openings = models.JSONField(default=list, blank=True)
    recognized_alarms = models.JSONField(default=list, blank=True)
    rooms_recognized_at = models.DateTimeField(null=True, blank=True)

    # Set by rules.run_all_checks() — distinguishes "never checked" from
    # "checked and clean" when there are zero findings.
    checks_run_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.project.name} — {self.label}'

    def get_absolute_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.pk})

    @property
    def violation_count(self):
        return self.findings.filter(severity=Finding.Severity.VIOLATION).count()

    @property
    def warning_count(self):
        return self.findings.filter(severity=Finding.Severity.WARNING).count()

    @property
    def health_status(self):
        """One of 'not_checked', 'violations', 'warnings', 'clean' — a rough,
        qualitative signal (the concept doc's "Plan Health"), not a precise
        compliance score."""
        if self.checks_run_at is None:
            return 'not_checked'
        if self.violation_count:
            return 'violations'
        if self.warning_count:
            return 'warnings'
        return 'clean'

    # Concept doc's Designer Dashboard: Finding categories grouped into the
    # 4 headline areas. Accessibility has no Stage 1 checks yet — it's kept
    # as an explicit group so the dashboard can say "not checked yet" rather
    # than silently omitting it, matching this project's pattern of naming
    # known gaps instead of implying coverage that doesn't exist.
    DASHBOARD_GROUPS = {
        'Structure': ('stair', 'guardrail', 'handrail'),
        'Code': (
            'smoke_co', 'ceiling_height', 'door_width', 'egress_window',
            'ventilation', 'garage_separation', 'gfci',
        ),
        'Energy': ('insulation',),
        'Accessibility': (),
    }

    @property
    def dashboard_status(self):
        """Per-group ({'Structure', 'Code', 'Energy', 'Accessibility'})
        rollup of findings, for the concept doc's Designer Dashboard. Each
        entry's 'status' is one of 'not_applicable' (no Stage 1 rules exist
        for that group yet), 'not_checked' (rules exist but haven't been
        run), or 'violations'/'warnings'/'clean' (same severity-priority
        logic as health_status, scoped to that group's categories)."""
        result = {}
        for group_name, categories in self.DASHBOARD_GROUPS.items():
            if not categories:
                result[group_name] = {
                    'status': 'not_applicable', 'violation_count': 0, 'warning_count': 0,
                }
                continue
            if self.checks_run_at is None:
                result[group_name] = {
                    'status': 'not_checked', 'violation_count': 0, 'warning_count': 0,
                }
                continue
            findings = self.findings.filter(category__in=categories)
            violation_count = findings.filter(severity=Finding.Severity.VIOLATION).count()
            warning_count = findings.filter(severity=Finding.Severity.WARNING).count()
            if violation_count:
                status = 'violations'
            elif warning_count:
                status = 'warnings'
            else:
                status = 'clean'
            result[group_name] = {
                'status': status,
                'violation_count': violation_count,
                'warning_count': warning_count,
            }
        return result


class Room(models.Model):
    """A single room/space entry on a plan, and the checklist fields the
    rule engine needs for that space."""

    class RoomType(models.TextChoices):
        BEDROOM = 'bedroom', 'Bedroom'
        BATHROOM = 'bathroom', 'Bathroom'
        KITCHEN = 'kitchen', 'Kitchen'
        LIVING = 'living', 'Living / habitable space'
        GARAGE = 'garage', 'Garage'
        OTHER = 'other', 'Other'

    class Ventilation(models.TextChoices):
        NATURAL = 'natural', 'Natural (operable window)'
        MECHANICAL = 'mechanical', 'Mechanical (fan)'
        NONE = 'none', 'None shown'

    class DoorRole(models.TextChoices):
        NOT_EGRESS = '', 'Not an egress door'
        PRIMARY_EGRESS = 'primary_egress', "Dwelling's primary egress door"
        SECONDARY_EGRESS = 'secondary_egress', "Dwelling's secondary egress door"

    class SmokeDetectorType(models.TextChoices):
        UNSPECIFIED = '', 'Not specified'
        PHOTOELECTRIC = 'photoelectric', 'Photoelectric'
        IONIZATION = 'ionization', 'Ionization'

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='rooms')
    name = models.CharField(max_length=100, help_text='e.g. "Bedroom 3"')
    room_type = models.CharField(max_length=20, choices=RoomType.choices)
    ceiling_height_in = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text='Clear ceiling height, in inches. Blank means not yet determined — a 2D '
        'floor plan has no vertical dimension, so this can\'t be auto-filled from Stage 2 '
        'recognition and needs a section/elevation drawing or a site measurement.',
    )
    door_width_in = models.PositiveIntegerField(
        null=True, blank=True, help_text='Clear door width, in inches'
    )
    door_height_in = models.PositiveIntegerField(
        null=True, blank=True, help_text='Clear door height, in inches'
    )
    door_role = models.CharField(
        max_length=20,
        choices=DoorRole.choices,
        blank=True,
        default=DoorRole.NOT_EGRESS,
        help_text="Massachusetts requires a dwelling unit to have both a primary and "
        "a secondary egress door — tag whichever room's door serves that role.",
    )
    ventilation = models.CharField(
        max_length=20, choices=Ventilation.choices, default=Ventilation.NONE
    )
    has_gfci = models.BooleanField(
        default=False, help_text='GFCI protection shown for receptacles in this room'
    )

    # Egress window — only meaningful for bedrooms, left blank otherwise.
    egress_window_width_in = models.PositiveIntegerField(null=True, blank=True)
    egress_window_height_in = models.PositiveIntegerField(null=True, blank=True)
    egress_window_sill_height_in = models.PositiveIntegerField(null=True, blank=True)

    # Alarms
    has_smoke_detector = models.BooleanField(default=False)
    smoke_detector_type = models.CharField(
        max_length=20,
        choices=SmokeDetectorType.choices,
        blank=True,
        default=SmokeDetectorType.UNSPECIFIED,
        help_text='Massachusetts requires photoelectric-type smoke alarms.',
    )
    has_co_alarm = models.BooleanField(default=False)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def egress_window_net_clear_area_sqft(self):
        if self.egress_window_width_in and self.egress_window_height_in:
            return round(
                (self.egress_window_width_in * self.egress_window_height_in) / 144, 2
            )
        return None


class Stair(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='stairs')
    label = models.CharField(max_length=100, help_text='e.g. "Main stair"')
    width_in = models.PositiveIntegerField()
    tread_depth_in = models.DecimalField(max_digits=4, decimal_places=2)
    riser_height_in = models.DecimalField(max_digits=4, decimal_places=2)
    riser_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text='Number of risers in this flight. IRC only requires a handrail '
        'where a flight has 4 or more risers.',
    )
    headroom_in = models.PositiveIntegerField()
    has_handrail = models.BooleanField(default=False)
    handrail_height_in = models.PositiveIntegerField(null=True, blank=True)
    has_guardrail = models.BooleanField(default=False)
    guardrail_height_in = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['label']

    def __str__(self):
        return self.label


class Garage(models.Model):
    """Attached-garage separation details. At most one per plan."""

    plan = models.OneToOneField(Plan, on_delete=models.CASCADE, related_name='garage')
    is_attached = models.BooleanField(default=True)
    separation_wall_fire_rated = models.BooleanField(default=False)
    door_fire_rated = models.BooleanField(default=False)
    door_self_closing = models.BooleanField(default=False)

    def __str__(self):
        return f'Garage — {self.plan}'


class InsulationSchedule(models.Model):
    """Insulation R-values called out on the plan. At most one per plan."""

    plan = models.OneToOneField(
        Plan, on_delete=models.CASCADE, related_name='insulation_schedule'
    )
    climate_zone = models.CharField(max_length=10, blank=True)
    wall_rvalue = models.CharField(max_length=20, blank=True)
    ceiling_rvalue = models.CharField(max_length=20, blank=True)
    floor_rvalue = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f'Insulation schedule — {self.plan}'


class Finding(models.Model):
    """One issue raised by the rule engine (or, in later stages, by
    drawing-derived checks) against a plan."""

    class Category(models.TextChoices):
        SMOKE_CO = 'smoke_co', 'Smoke/CO alarms'
        STAIR = 'stair', 'Stair geometry'
        CEILING_HEIGHT = 'ceiling_height', 'Ceiling height'
        DOOR_WIDTH = 'door_width', 'Door width'
        EGRESS_WINDOW = 'egress_window', 'Egress window'
        GUARDRAIL = 'guardrail', 'Guardrail'
        HANDRAIL = 'handrail', 'Handrail'
        VENTILATION = 'ventilation', 'Ventilation'
        GARAGE_SEPARATION = 'garage_separation', 'Garage separation'
        INSULATION = 'insulation', 'Insulation schedule'
        GFCI = 'gfci', 'GFCI protection'

    class Severity(models.TextChoices):
        INFO = 'info', 'Info'
        WARNING = 'warning', 'Warning'
        VIOLATION = 'violation', 'Violation'

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='findings')
    room = models.ForeignKey(
        Room, on_delete=models.CASCADE, null=True, blank=True, related_name='findings'
    )
    stair = models.ForeignKey(
        Stair, on_delete=models.CASCADE, null=True, blank=True, related_name='findings'
    )
    category = models.CharField(max_length=30, choices=Category.choices)
    severity = models.CharField(max_length=10, choices=Severity.choices)
    message = models.CharField(max_length=500)
    code_reference = models.CharField(
        max_length=100,
        blank=True,
        help_text='Code section this finding is based on, with a note on whether it '
        "matches base IRC or is a Massachusetts amendment — see plans/rules.py's "
        'module docstring for the full verification writeup.',
    )
    suggested_fix = models.CharField(
        max_length=500,
        blank=True,
        help_text='A practical, mechanical suggestion for resolving this finding — '
        'restates the specific numbers already computed by the rule check. Not a '
        'substitute for a designer\'s judgment about the best way to fix it.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['plan', 'category']

    def __str__(self):
        return self.message
