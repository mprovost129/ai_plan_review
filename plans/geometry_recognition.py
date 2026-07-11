"""Stage 2 geometry recognition: room, door, window, and smoke/CO alarm
symbol boundaries + labels.

Renders one page of the uploaded PDF to an image and sends it to Claude's
vision API in a single call, asking it to identify rooms, doors, windows,
and smoke/CO alarm symbols with approximate bounding boxes. This is an
LLM's visual interpretation of the drawing, NOT precise CAD geometry
extraction — it can miss or mislabel items, or place boundaries only
approximately. Treat results as a rough aid for a human reviewer, not
authoritative geometry. Walls, beams, foundations, and roof framing (the
rest of the concept doc's Stage 2 vision) are not attempted here — nor are
precise dimensions for doors/windows (their `label` is whatever tag/size
text is visibly legible, often empty; there's no attempt to read exact
width/height off the drawing, since that's far less reliable than
identifying that an opening exists).

Multi-sheet residential plan sets rarely put the floor plan on page 1 (it's
usually a cover sheet, followed by a site/foundation plan). Two ways to
pick which page(s) to analyze:

- `recognize_rooms(plan, page_number=N)` — manually chosen page.
- `recognize_all_floor_plan_pages(plan)` — zero-input: finds sheets whose
  title block says "... Floor Plan" via `find_floor_plan_pages` (a free,
  deterministic text search, no extra vision call) and recognizes each one.

Results are merged into `Plan.recognized_rooms` / `Plan.recognized_openings`
/ `Plan.recognized_alarms` per page (re-running a given page replaces only
that page's entries), so a plan with several floor levels can be recognized
one page at a time without losing previously recognized pages.

Each vision call is billed against the configured Anthropic API key — one
call covers rooms, doors, windows, and alarms together (not four separate
calls).

Each recognized door also carries a `guessed_role` — the same vision call's
best-effort guess at whether it's the dwelling's primary egress door
(typically the front door), a secondary egress door, an interior door, or
unknown (see `_DOOR_ITEM_SCHEMA`). `guess_door_role()` maps this to a
`Room.DoorRole` choice for pre-filling the checklist. It is a guess to
confirm or correct via the room's Door Role field, not a determination —
see `plans/views.py`'s `AddAllRecognizedRoomsView` for where it's applied.
"""

import base64
import io
import json
import re

import anthropic
import pdfplumber
import pypdfium2 as pdfium
import truststore
from django.utils import timezone

from .models import Room

# Some local dev environments run outbound HTTPS through a TLS-inspecting
# proxy (e.g. endpoint security software) whose certificate isn't in the
# bundled `certifi` trust store, which breaks the Anthropic SDK's requests
# with a connection error. Using the OS's own trust store instead fixes
# that without disabling certificate verification.
truststore.inject_into_ssl()

_BOUNDING_BOX_SCHEMA = {
    'type': 'object',
    'properties': {
        'x_min': {'type': 'number'},
        'y_min': {'type': 'number'},
        'x_max': {'type': 'number'},
        'y_max': {'type': 'number'},
    },
    'required': ['x_min', 'y_min', 'x_max', 'y_max'],
    'additionalProperties': False,
}

_ROOM_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': {
            'type': 'string',
            'description': 'Room name/label as shown on the drawing, e.g. "Bedroom 3"',
        },
        'bounding_box': _BOUNDING_BOX_SCHEMA,
        'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
    },
    'required': ['label', 'bounding_box', 'confidence'],
    'additionalProperties': False,
}

_OPENING_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': {
            'type': 'string',
            'description': 'Any tag/size text shown next to the opening (e.g. "3068", '
            '"DH3050"), or an empty string if unlabeled — do not guess dimensions.',
        },
        'bounding_box': _BOUNDING_BOX_SCHEMA,
        'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
    },
    'required': ['label', 'bounding_box', 'confidence'],
    'additionalProperties': False,
}

_DOOR_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': _OPENING_ITEM_SCHEMA['properties']['label'],
        'bounding_box': _BOUNDING_BOX_SCHEMA,
        'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
        'guessed_role': {
            'type': 'string',
            'enum': ['primary_egress', 'secondary_egress', 'interior', 'unknown'],
            'description': "Best visual guess at this door's role for Massachusetts's "
            "dual-egress-door requirement. 'primary_egress': the main entrance a visitor "
            "would use — usually the front door facing the street, often with a porch, "
            "stoop, or front walkway leading to it. Guess at most ONE door per sheet as "
            "primary_egress. 'secondary_egress': another exterior door usable for egress "
            "(back door, side door, slider, garage-to-exterior door) elsewhere in the "
            "plan. 'interior': a door between two interior rooms, not an exterior door. "
            "'unknown': can't tell from this view.",
        },
    },
    'required': ['label', 'bounding_box', 'confidence', 'guessed_role'],
    'additionalProperties': False,
}

