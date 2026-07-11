"""Stage 4 first slice: visual findings overlay.

Renders one page of the drawing with a bounding box drawn around each room
recognized on that page (plans/geometry_recognition.py), color-coded by
whether that room has been linked to a Stage 1 checklist Room and what
findings (if any) that Room has. This is the concept doc's "Explain
Findings — highlight issues directly on the plan" idea, built from data the
app already produces — no new AI call.

Matching a recognized room to a checklist Room is done by exact
(case-insensitive) name match, since recognized rooms aren't stored with a
foreign key to a Room (the "+ Add as Room" bridge sets the Room's name to
the recognized label, but a designer can rename either side afterward,
which would break the match). Only rooms recognized by Stage 2 get a box —
this does not attempt to outline walls or unrecognized spaces.

Recognized doors and windows (`Plan.recognized_openings`) are also drawn,
in a fixed color by type (not finding-status-based — openings aren't linked
to a checklist entry the way rooms are) with a thinner outline than rooms,
so the two element kinds are visually distinct at a glance.
"""

import io

from PIL import Image, ImageDraw

from .geometry_recognition import render_page_png
from .models import Finding, Room

COLOR_VIOLATION = (220, 53, 69)  # Bootstrap "danger"
COLOR_WARNING = (255, 193, 7)  # Bootstrap "warning"
COLOR_CLEAN = (25, 135, 84)  # Bootstrap "success"
COLOR_UNLINKED = (108, 117, 125)  # Bootstrap "secondary"
COLOR_DOOR = (13, 110, 253)  # Bootstrap "primary"
COLOR_WINDOW = (13, 202, 240)  # Bootstrap "info"

ROOM_BOX_WIDTH = 4
OPENING_BOX_WIDTH = 2


def _room_status_color(plan, label):
    """Status color for a recognized room's label: red/yellow/green if it
    matches a checklist Room with violation/warning/no findings, or gray
    if no checklist Room has that name yet."""
    room = Room.objects.filter(plan=plan, name__iexact=label).first()
    if room is None:
        return COLOR_UNLINKED

    findings = Finding.objects.filter(room=room)
    if findings.filter(severity=Finding.Severity.VIOLATION).exists():
        return COLOR_VIOLATION
    if findings.filter(severity=Finding.Severity.WARNING).exists():
        return COLOR_WARNING
    return COLOR_CLEAN


def render_annotated_page(plan, page_number):
    """Render `page_number` of `plan.drawing_file` with a color-coded
    bounding box for each room recognized on that page, plus thinner boxes
    for recognized doors/windows. Returns PNG bytes."""
    if not plan.drawing_file:
        raise ValueError('This plan has no drawing file uploaded.')

    png_bytes = render_page_png(plan.drawing_file.path, page_number)
    image = Image.open(io.BytesIO(png_bytes)).convert('RGB')
    draw = ImageDraw.Draw(image)
    width, height = image.size

    rooms_on_page = [r for r in plan.recognized_rooms if r.get('page') == page_number]
    for room in rooms_on_page:
        box = room['bounding_box']
        x_min, y_min = box['x_min'] * width, box['y_min'] * height
        x_max, y_max = box['x_max'] * width, box['y_max'] * height
        color = _room_status_color(plan, room['label'])
        draw.rectangle([x_min, y_min, x_max, y_max], outline=color, width=ROOM_BOX_WIDTH)
        draw.text((x_min + ROOM_BOX_WIDTH, max(y_min - 14, 0)), room['label'], fill=color)

    openings_on_page = [o for o in plan.recognized_openings if o.get('page') == page_number]
    for opening in openings_on_page:
        box = opening['bounding_box']
        x_min, y_min = box['x_min'] * width, box['y_min'] * height
        x_max, y_max = box['x_max'] * width, box['y_max'] * height
        color = COLOR_DOOR if opening.get('element_type') == 'door' else COLOR_WINDOW
        draw.rectangle([x_min, y_min, x_max, y_max], outline=color, width=OPENING_BOX_WIDTH)
        if opening.get('label'):
            draw.text((x_min + OPENING_BOX_WIDTH, max(y_min - 12, 0)), opening['label'], fill=color)

    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()
