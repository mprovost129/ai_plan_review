import pytest

from plans.models import Finding, Garage, InsulationSchedule, Plan, Project, Room, Stair
from plans.rules import run_all_checks
from users.models import User


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    return Plan.objects.create(project=project, label='Rev A')


def _category_set(findings):
    return {f.category for f in findings}


@pytest.mark.django_db
def test_clean_plan_has_no_findings(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 1',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=96,
        ventilation=Room.Ventilation.NATURAL,
        has_gfci=True,
        has_smoke_detector=True,
        smoke_detector_type=Room.SmokeDetectorType.PHOTOELECTRIC,
        has_co_alarm=True,
        egress_window_width_in=24,
        egress_window_height_in=36,
        egress_window_sill_height_in=30,
    )
    Room.objects.create(
        plan=plan,
        name='Bathroom',
        room_type=Room.RoomType.BATHROOM,
        ceiling_height_in=80,
        ventilation=Room.Ventilation.MECHANICAL,
        has_gfci=True,
    )
    Room.objects.create(
        plan=plan,
        name='Entry',
        room_type=Room.RoomType.OTHER,
        ceiling_height_in=84,
        door_role=Room.DoorRole.PRIMARY_EGRESS,
        door_width_in=36,
    )
    Room.objects.create(
        plan=plan,
        name='Mudroom',
        room_type=Room.RoomType.OTHER,
        ceiling_height_in=84,
        door_role=Room.DoorRole.SECONDARY_EGRESS,
        door_width_in=30,
        door_height_in=80,
    )
    Stair.objects.create(
        plan=plan,
        label='Main stair',
        width_in=36,
        tread_depth_in=10,
        riser_height_in=7.5,
        riser_count=12,
        headroom_in=80,
        has_handrail=True,
        handrail_height_in=36,
        has_guardrail=True,
        guardrail_height_in=36,
    )
    Garage.objects.create(
        plan=plan,
        is_attached=True,
        separation_wall_fire_rated=True,
        door_fire_rated=True,
        door_self_closing=True,
    )
    InsulationSchedule.objects.create(
        plan=plan, climate_zone='5A', wall_rvalue='R-20', ceiling_rvalue='R-49', floor_rvalue='R-30'
    )

    findings = run_all_checks(plan)

    assert findings == []
    assert Finding.objects.filter(plan=plan).count() == 0


@pytest.mark.django_db
def test_missing_smoke_and_co_detectors(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 3',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=96,
        has_smoke_detector=False,
        has_co_alarm=False,
    )

    findings = run_all_checks(plan)

    messages = [f.message for f in findings]
    assert any('smoke detector' in m and 'Bedroom 3' in m for m in messages)
    assert any('carbon monoxide' in m for m in messages)


@pytest.mark.django_db
def test_undersized_egress_window_flagged(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 2',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=96,
        has_smoke_detector=True,
        has_co_alarm=True,
        egress_window_width_in=18,
        egress_window_height_in=20,
        egress_window_sill_height_in=30,
    )

    findings = run_all_checks(plan)

    assert Finding.Category.EGRESS_WINDOW in _category_set(findings)
    assert any('undersized' in f.message for f in findings)


@pytest.mark.django_db
def test_low_ceiling_flagged(plan):
    Room.objects.create(
        plan=plan,
        name='Living Room',
        room_type=Room.RoomType.LIVING,
        ceiling_height_in=78,
    )

    findings = run_all_checks(plan)

    assert Finding.Category.CEILING_HEIGHT in _category_set(findings)
    ceiling_finding = next(f for f in findings if f.category == Finding.Category.CEILING_HEIGHT)
    assert ceiling_finding.suggested_fix == 'Raise Living Room\'s ceiling to at least 84" (currently 78").'


@pytest.mark.django_db
def test_null_ceiling_height_is_info_not_violation(plan):
    Room.objects.create(
        plan=plan, name='Living Room', room_type=Room.RoomType.LIVING, ceiling_height_in=None
    )

    findings = run_all_checks(plan)

    ceiling_findings = [f for f in findings if f.category == Finding.Category.CEILING_HEIGHT]
    assert len(ceiling_findings) == 1
    assert ceiling_findings[0].severity == Finding.Severity.INFO
    assert 'not yet entered' in ceiling_findings[0].message
    assert ceiling_findings[0].suggested_fix