_ALARM_ITEM_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': {
            'type': 'string',
            'description': 'Any tag text next to the symbol (e.g. "SD", "CO", "SD/CO"), '
            'or an empty string if unlabeled.',
        },
        'bounding_box': _BOUNDING_BOX_SCHEMA,
        'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
        'alarm_type': {
            'type': 'string',
            'enum': ['smoke', 'co', 'combo', 'unknown'],
            'description': "The symbol's type: 'smoke' (smoke alarm only), 'co' (carbon "
            "monoxide alarm only), 'combo' (a combination smoke/CO alarm symbol, often "
            "labeled \"SD/CO\"), or 'unknown' if the symbol type can't be determined from "
            "this view. Do not guess a specific brand/model or a detector type (e.g. "
            "photoelectric vs. ionization) — that's never shown on a floor plan symbol.",
        },
    },
    'required': ['label', 'bounding_box', 'confidence', 'alarm_type'],
    'additionalProperties': False,
}

PAGE_ELEMENTS_SCHEMA = {
    'type': 'object',
    'properties': {
        'rooms': {'type': 'array', 'items': _ROOM_ITEM_SCHEMA},
        'doors': {'type': 'array', 'items': _DOOR_ITEM_SCHEMA},
        'windows': {'type': 'array', 'items': _OPENING_ITEM_SCHEMA},
        'alarms': {'type': 'array', 'items': _ALARM_ITEM_SCHEMA},
    },
    'required': ['rooms', 'doors', 'windows', 'alarms'],
    'additionalProperties': False,
}

PROMPT = (
    'This image is one sheet from a residential construction drawing set. '
    'It may or may not contain a floor plan. Identify:\n'
    '1. Each labeled room (e.g. bedroom, bathroom, kitchen, living room, garage) that you '
    'can visually distinguish.\n'
    '2. Each door opening (an approximate box around the door leaf and/or swing arc).\n'
    '3. Each window opening.\n'
    '4. Each smoke alarm / carbon monoxide alarm symbol (typically a small circle or '
    'labeled dot placed inside a room, often near a bedroom or hallway ceiling location — '
    'not on a wall like a door or window).\n'
    'For rooms, give the room name as shown on the drawing. For doors and windows, give '
    'any tag or size text visibly printed next to the opening, or an empty string if '
    'unlabeled — do not estimate or guess a size. For each door, also guess its egress '
    'role (see schema description) based on visual/architectural cues like a front porch, '
    'walkway, or street-facing position — this is a best-effort guess for a human to '
    'confirm or correct, not a certainty. For each alarm symbol, give its type per the '
    'schema description. For every item, give an approximate bounding box in normalized '
    'coordinates from 0.0 to 1.0, where (0,0) is the top-left corner of the image and '
    '(1,1) is the bottom-right corner. Only include items you can actually see in the '
    'drawing — do not invent anything not visibly present. If this sheet has no floor plan '
    '(e.g. a cover sheet, site plan, or detail sheet), return empty lists for all four.'
)

MODEL = 'claude-opus-4-8'


def render_page_png(pdf_path, page_number):
    with pdfium.PdfDocument(pdf_path) as pdf:
        if not (1 <= page_number <= len(pdf)):
            raise ValueError(f'Page {page_number} does not exist (this PDF has {len(pdf)} pages).')
        bitmap = pdf[page_number - 1].render(scale=2.0)
        image = bitmap.to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        return buffer.getvalue()


def _merge_by_page(existing_items, new_items, page_number):
    other_pages = [item for item in existing_items if item.get('page') != page_number]
    return other_pages + new_items


def recognize_rooms(plan, page_number=1):
    """Recognize rooms, doors, windows, and smoke/CO alarm symbols on page
    `page_number` (1-indexed) of `plan.drawing_file` in a single vision
    call. Merges results into the plan's recognized rooms/openings/alarms
    (replacing any prior results for that same page) and returns the list
    of rooms recognized on this page — the door/window/alarm results are
    persisted alongside and available afterward via
    `plan.recognized_openings` / `plan.recognized_alarms`."""
    if not plan.drawing_file:
        raise ValueError('This plan has no drawing file uploaded.')

    png_bytes = render_page_png(plan.drawing_file.path, page_number)
    image_b64 = base64.standard_b64encode(png_bytes).decode('utf-8')

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        messages=[
            {
                'role': 'user',
                'content': [
                    {
                        'type': 'image',
                        'source': {
                            'type': 'base64',
                            'media_type': 'image/png',
                            'data': image_b64,
                        },
                    },
                    {'type': 'text', 'text': PROMPT},
                ],
            }
        ],
        output_config={'format': {'type': 'json_schema', 'schema': PAGE_ELEMENTS_SCHEMA}},
    )

    text = next(block.text for block in response.content if block.type == 'text')
    data = json.loads(text)

    rooms = data['rooms']
    for room in rooms:
        room['page'] = page_number

    openings = []
    for door in data['doors']:
        openings.append({**door, 'page': page_number, 'element_type': 'door'})
    for window in data['windows']:
        openings.append({**window, 'page': page_number, 'element_type': 'window'})

    alarms = data['alarms']
    for alarm in alarms:
        alarm['page'] = page_number

    plan.recognized_rooms = _merge_by_page(plan.recognized_rooms, rooms, page_number)
    plan.recognized_openings = _merge_by_page(plan.recognized_openings, openings, page_number)
    plan.recognized_alarms = _merge_by_page(plan.recognized_alarms, alarms, page_number)
    plan.rooms_recognized_at = timezone.now()
    plan.save(
        update_fields=[
            'recognized_rooms', 'recognized_openings', 'recognized_alarms', 'rooms_recognized_at',
        ]
    )
    return rooms


