"""Stage 2 drawing ingestion, first slice: PDF-only text/table extraction.

This does NOT recognize walls, doors, rooms, or any other drawing geometry —
it only pulls out whatever text and tabular data is already embedded in the
PDF (e.g. room labels, dimension callouts, door/window schedules), so a human
can read it alongside the Stage 1 checklist. Scanned/rasterized PDFs with no
embedded text will yield little or nothing; that needs OCR, which is out of
scope for this slice.
"""

import pdfplumber
from django.utils import timezone


def extract_drawing_text(plan):
    """Extract text and tables from `plan.drawing_file`, persist them onto
    the plan, and return {'text': str, 'tables': list}."""
    if not plan.drawing_file:
        raise ValueError('This plan has no drawing file uploaded.')

    page_texts = []
    tables = []
    with pdfplumber.open(plan.drawing_file.path) as pdf:
        for page in pdf.pages:
            page_texts.append(page.extract_text() or '')
            tables.extend(page.extract_tables())

    plan.extracted_text = '\n\n'.join(page_texts).strip()
    plan.extracted_tables = tables
    plan.text_extracted_at = timezone.now()
    plan.save(update_fields=['extracted_text', 'extracted_tables', 'text_extracted_at'])

    return {'text': plan.extracted_text, 'tables': tables}