@pytest.mark.django_db
def test_null_ceiling_height_skipped_for_non_habitable_room_types(plan):
    Room.objects.create(
        plan=plan, name='Garage', room_type=Room.RoomType.GARAGE, ceiling_height_in=None
    )

    findings = run_all_checks(plan)

    assert Finding.Category.CEILING_HEIGHT not in _category_set(findings)


@pytest.mark.django_db
def test_stair_geometry_violations(plan):
    Stair.objects.create(
        plan=plan,
        label='Basement stair',
        width_in=30,
        tread_depth_in=9,
        riser_height_in=8.25,
        headroom_in=76,
        has_handrail=False,
    )

    findings = run_all_checks(plan)
    categories = [f.category for f in findings]

    assert categories.count(Finding.Category.STAIR) == 4  # width, tread, riser, headroom
    assert Finding.Category.HANDRAIL in categories
    assert any('headroom appears below' in f.message for f in findings)


@pytest.mark.django_db
def test_missing_egress_doors_flagged(plan):
    findings = run_all_checks(plan)

    messages = [f.message for f in findings]
    assert any('No primary egress door' in m for m in messages)
    assert any('No secondary egress door' in m for m in messages)


@pytest.mark.django_db
def test_undersized_secondary_egress_door_flagged(plan):
    Room.objects.create(
        plan=plan,
        name='Entry',
        room_type=Room.RoomType.OTHER,
        ceiling_height_in=84,
        door_role=Room.DoorRole.PRIMARY_EGRESS,
        door_width_in=36,
    )
    Room.objects.create(
        plan=plan,
        name='Mudroom',
        room_type=Room.RoomType.OTHER,
        ceiling_height_in=84,
        door_role=Room.DoorRole.SECONDARY_EGRESS,
        door_width_in=24,
        door_height_in=72,
    )

    findings = run_all_checks(plan)
    messages = [f.message for f in findings]

    assert any('secondary egress door width' in m for m in messages)
    assert any('secondary egress door height' in m for m in messages)
    assert not any('No primary egress door' in m or 'No secondary egress door' in m for m in messages)


@pytest.mark.django_db
def test_handrail_not_required_below_four_risers(plan):
    Stair.objects.create(
        plan=plan,
        label='Deck steps',
        width_in=36,
        tread_depth_in=10,
        riser_height_in=7,
        riser_count=3,
        headroom_in=80,
        has_handrail=False,
    )

    findings = run_all_checks(plan)

    assert Finding.Category.HANDRAIL not in _category_set(findings)


@pytest.mark.django_db
def test_handrail_required_when_riser_count_unknown(plan):
    Stair.objects.create(
        plan=plan,
        label='Basement stair',
        width_in=36,
        tread_depth_in=10,
        riser_height_in=7,
        headroom_in=80,
        has_handrail=False,
    )

    findings = run_all_checks(plan)

    assert Finding.Category.HANDRAIL in _category_set(findings)


@pytest.mark.django_db
def test_smoke_detector_not_photoelectric_is_warned(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 2',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=96,
        has_smoke_detector=True,
        smoke_detector_type=Room.SmokeDetectorType.IONIZATION,
        has_co_alarm=True,
    )

    findings = run_all_checks(plan)

    matches = [
        f for f in findings if f.category == Finding.Category.SMOKE_CO and 'photoelectric' in f.message
    ]
    assert len(matches) == 1
    assert matches[0].severity == Finding.Severity.WARNING


@pytest.mark.django_db
def test_bathroom_with_natural_ventilation_is_flagged(plan):
    Room.objects.create(
        plan=plan,
        name='Hall Bath',
        room_type=Room.RoomType.BATHROOM,
        ceiling_height_in=80,
        ventilation=Room.Ventilation.NATURAL,
    )

    findings = run_all_checks(plan)

    assert any(
        f.category == Finding.Category.VENTILATION and f.severity == Finding.Severity.VIOLATION
        for f in findings
    )
    assert any('mechanical exhaust ventilation' in f.message for f in findings)


