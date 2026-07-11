import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from plans.drawing_extraction import extract_drawing_text
from plans.models import Plan, Project
from users.models import User

# A hand-built, minimal single-page PDF with one line of extractable text.
# pdfminer.six's fallback parser tolerates the missing xref table, so this
# doesn't need to be byte-perfect.
MINIMAL_PDF_TEMPLATE = b"""%%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 300 300] /Contents 5 0 R >>
endobj
4 0 obj
<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>
endobj
5 0 obj
<< /Length %(length)d >>
stream
BT /F1 12 Tf 10 200 Td (%(text)s) Tj ET
endstream
endobj
trailer
<< /Size 6 /Root 1 0 R >>
%%%%EOF
"""


def _build_pdf(text):
    stream = f'BT /F1 12 Tf 10 200 Td ({text}) Tj ET'.encode()
    return MINIMAL_PDF_TEMPLATE % {b'length': len(stream), b'text': text.encode()}


@pytest.fixture
def plan(db):
    owner = User.objects.create_user(email='designer@example.com', password='pw')
    project = Project.objects.create(owner=owner, name='123 Main St')
    return Plan.objects.create(project=project, label='Rev A')


@pytest.mark.django_db
def test_extract_drawing_text_requires_a_file(plan):
    with pytest.raises(ValueError):
        extract_drawing_text(plan)


@pytest.mark.django_db
def test_extract_drawing_text_pulls_text_and_persists_it(plan):
    pdf_bytes = _build_pdf('Bedroom 3 smoke detector missing')
    plan.drawing_file.save('test.pdf', SimpleUploadedFile('test.pdf', pdf_bytes), save=True)

    result = extract_drawing_text(plan)

    assert 'Bedroom 3 smoke detector missing' in result['text']
    assert isinstance(result['tables'], list)

    plan.refresh_from_db()
    assert 'Bedroom 3 smoke detector missing' in plan.extracted_text
    assert plan.extracted_tables == []
    assert plan.text_extracted_at is not None
