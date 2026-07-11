"""Stage 2 geometry recognition, first slice: room boundaries + labels only.

Renders one page of the uploaded PDF to an image and sends it to Claude's
vision API, asking it to identify room labels and approximate bounding
boxes. This is an LLM's visual interpretation of the drawing, NOT precise
CAD geometry extraction — it can miss rooms, mislabel them, or place
boundaries only approximately. Treat results as a rough aid for a human
reviewer, not authoritative geometry. Walls, doors, windows, stairs, beams,
foundations, and roof framing (the rest of the concept doc's Stage 2 vision)
are not attempted here.

Multi-sheet residential plan sets rarely put the floor plan on page 1 (it's
usually a cover sheet, followed by a site/foundation plan). Two ways to
pick which page(s) to analyze:

- `recognize_rooms(plan, page_number=N)` — manually chosen page.
- `recognize_all_floor_plan_pages(plan)` — zero-input: finds sheets whose
  title block says "... Floor Plan" via `find_floor_plan_pages` (a free,
  deterministic text search, no extra vision call) and recognizes each one.

Results are merged into `Plan.recognized_rooms` per page (re-running a
given page replaces only that page's entries), so a plan with several
floor levels can be recognized one page at a time without losing
previously recognized pages.

Each vision call is billed against the configured Anthropic API key.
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

ROOM_RECOGNITION_SCHEMA = {
    'type': 'object',
    'properties': {
        'rooms': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'label': {
                        'type': 'string',
                        'description': 'Room name/label as shown on the drawing, e.g. "Bedroom 3"',
                    },
                    'bounding_box': {
                        'type': 'object',
                        'properties': {
                            'x_min': {'type': 'number'},
                            'y_min': {'type': 'number'},
                            'x_max': {'type': 'number'},
                            'y_max': {'type': 'number'},
                        },
                        'required': ['x_min', 'y_min', 'x_max', 'y_max'],
                        'additionalProperties': False,
                    },
                    'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
                },
                'required': ['label', 'bounding_box', 'confidence'],
                'additionalProperties': False,
            },
        }
    },
    'required': ['rooms'],
    'additionalProperties': False,
}

PROMPT = (
    'This image is one sheet from a residential construction drawing set. '
    'It may or may not contain a floor plan. Identify each labeled room '
    '(e.g. bedroom, bathroom, kitchen, living room, garage) that you can '
    'visually distinguish. For each room, give its label as shown on the '
    'drawing and an approximate bounding box in normalized coordinates '
    'from 0.0 to 1.0, where (0,0) is the top-left corner of the image and '
    '(1,1) is the bottom-right corner. Only include rooms you can actually '
    'identify in the drawing — do not guess or invent rooms that are not '
    'visibly present. If this sheet has no floor plan (e.g. a cover sheet, '
    'site plan, or detail sheet), return an empty list.'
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


def recognize_rooms(plan, page_number=1):
    """Recognize room boundaries/labels on page `page_number` (1-indexed) of
    `plan.drawing_file`, merge them into the plan's recognized rooms
    (replacing any prior results for that same page), and return the list
    of rooms recognized on this page."""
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
        output_config={'format': {'type': 'json_schema', 'schema': ROOM_RECOGNITION_SCHEMA}},
    )

    text = next(block.text for block in response.content if block.type == 'text')
    rooms = json.loads(text)['rooms']
    for room in rooms:
        room['page'] = page_number

    other_pages = [r for r in plan.recognized_rooms if r.get('page') != page_number]
    plan.recognized_rooms = other_pages + rooms
    plan.rooms_recognized_at = timezone.now()
    plan.save(update_fields=['recognized_rooms', 'rooms_recognized_at'])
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
    pages via `find_floor_plan_pages` and run recognition on each. Returns
    {page_number: [rooms...]}. Raises ValueError if no plan file is
    attached or no floor-plan-titled sheet is found (in the latter case,
    the caller should fall back to `recognize_rooms(plan, page_number=N)`
    with a manually chosen page)."""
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
