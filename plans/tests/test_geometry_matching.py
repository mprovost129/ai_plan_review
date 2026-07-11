from plans.geometry_matching import match_alarms_to_room, match_openings_to_room


def _box(x_min, y_min, x_max, y_max):
    return {'x_min': x_min, 'y_min': y_min, 'x_max': x_max, 'y_max': y_max}


def test_match_openings_to_room_finds_overlapping_door_and_window():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Bedroom 1'}
    door = {
        'page': 3, 'element_type': 'door', 'label': '3068',
        'bounding_box': _box(0.08, 0.2, 0.15, 0.25),
    }
    window = {
        'page': 3, 'element_type': 'window', 'label': 'DH3050',
        'bounding_box': _box(0.4, 0.08, 0.48, 0.12),
    }
    unrelated = {
        'page': 3, 'element_type': 'door', 'label': '2668',
        'bounding_box': _box(0.7, 0.7, 0.8, 0.8),
    }

    matched_door, matched_window = match_openings_to_room(room, [door, window, unrelated])

    assert matched_door == door
    assert matched_window == window


def test_match_openings_to_room_ignores_other_pages():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Kitchen'}
    door_on_other_page = {
        'page': 4, 'element_type': 'door', 'label': '3068',
        'bounding_box': _box(0.1, 0.1, 0.2, 0.2),
    }

    matched_door, matched_window = match_openings_to_room(room, [door_on_other_page])

    assert matched_door is None
    assert matched_window is None


def test_match_openings_to_room_no_overlap_returns_none():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Kitchen'}
    far_door = {
        'page': 3, 'element_type': 'door', 'label': '3068',
        'bounding_box': _box(0.9, 0.9, 0.95, 0.95),
    }

    matched_door, matched_window = match_openings_to_room(room, [far_door])

    assert matched_door is None


def test_match_openings_to_room_picks_first_match_of_each_type():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Kitchen'}
    first_door = {
        'page': 3, 'element_type': 'door', 'label': '3068',
        'bounding_box': _box(0.1, 0.1, 0.2, 0.2),
    }
    second_door = {
        'page': 3, 'element_type': 'door', 'label': '2668',
        'bounding_box': _box(0.2, 0.2, 0.3, 0.3),
    }

    matched_door, _ = match_openings_to_room(room, [first_door, second_door])

    assert matched_door == first_door


def test_match_alarms_to_room_finds_alarm_inside_bounding_box():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Bedroom 1'}
    alarm = {
        'page': 3, 'alarm_type': 'smoke', 'label': 'SD',
        'bounding_box': _box(0.25, 0.25, 0.28, 0.28),
    }
    unrelated = {
        'page': 3, 'alarm_type': 'co', 'label': 'CO',
        'bounding_box': _box(0.8, 0.8, 0.83, 0.83),
    }

    matched = match_alarms_to_room(room, [alarm, unrelated])

    assert matched == [alarm]


def test_match_alarms_to_room_ignores_other_pages():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Bedroom 1'}
    alarm_on_other_page = {
        'page': 4, 'alarm_type': 'smoke', 'label': 'SD',
        'bounding_box': _box(0.2, 0.2, 0.25, 0.25),
    }

    assert match_alarms_to_room(room, [alarm_on_other_page]) == []


def test_match_alarms_to_room_requires_center_containment_not_just_overlap():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Bedroom 1'}
    # Center at (0.51, 0.3) — just outside the room's right edge, even
    # though the box straddles the boundary a little.
    straddling_alarm = {
        'page': 3, 'alarm_type': 'smoke', 'label': 'SD',
        'bounding_box': _box(0.49, 0.28, 0.53, 0.32),
    }

    assert match_alarms_to_room(room, [straddling_alarm]) == []


def test_match_alarms_to_room_returns_multiple_matches():
    room = {'page': 3, 'bounding_box': _box(0.1, 0.1, 0.5, 0.5), 'label': 'Bedroom 1'}
    smoke = {
        'page': 3, 'alarm_type': 'smoke', 'label': 'SD',
        'bounding_box': _box(0.2, 0.2, 0.23, 0.23),
    }
    co = {
        'page': 3, 'alarm_type': 'co', 'label': 'CO',
        'bounding_box': _box(0.3, 0.3, 0.33, 0.33),
    }

    matched = match_alarms_to_room(room, [smoke, co])

    assert matched == [smoke, co]
