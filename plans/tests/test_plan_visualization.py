import io
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from plans.models import Finding, Plan, Project, Room
from plans.plan_visualization import (
    COLOR_CLEAN,
    COLOR_UNLINKED,
    COLOR_VIOLATION,
    COLOR_WARNING,
    _room_status_color,
    render_annotated_page,
)
from users.models import User


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    plan = Plan.objects.create(project=project, label='Rev A')
    plan.recognized_rooms = [
        {
            'label': 'Bedroom 3',
            'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.4, 'y_max': 0.4},
            'confidence': 'high',
            'page': 3,
        }
    ]
    plan.save(update_fields=['recognized_rooms'])
    return plan


@pytest.mark.django_db
def test_room_status_color_unlinked(plan):
    assert _room_status_color(plan, 'Bedroom 3') == COLOR_UNLINKED


@pytest.mark.django_db
def test_room_status_color_violation(plan):
    room = Room.objects.create(
        plan=plan, name='Bedroom 3', room_type=Room.RoomType.BEDROOM, ceiling_height_in=70
    )
    Finding.objects.create(
        plan=plan, room=room, category=Finding.Category.CEILING_HEIGHT,
        severity=Finding.Severity.VIOLATION, message='too low',
    )

    assert _room_status_color(plan, 'Bedroom 3') == COLOR_VIOLATION


@pytest.mark.django_db
def test_room_status_color_warning(plan):
    room = Room.objects.create(
        plan=plan, name='Bedroom 3', room_type=Room.RoomType.BEDROOM, ceiling_height_in=96
    )
    Finding.objects.create(
        plan=plan, room=room, category=Finding.Category.DOOR_WIDTH,
        severity=Finding.Severity.WARNING, message='narrow door',
    )

    assert _room_status_color(plan, 'Bedroom 3') == COLOR_WARNING


@pytest.mark.django_db
def test_room_status_color_clean(plan):
    Room.objects.create(
        plan=plan, name='Bedroom 3', room_type=Room.RoomType.BEDROOM, ceiling_height_in=96
    )

    assert _room_status_color(plan, 'Bedroom 3') == COLOR_CLEAN


@pytest.mark.django_db
def test_room_status_color_is_case_insensitive(plan):
    Room.objects.create(
        plan=plan, name='bedroom 3', room_type=Room.RoomType.BEDROOM, ceiling_height_in=96
    )

    assert _room_status_color(plan, 'BEDROOM 3') == COLOR_CLEAN


@pytest.mark.django_db
def test_render_annotated_page_requires_a_file(plan):
    with pytest.raises(ValueError):
        render_annotated_page(plan, 3)


@pytest.mark.django_db
@patch('plans.plan_visualization.render_page_png')
def test_render_annotated_page_draws_boxes(mock_render, plan):
    base_image = Image.new('RGB', (200, 200), color='white')
    buffer = io.BytesIO()
    base_image.save(buffer, format='PNG')
    mock_render.return_value = buffer.getvalue()

    plan.drawing_file.save('test.pdf', SimpleUploadedFile('test.pdf', b'%PDF-1.4 fake'), save=True)

    result = render_annotated_page(plan, 3)

    mock_render.assert_called_once_with(plan.drawing_file.path, 3)
    image = Image.open(io.BytesIO(result))
    assert image.size == (200, 200)
    # The drawn bounding box/label should mean the image is no longer
    # uniformly white, without pinning down exact outline pixel positions.
    assert image.tobytes() != base_image.tobytes()


@pytest.mark.django_db
@patch('plans.plan_visualization.render_page_png')
def test_render_annotated_page_draws_doors_and_windows(mock_render, plan):
    base_image = Image.new('RGB', (200, 200), color='white')
    buffer = io.BytesIO()
    base_image.save(buffer, format='PNG')
    mock_render.return_value = buffer.getvalue()

    plan.drawing_file.save('test.pdf', SimpleUploadedFile('test.pdf', b'%PDF-1.4 fake'), save=True)
    plan.recognized_rooms = []
    plan.recognized_openings = [
        {
            'label': '3068', 'element_type': 'door', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.05, 'y_min': 0.05, 'x_max': 0.15, 'y_max': 0.1},
        },
        {
            'label': '', 'element_type': 'window', 'confidence': 'medium', 'page': 3,
            'bounding_box': {'x_min': 0.6, 'y_min': 0.6, 'x_max': 0.8, 'y_max': 0.65},
        },
    ]
    plan.save(update_fields=['recognized_rooms', 'recognized_openings'])

    result = render_annotated_page(plan, 3)

    image = Image.open(io.BytesIO(result))
    assert image.tobytes() != base_image.tobytes()
