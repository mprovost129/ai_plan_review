import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from plans.geometry_recognition import (
    find_floor_plan_pages,
    guess_door_role,
    guess_room_type,
    recognize_all_floor_plan_pages,
    recognize_rooms,
)
from plans.models import Plan, Project, Room
from users.models import User


@pytest.mark.parametrize(
    'label,expected',
    [
        ('Bedroom 3', Room.RoomType.BEDROOM),
        ('Primary Bedroom', Room.RoomType.BEDROOM),
        ('Lav', Room.RoomType.BATHROOM),
        ('Powder Room', Room.RoomType.BATHROOM),
        ('Kitchen', Room.RoomType.KITCHEN),
        ('Two Car Garage', Room.RoomType.GARAGE),
        ('Great Room', Room.RoomType.LIVING),
        ('Dining Room', Room.RoomType.LIVING),
        ('Covered Portico', Room.RoomType.OTHER),
        ('Foyer Open', Room.RoomType.OTHER),
    ],
)
def test_guess_room_type(label, expected):
    assert guess_room_type(label) == expected


@pytest.mark.parametrize(
    'guessed_role,expected',
    [
        ('primary_egress', Room.DoorRole.PRIMARY_EGRESS),
        ('secondary_egress', Room.DoorRole.SECONDARY_EGRESS),
        ('interior', Room.DoorRole.NOT_EGRESS),
        ('unknown', Room.DoorRole.NOT_EGRESS),
        (None, Room.DoorRole.NOT_EGRESS),
        ('', Room.DoorRole.NOT_EGRESS),
    ],
)
def test_guess_door_role(guessed_role, expected):
    assert guess_door_role(guessed_role) == expected


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    plan = Plan.objects.create(project=project, label='Rev A')
    plan.drawing_file.save('test.pdf', SimpleUploadedFile('test.pdf', b'%PDF-1.4 fake'), save=True)
    return plan


def _fake_response(rooms, doors=None, windows=None, alarms=None):
    payload = json.dumps(
        {'rooms': rooms, 'doors': doors or [], 'windows': windows or [], 'alarms': alarms or []}
    )
    return SimpleNamespace(content=[SimpleNamespace(type='text', text=payload)])


