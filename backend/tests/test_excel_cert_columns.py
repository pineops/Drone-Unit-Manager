"""The Pilot Info sheet's training-partner column imports as a generic certification name."""

from app.services.excel_import import _CERT_DEFS, _COL_MAP


def test_column_15_imports_as_partner_training():
    assert _COL_MAP[15] == "Partner Training"


def test_every_mapped_column_has_a_certification_definition():
    defined = {name for name, *_ in _CERT_DEFS}
    assert set(_COL_MAP.values()) <= defined
