"""Associates a recognized door/window/alarm with the recognized room it
most likely belongs to, using only the bounding boxes Stage 2 already
produced (plans/geometry_recognition.py) — no new AI call, no wall/
adjacency data.

A door or window drawn on a room's wall will normally overlap that room's
bounding box at least a little (the opening symbol straddles the wall
line), so a simple rectangle-overlap test is a reasonable, cheap proxy for
"this opening belongs to this room." It is not authoritative: a room with
multiple doors/windows on the same page will just get the first
(list-order) match of each type, and a doorway shared between two rooms
could overlap both — this is a best-effort hint for pre-filling the
checklist, not a claim about which opening is "the" room's door/window.

A smoke/CO alarm symbol, by contrast, is normally drawn well inside a
room (a ceiling-mounted dot, not something straddling a wall), so alarm
matching uses point containment — the alarm's center falls inside the
room's bounding box — rather than edge overlap.
"""


def _boxes_overlap(box_a, box_b):
    return (
        box_a['x_min'] < box_b['x_max']
        and box_a['x_max'] > box_b['x_min']
        and box_a['y_min'] < box_b['y_max']
        and box_a['y_max'] > box_b['y_min']
    )


def _box_center(box):
    return (box['x_min'] + box['x_max']) / 2, (box['y_min'] + box['y_max']) / 2


def _box_contains_point(box, point):
    x, y = point
    return box['x_min'] <= x <= box['x_max'] and box['y_min'] <= y <= box['y_max']


def match_openings_to_room(room, openings):
    """Given a recognized room dict (with 'page' and 'bounding_box') and
    the plan's full list of recognized openings, return the first
    overlapping door and first overlapping window on the same page, as
    (door_opening_or_None, window_opening_or_None)."""
    door = None
    window = None
    for opening in openings:
        if opening.get('page') != room.get('page'):
            continue
        if not _boxes_overlap(room['bounding_box'], opening['bounding_box']):
            continue
        if opening.get('element_type') == 'door' and door is None:
            door = opening
        elif opening.get('element_type') == 'window' and window is None:
            window = opening
    return door, window


def match_alarms_to_room(room, alarms):
    """Given a recognized room dict and the plan's full list of recognized
    alarm symbols, return every alarm on the same page whose center point
    falls inside the room's bounding box (see module docstring for why
    containment, not overlap, is used here)."""
    return [
        alarm
        for alarm in alarms
        if alarm.get('page') == room.get('page')
        and _box_contains_point(room['bounding_box'], _box_center(alarm['bounding_box']))
    ]
