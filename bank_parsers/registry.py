"""Unified bank statement parser dispatcher.

Routes a detected bank name to its dedicated parser module, falling back to
the universal parser when no bank-specific match exists or when zero rows are
extracted.
"""
from __future__ import annotations

from typing import Callable

from .axis_parser import parse_axis_pdf
from .bob_parser import parse_bob_pdf
from .canara_parser import parse_canara_pdf
from .cbi_parser import parse_cbi_pdf
from .common import categorize_transaction, parse_iso_date
from .federal_parser import parse_federal_pdf
from .hdfc_parser import parse_hdfc_pdf
from .icici_parser import parse_icici_pdf
from .idfc_parser import parse_idfc_pdf
from .jana_parser import parse_jana_pdf
from .karnataka_parser import parse_karnataka_pdf
from .kotak_parser import parse_kotak_pdf
from .pnb_parser import parse_pnb_pdf
from .rbl_parser import parse_rbl_pdf
from .sbi_parser import parse_sbi_pdf
from .standard_chartered_parser import parse_standard_chartered_pdf
from .uco_parser import parse_uco_pdf
from .universal_parser import parse_universal_pdf
from .yes_parser import parse_yes_pdf


def _parse_uco(pdf_source, password=None):
    return parse_uco_pdf(
        pdf_source,
        password=password,
        categorize_fn=categorize_transaction,
        date_parser=parse_iso_date,
    )


def _parse_icici(pdf_source, password=None):
    return parse_icici_pdf(
        pdf_source,
        password=password,
        categorize_fn=categorize_transaction,
        date_parser=parse_iso_date,
    )


def _parse_cbi(pdf_source, password=None):
    return parse_cbi_pdf(
        pdf_source,
        password=password,
        categorize_fn=categorize_transaction,
        date_parser=parse_iso_date,
    )


def _parse_yes(pdf_source, password=None):
    return parse_yes_pdf(
        pdf_source,
        password=password,
        categorize_fn=categorize_transaction,
        date_parser=parse_iso_date,
    )


def _parse_karnataka(pdf_source, password=None):
    return parse_karnataka_pdf(
        pdf_source,
        password=password,
        categorize_fn=categorize_transaction,
        date_parser=parse_iso_date,
    )


# Ordered routing table: (match_tokens, parser_callable)
PARSER_ROUTES: tuple[tuple[tuple[str, ...], Callable], ...] = (
    (("UCO",), _parse_uco),
    (("Federal",), parse_federal_pdf),
    (("SBI", "STATE BANK"), parse_sbi_pdf),
    (("Axis",), parse_axis_pdf),
    (("HDFC",), parse_hdfc_pdf),
    (("IDFC",), parse_idfc_pdf),
    (("ICICI",), _parse_icici),
    (("Canara",), parse_canara_pdf),
    (("Baroda",), parse_bob_pdf),
    (("Punjab National", "PNB"), parse_pnb_pdf),
    (("Standard Chartered",), parse_standard_chartered_pdf),
    (("Kotak",), parse_kotak_pdf),
    (("Jana",), parse_jana_pdf),
    (("RBL",), parse_rbl_pdf),
    (("Central Bank",), _parse_cbi),
    (("YES Bank",), _parse_yes),
    (("Karnataka",), _parse_karnataka),
)


def parse_statement_pdf(pdf_source, bank_name: str = "Generic", password: str | None = None):
    """Dispatch PDF bytes/path to the matching bank parser with universal fallback."""
    parser_fn = None
    for tokens, candidate in PARSER_ROUTES:
        if any(tok in bank_name for tok in tokens):
            parser_fn = candidate
            break

    if parser_fn is not None:
        records, metadata = parser_fn(pdf_source, password=password)
    else:
        records, metadata = parse_universal_pdf(pdf_source, password=password, detected_bank=bank_name)

    if not records:
        records, metadata = parse_universal_pdf(pdf_source, password=password, detected_bank=bank_name)

    return records, metadata
