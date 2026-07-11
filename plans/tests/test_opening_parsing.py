import pytest

from plans.opening_parsing import parse_opening_size


@pytest.mark.parametrize(
    'label,expected',
    [
        ('3068', (36, 80)),
        ('2668', (30, 80)),
        ('DH3050', (36, 60)),
        ('SH2452', (28, 62)),
        ('3070', (36, 84)),
    ],
)
def test_parse_opening_size_standard_tags(label, expected):
    assert parse_opening_size(label) == expected


@pytest.mark.parametrize(
    'label',
    [
        '',
        None,
        '   ',
        'Entry Door',
        '306',
        '30688',
        '0000',
        'A',
    ],
)
def test_parse_opening_size_returns_none_for_unparseable_labels(label):
    assert parse_opening_size(label) is None


def test_parse_opening_size_strips_whitespace():
    assert parse_opening_size('  3068  ') == (36, 80)
