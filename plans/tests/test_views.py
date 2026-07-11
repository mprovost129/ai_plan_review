import io
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from plans.models import Plan, Project, Room
from users.models import User


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    return Plan.objects.create(project=project, label='Rev A')


@pytest.fixture
def client_logged_in(client, plan):
    client.force_login(plan.project.owner)
    return client


@pytest.mark.django_db
def test_room_create_prefills_from_recognized_room(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Bedroom 3', 'room_type': 'bedroom'})

    assert response.status_code == 200
    form = response.context['form']
    assert form.initial['name'] == 'Bedroom 3'
    assert form.initial['room_type'] == 'bedroom'


@pytest.mark.django_db
def test_room_create_ignores_invalid_room_type(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Mystery Room', 'room_type': 'not-a-real-type'})

    form = response.context['form']
    assert form.initial['name'] == 'Mystery Room'
    assert 'room_type' not in form.initial


@pytest.mark.django_db
def test_room_create_prefills_matched_door_and_window_dims(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(
        url,
        {
            'label': 'Bedroom 3', 'room_type': 'bedroom',
            'door_width_in': '36', 'door_height_in': '80',
            'egress_window_width_in': '36', 'egress_window_height_in': '60',
        },
    )

    form = response.context['form']
    assert form.initial['door_width_in'] == 36
    assert form.initial['door_height_in'] == 80
    assert form.initial['egress_window_width_in'] == 36
    assert form.initial['egress_window_height_in'] == 60


@pytest.mark.django_db
def test_room_create_ignores_non_numeric_dims(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Bedroom 3', 'door_width_in': 'not-a-number'})

    assert 'door_width_in' not in response.context['form'].initial


@pytest.mark.django_db
def test_room_create_prefills_guessed_door_role(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Entry', 'door_role': Room.DoorRole.PRIMARY_EGRESS})

    assert response.context['form'].initial['door_role'] == Room.DoorRole.PRIMARY_EGRESS


@pytest.mark.django_db
def test_room_create_prefills_alarm_flags(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Bedroom 3', 'has_smoke_detector': '1', 'has_co_alarm': '1'})

    assert response.context['form'].initial['has_smoke_detector'] is True
    assert response.context['form'].initial['has_co_alarm'] is True


@pytest.mark.django_db
def test_room_create_without_alarm_params_leaves_them_unset(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Bedroom 3'})

    assert 'has_smoke_detector' not in response.context['form'].initial
    assert 'has_co_alarm' not in response.context['form'].initial


@pytest.mark.django_db
def test_room_create_ignores_invalid_door_role(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url, {'label': 'Entry', 'door_role': 'not-a-real-role'})

    assert 'door_role' not in response.context['form'].initial


@pytest.mark.django_db
def test_room_create_without_prefill_params_works_as_before(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.get(url)

    assert response.status_code == 200
    assert 'name' not in response.context['form'].initial


@pytest.mark.django_db
def test_room_create_post_still_creates_room(client_logged_in, plan):
    url = reverse('plans:room-create', kwargs={'plan_pk': plan.pk})

    response = client_logged_in.post(
        url,
        {
            'name': 'Bedroom 3',
            'room_type': Room.RoomType.BEDROOM,
            'ceiling_height_in': 96,
            'ventilation': Room.Ventilation.NONE,
        },
    )

    assert response.status_code == 302
    room = Room.objects.get(plan=plan)
    assert room.name == 'Bedroom 3'
    assert room.room_type == Room.RoomType.BEDROOM


@pytest.mark.django_db
@patch('plans.plan_visualization.render_page_png')
def test_annotated_image_view_returns_png(mock_render, client_logged_in, plan):
    base_image = Image.new('RGB', (100, 100), color='white')
    buffer = io.BytesIO()
    base_image.save(buffer, format='PNG')
    mock_render.return_value = buffer.getvalue()

    plan.drawing_file.save('test.pdf', SimpleUploadedFile('test.pdf', b'%PDF-1.4 fake'), save=True)
    plan.recognized_rooms = [
        {
            'label': 'Kitchen',
            'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.5, 'y_max': 0.5},
            'confidence': 'high',
            'page': 1,
        }
    ]
    plan.save(update_fields=['recognized_rooms'])

    url = reverse('plans:plan-annotated-image', kwargs={'pk': plan.pk})
    response = client_logged_in.get(url, {'page': 1})

    assert response.status_code == 200
    assert response['Content-Type'] == 'image/png'
    Image.open(io.BytesIO(response.content))  # doesn't raise


@pytest.mark.django_db
def test_annotated_image_view_without_file_returns_400(client_logged_in, plan):
    url = reverse('plans:plan-annotated-image', kwargs={'pk': plan.pk})

    response = client_logged_in.get(url, {'page': 1})

    assert response.status_code == 400


@pytest.mark.django_db
def test_annotated_image_view_requires_login(client, plan):
    url = reverse('plans:plan-annotated-image', kwargs={'pk': plan.pk})

    response = client.get(url, {'page': 1})

    assert response.status_code == 302


@pytest.mark.django_db
def test_add_all_recognized_rooms_creates_rooms_with_matched_dims(client_logged_in, plan):
    plan.recognized_rooms = [
        {
            'label': 'Bedroom 3', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.5, 'y_max': 0.5},
        },
        {
            'label': 'Kitchen', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.6, 'y_min': 0.6, 'x_max': 0.9, 'y_max': 0.9},
        },
    ]
    plan.recognized_openings = [
        {
            'label': '3068', 'element_type': 'door', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.08, 'y_min': 0.2, 'x_max': 0.15, 'y_max': 0.25},
            'guessed_role': 'primary_egress',
        },
        {
            'label': 'DH3050', 'element_type': 'window', 'confidence': 'medium', 'page': 3,
            'bounding_box': {'x_min': 0.4, 'y_min': 0.08, 'x_max': 0.48, 'y_max': 0.12},
        },
        {
            'label': '2668', 'element_type': 'door', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.65, 'y_min': 0.6, 'x_max': 0.7, 'y_max': 0.65},
            'guessed_role': 'interior',
        },
    ]
    plan.recognized_alarms = [
        {
            'label': 'SD', 'alarm_type': 'smoke', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.2, 'y_min': 0.2, 'x_max': 0.23, 'y_max': 0.23},
        },
    ]
    plan.save(update_fields=['recognized_rooms', 'recognized_openings', 'recognized_alarms'])
    url = reverse('plans:plan-add-all-recognized-rooms', kwargs={'pk': plan.pk})

    response = client_logged_in.post(url)

    assert response.status_code == 302
    assert plan.rooms.count() == 2
    bedroom = plan.rooms.get(name='Bedroom 3')
    assert bedroom.room_type == Room.RoomType.BEDROOM
    assert bedroom.ceiling_height_in is None
    assert bedroom.door_width_in == 36
    assert bedroom.door_height_in == 80
    assert bedroom.door_role == Room.DoorRole.PRIMARY_EGRESS
    assert bedroom.egress_window_width_in == 36
    assert bedroom.egress_window_height_in == 60
    assert bedroom.has_smoke_detector is True
    assert bedroom.has_co_alarm is False
    kitchen = plan.rooms.get(name='Kitchen')
    assert kitchen.room_type == Room.RoomType.KITCHEN
    assert kitchen.door_width_in == 30
    assert kitchen.door_height_in == 80
    assert kitchen.door_role == Room.DoorRole.NOT_EGRESS
    assert kitchen.egress_window_width_in is None
    assert kitchen.has_smoke_detector is False


@pytest.mark.django_db
def test_add_all_recognized_rooms_sets_co_alarm_from_combo_symbol(client_logged_in, plan):
    plan.recognized_rooms = [
        {
            'label': 'Hallway', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.5, 'y_max': 0.5},
        },
    ]
    plan.recognized_alarms = [
        {
            'label': 'SD/CO', 'alarm_type': 'combo', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.2, 'y_min': 0.2, 'x_max': 0.23, 'y_max': 0.23},
        },
    ]
    plan.save(update_fields=['recognized_rooms', 'recognized_alarms'])
    url = reverse('plans:plan-add-all-recognized-rooms', kwargs={'pk': plan.pk})

    client_logged_in.post(url)

    hallway = plan.rooms.get(name='Hallway')
    assert hallway.has_smoke_detector is True
    assert hallway.has_co_alarm is True


@pytest.mark.django_db
def test_add_all_recognized_rooms_skips_existing_rooms_by_name(client_logged_in, plan):
    Room.objects.create(plan=plan, name='Kitchen', room_type=Room.RoomType.KITCHEN, ceiling_height_in=96)
    plan.recognized_rooms = [
        {
            'label': 'kitchen', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.6, 'y_min': 0.6, 'x_max': 0.9, 'y_max': 0.9},
        },
        {
            'label': 'Bedroom 1', 'confidence': 'high', 'page': 3,
            'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.5, 'y_max': 0.5},
        },
    ]
    plan.save(update_fields=['recognized_rooms'])
    url = reverse('plans:plan-add-all-recognized-rooms', kwargs={'pk': plan.pk})

    client_logged_in.post(url)

    assert plan.rooms.count() == 2
    assert plan.rooms.filter(name='Kitchen').count() == 1
