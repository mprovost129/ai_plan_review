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