@pytest.mark.django_db
def test_bathroom_with_mechanical_ventilation_is_not_flagged(plan):
    Room.objects.create(
        plan=plan,
        name='Hall Bath',
        room_type=Room.RoomType.BATHROOM,
        ceiling_height_in=80,
        ventilation=Room.Ventilation.MECHANICAL,
    )

    findings = run_all_checks(plan)

    assert Finding.Category.VENTILATION not in _category_set(findings)


@pytest.mark.django_db
def test_missing_gfci_in_garage_room(plan):
    Room.objects.create(
        plan=plan,
        name='Garage',
        room_type=Room.RoomType.GARAGE,
        ceiling_height_in=96,
        has_gfci=False,
    )

    findings = run_all_checks(plan)

    assert any(f.category == Finding.Category.GFCI and 'Garage' in f.message for f in findings)


@pytest.mark.django_db
def test_garage_separation_violations(plan):
    Garage.objects.create(
        plan=plan,
        is_attached=True,
        separation_wall_fire_rated=False,
        door_fire_rated=False,
        door_self_closing=False,
    )

    findings = run_all_checks(plan)

    assert [f.category for f in findings].count(Finding.Category.GARAGE_SEPARATION) == 3


@pytest.mark.django_db
def test_detached_garage_skips_separation_checks(plan):
    Garage.objects.create(plan=plan, is_attached=False)

    findings = run_all_checks(plan)

    assert Finding.Category.GARAGE_SEPARATION not in _category_set(findings)


@pytest.mark.django_db
def test_missing_insulation_schedule_flagged(plan):
    findings = run_all_checks(plan)

    assert any(f.category == Finding.Category.INSULATION for f in findings)


@pytest.mark.django_db
def test_every_finding_has_a_suggested_fix(plan):
    """Regression guard: every check function must pass a non-empty
    suggested_fix — easy to forget when adding a new finding call site."""
    Room.objects.create(
        plan=plan, name='Bedroom 1', room_type=Room.RoomType.BEDROOM, ceiling_height_in=70
    )
    Room.objects.create(
        plan=plan,
        name='Bedroom 2',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=96,
        has_smoke_detector=True,
        smoke_detector_type=Room.SmokeDetectorType.IONIZATION,
        has_co_alarm=True,
        egress_window_width_in=18,
        egress_window_height_in=20,
        egress_window_sill_height_in=50,
    )
    Room.objects.create(
        plan=plan,
        name='Hall Bath',
        room_type=Room.RoomType.BATHROOM,
        ceiling_height_in=80,
        ventilation=Room.Ventilation.NATURAL,
    )
    Room.objects.create(
        plan=plan, name='Garage', room_type=Room.RoomType.GARAGE, ceiling_height_in=96, has_gfci=False
    )
    Room.objects.create(
        plan=plan,
        name='Mudroom',
        room_type=Room.RoomType.OTHER,
        ceiling_height_in=84,
        door_role=Room.DoorRole.SECONDARY_EGRESS,
        door_width_in=20,
        door_height_in=70,
    )
    Stair.objects.create(
        plan=plan,
        label='Basement stair',
        width_in=30,
        tread_depth_in=9,
        riser_height_in=8.25,
        headroom_in=76,
        has_handrail=True,
        handrail_height_in=30,
        has_guardrail=True,
        guardrail_height_in=30,
    )
    Garage.objects.create(
        plan=plan,
        is_attached=True,
        separation_wall_fire_rated=False,
        door_fire_rated=False,
        door_self_closing=False,
    )

    findings = run_all_checks(plan)

    assert len(findings) > 15  # sanity check that this scenario is actually comprehensive
    missing_fix = [f for f in findings if not f.suggested_fix.strip()]
    assert missing_fix == [], f'{len(missing_fix)} finding(s) with no suggested_fix: {missing_fix}'


@pytest.mark.django_db
def test_run_all_checks_replaces_previous_findings(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 1',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=70,
    )

    first_run = run_all_checks(plan)
    assert Finding.objects.filter(plan=plan).count() == len(first_run)

    second_run = run_all_checks(plan)
    assert Finding.objects.filter(plan=plan).count() == len(second_run)
