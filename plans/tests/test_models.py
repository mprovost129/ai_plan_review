import pytest

from plans.models import Garage, InsulationSchedule, Plan, Project, Room, Stair
from plans.rules import run_all_checks
from users.models import User


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    return Plan.objects.create(project=project, label='Rev A')


@pytest.mark.django_db
def test_health_status_not_checked_before_checks_run(plan):
    assert plan.health_status == 'not_checked'


@pytest.mark.django_db
def test_health_status_violations(plan):
    Room.objects.create(
        plan=plan,
        name='Bedroom 1',
        room_type=Room.RoomType.BEDROOM,
        ceiling_height_in=70,
    )

    run_all_checks(plan)
    plan.refresh_from_db()

    assert plan.health_status == 'violations'
    assert plan.violation_count > 0


@pytest.mark.django_db
def test_health_status_warnings_only(plan):
    Garage.objects.create(
        plan=plan,
        is_attached=True,
        separation_wall_fire_rated=True,
        door_fire_rated=True,
        door_self_closing=False,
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
    InsulationSchedule.objects.create(
        plan=plan, climate_zone='5A', wall_rvalue='R-20', ceiling_rvalue='R-49', floor_rvalue='R-30'
    )

    run_all_checks(plan)
    plan.refresh_from_db()

    assert plan.violation_count == 0
    assert plan.warning_count > 0
    assert plan.health_status == 'warnings'


@pytest.mark.django_db
def test_health_status_clean_when_fully_compliant(plan):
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

    run_all_checks(plan)
    plan.refresh_from_db()

    assert plan.health_status == 'clean'
    assert plan.violation_count == 0
    assert plan.warning_count == 0


@pytest.mark.django_db
def test_dashboard_status_not_checked_before_checks_run(plan):
    dashboard = plan.dashboard_status

    assert dashboard['Structure']['status'] == 'not_checked'
    assert dashboard['Code']['status'] == 'not_checked'
    assert dashboard['Energy']['status'] == 'not_checked'


@pytest.mark.django_db
def test_dashboard_status_accessibility_is_not_applicable(plan):
    run_all_checks(plan)
    plan.refresh_from_db()

    assert plan.dashboard_status['Accessibility'] == {
        'status': 'not_applicable', 'violation_count': 0, 'warning_count': 0,
    }


@pytest.mark.django_db
def test_dashboard_status_groups_findings_by_category(plan):
    # Ceiling height (Code) violation, no Structure findings.
    Room.objects.create(
        plan=plan, name='Bedroom 1', room_type=Room.RoomType.BEDROOM, ceiling_height_in=70
    )
    Stair.objects.create(
        plan=plan, label='Main stair', width_in=36, tread_depth_in=10,
        riser_height_in=7.5, riser_count=12, headroom_in=80,
        has_handrail=True, handrail_height_in=36,
        has_guardrail=True, guardrail_height_in=36,
    )

    run_all_checks(plan)
    plan.refresh_from_db()
    dashboard = plan.dashboard_status

    assert dashboard['Code']['status'] == 'violations'
    assert dashboard['Code']['violation_count'] > 0
    assert dashboard['Structure']['status'] == 'clean'