@pytest.mark.django_db
def test_recognize_rooms_requires_a_file(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    plan = Plan.objects.create(project=project, label='Rev A')

    with pytest.raises(ValueError):
        recognize_rooms(plan)


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_parses_and_persists(mock_anthropic_cls, mock_render, plan):
    bedroom = {
        'label': 'Bedroom 3',
        'bounding_box': {'x_min': 0.1, 'y_min': 0.2, 'x_max': 0.3, 'y_max': 0.4},
        'confidence': 'high',
    }
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response([bedroom])
    mock_anthropic_cls.return_value = mock_client

    result = recognize_rooms(plan, page_number=3)

    assert result == [{**bedroom, 'page': 3}]
    mock_render.assert_called_once_with(plan.drawing_file.path, 3)
    mock_client.messages.create.assert_called_once()

    plan.refresh_from_db()
    assert plan.recognized_rooms == [{**bedroom, 'page': 3}]
    assert plan.rooms_recognized_at is not None


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_merges_by_page(mock_anthropic_cls, mock_render, plan):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client

    mock_client.messages.create.return_value = _fake_response(
        [{'label': 'Kitchen', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'}]
    )
    recognize_rooms(plan, page_number=3)

    mock_client.messages.create.return_value = _fake_response(
        [{'label': 'Bedroom 1', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'}]
    )
    recognize_rooms(plan, page_number=4)

    # Re-run page 3 with a different result — should replace only page 3's entries.
    mock_client.messages.create.return_value = _fake_response(
        [{'label': 'Kitchen (revised)', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'medium'}]
    )
    recognize_rooms(plan, page_number=3)

    plan.refresh_from_db()
    labels_by_page = {(r['page'], r['label']) for r in plan.recognized_rooms}
    assert labels_by_page == {(3, 'Kitchen (revised)'), (4, 'Bedroom 1')}


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_also_persists_doors_and_windows(mock_anthropic_cls, mock_render, plan):
    door = {
        'label': '3068',
        'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.15, 'y_max': 0.2},
        'confidence': 'high',
    }
    window = {
        'label': '',
        'bounding_box': {'x_min': 0.5, 'y_min': 0.05, 'x_max': 0.6, 'y_max': 0.08},
        'confidence': 'medium',
    }
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response([], doors=[door], windows=[window])
    mock_anthropic_cls.return_value = mock_client

    recognize_rooms(plan, page_number=3)

    plan.refresh_from_db()
    assert plan.recognized_openings == [
        {**door, 'page': 3, 'element_type': 'door'},
        {**window, 'page': 3, 'element_type': 'window'},
    ]


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_persists_door_guessed_role(mock_anthropic_cls, mock_render, plan):
    door = {
        'label': '3068',
        'bounding_box': {'x_min': 0.1, 'y_min': 0.1, 'x_max': 0.15, 'y_max': 0.2},
        'confidence': 'high',
        'guessed_role': 'primary_egress',
    }
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response([], doors=[door])
    mock_anthropic_cls.return_value = mock_client

    recognize_rooms(plan, page_number=3)

    plan.refresh_from_db()
    assert plan.recognized_openings[0]['guessed_role'] == 'primary_egress'


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_also_persists_alarms(mock_anthropic_cls, mock_render, plan):
    alarm = {
        'label': 'SD',
        'bounding_box': {'x_min': 0.2, 'y_min': 0.2, 'x_max': 0.23, 'y_max': 0.23},
        'confidence': 'high',
        'alarm_type': 'smoke',
    }
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response([], alarms=[alarm])
    mock_anthropic_cls.return_value = mock_client

    recognize_rooms(plan, page_number=3)

    plan.refresh_from_db()
    assert plan.recognized_alarms == [{**alarm, 'page': 3}]


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_merges_alarms_by_page(mock_anthropic_cls, mock_render, plan):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client

    page3_alarm = {
        'label': 'SD', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1},
        'confidence': 'high', 'alarm_type': 'smoke',
    }
    page4_alarm = {
        'label': 'CO', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1},
        'confidence': 'high', 'alarm_type': 'co',
    }
    mock_client.messages.create.return_value = _fake_response([], alarms=[page3_alarm])
    recognize_rooms(plan, page_number=3)
    mock_client.messages.create.return_value = _fake_response([], alarms=[page4_alarm])
    recognize_rooms(plan, page_number=4)

    plan.refresh_from_db()
    by_page = {(a['page'], a['alarm_type']) for a in plan.recognized_alarms}
    assert by_page == {(3, 'smoke'), (4, 'co')}


@pytest.mark.django_db
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_rooms_merges_openings_by_page(mock_anthropic_cls, mock_render, plan):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client

    page3_door = {
        'label': 'A', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'
    }
    page4_window = {
        'label': 'B', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'
    }
    mock_client.messages.create.return_value = _fake_response([], doors=[page3_door])
    recognize_rooms(plan, page_number=3)
    mock_client.messages.create.return_value = _fake_response([], windows=[page4_window])
    recognize_rooms(plan, page_number=4)

    plan.refresh_from_db()
    by_page = {(o['page'], o['element_type'], o['label']) for o in plan.recognized_openings}
    assert by_page == {(3, 'door', 'A'), (4, 'window', 'B')}


def _mock_pages(*texts):
    return [MagicMock(extract_text=lambda t=text: t) for text in texts]


@patch('plans.geometry_recognition.pdfplumber.open')
def test_find_floor_plan_pages(mock_pdfplumber_open):
    mock_pdf = MagicMock()
    mock_pdf.pages = _mock_pages(
        # Cover sheet with a sheet index listing floor plan sheets by name
        # only (no scale) — must NOT match, or every plan set's cover
        # sheet would trigger a wasted vision call on itself.
        'COVER SHEET\nSHEET INDEX\nA-2 FIRST FLOOR PLAN\nA-3 SECOND FLOOR PLAN',
        'FOUNDATION PLAN - SCALE 1/4" = 1\'-0"',
        'FIRST FLOOR PLAN - SCALE 1/4" = 1\'-0"',
        'SECOND FLOOR PLAN - SCALE 1/4" = 1\'-0"',
        'ROOF PLAN',
    )
    mock_pdfplumber_open.return_value.__enter__.return_value = mock_pdf

    assert find_floor_plan_pages('fake/path.pdf') == [3, 4]


@pytest.mark.django_db
def test_recognize_all_floor_plan_pages_requires_a_file(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    plan = Plan.objects.create(project=project, label='Rev A')

    with pytest.raises(ValueError):
        recognize_all_floor_plan_pages(plan)


@pytest.mark.django_db
@patch('plans.geometry_recognition.find_floor_plan_pages', return_value=[])
def test_recognize_all_floor_plan_pages_raises_when_none_found(mock_find, plan):
    with pytest.raises(ValueError, match='No sheets titled'):
        recognize_all_floor_plan_pages(plan)


@pytest.mark.django_db
@patch('plans.geometry_recognition.find_floor_plan_pages', return_value=[3, 4])
@patch('plans.geometry_recognition.render_page_png', return_value=b'fake-png-bytes')
@patch('plans.geometry_recognition.anthropic.Anthropic')
def test_recognize_all_floor_plan_pages_recognizes_each_page(
    mock_anthropic_cls, mock_render, mock_find, plan
):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.side_effect = [
        _fake_response(
            [{'label': 'Kitchen', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'}]
        ),
        _fake_response(
            [{'label': 'Bedroom 1', 'bounding_box': {'x_min': 0, 'y_min': 0, 'x_max': 1, 'y_max': 1}, 'confidence': 'high'}]
        ),
    ]

    results = recognize_all_floor_plan_pages(plan)

    assert set(results.keys()) == {3, 4}
    assert results[3][0]['label'] == 'Kitchen'
    assert results[4][0]['label'] == 'Bedroom 1'
    assert mock_render.call_count == 2

    plan.refresh_from_db()
    labels_by_page = {(r['page'], r['label']) for r in plan.recognized_rooms}
    assert labels_by_page == {(3, 'Kitchen'), (4, 'Bedroom 1')}