FLOOR_PLAN_TITLE_RE = re.compile(r'\bfloor\s+plan\b', re.IGNORECASE)
SCALE_RE = re.compile(r'\bscale\b', re.IGNORECASE)


def find_floor_plan_pages(pdf_path):
    """Return the 1-indexed page numbers whose text contains a title-block
    label like "FIRST FLOOR PLAN - SCALE: 1/4\" = 1'-0"". A free,
    deterministic heuristic (reuses the same text layer as
    drawing_extraction.py) for locating floor-plan sheets in a multi-sheet
    residential plan set without an extra vision call per page.

    Requires "scale" on the same line as "floor plan", not just the phrase
    anywhere on the page — a cover sheet's sheet index (e.g. "A-2 FIRST
    FLOOR PLAN") also contains the phrase but lists the sheet name only,
    with no scale annotation, and would otherwise false-positive. Sheets
    titled "FOUNDATION PLAN", "ROOF PLAN", "SITE PLAN", etc. don't match
    either way."""
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ''
            is_title_line = (
                FLOOR_PLAN_TITLE_RE.search(line) and SCALE_RE.search(line)
                for line in text.splitlines()
            )
            if any(is_title_line):
                pages.append(page_number)
    return pages


def recognize_all_floor_plan_pages(plan):
    """Zero-input variant of `recognize_rooms`: find likely floor-plan
    pages via `find_floor_plan_pages` and run recognition (rooms + doors +
    windows) on each. Returns {page_number: [rooms...]}. Raises ValueError
    if no plan file is attached or no floor-plan-titled sheet is found (in
    the latter case, the caller should fall back to
    `recognize_rooms(plan, page_number=N)` with a manually chosen page)."""
    if not plan.drawing_file:
        raise ValueError('This plan has no drawing file uploaded.')

    pages = find_floor_plan_pages(plan.drawing_file.path)
    if not pages:
        raise ValueError(
            'No sheets titled "... Floor Plan" were found in this drawing. '
            'Use the page number field to recognize a specific sheet manually.'
        )

    return {page_number: recognize_rooms(plan, page_number=page_number) for page_number in pages}


_ROOM_TYPE_KEYWORDS = (
    (Room.RoomType.BEDROOM, ('bedroom', 'bed room', 'master suite', 'nursery')),
    (Room.RoomType.BATHROOM, ('bathroom', 'bath', 'lav', 'powder', 'water closet')),
    (Room.RoomType.KITCHEN, ('kitchen',)),
    (Room.RoomType.GARAGE, ('garage', 'carport')),
    (Room.RoomType.LIVING, ('living', 'great room', 'family room', 'den', 'dining')),
)


def guess_room_type(label):
    """Best-effort guess of a Room.RoomType from a recognized room's label
    text (e.g. "Bedroom 3" -> bedroom). Falls back to OTHER when nothing
    matches — a rough heuristic to save re-typing, not authoritative."""
    lowered = label.lower()
    for room_type, keywords in _ROOM_TYPE_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return room_type
    return Room.RoomType.OTHER


_DOOR_ROLE_MAP = {
    'primary_egress': Room.DoorRole.PRIMARY_EGRESS,
    'secondary_egress': Room.DoorRole.SECONDARY_EGRESS,
}


def guess_door_role(guessed_role):
    """Map a recognized door's AI-guessed `guessed_role`
    ('primary_egress'/'secondary_egress'/'interior'/'unknown', or missing
    on older recognized data) to a Room.DoorRole choice. 'interior',
    'unknown', and anything unrecognized map to Room.DoorRole.NOT_EGRESS
    (blank) — this is a visual guess for a human to confirm or correct via
    the room's Door Role field, not a determination."""
    return _DOOR_ROLE_MAP.get(guessed_role, Room.DoorRole.NOT_EGRESS)


GUESSED_DOOR_ROLE_DISPLAY = {
    'primary_egress': 'Primary egress?',
    'secondary_egress': 'Secondary egress?',
    'interior': 'Interior',
    'unknown': 'Unknown',
}
