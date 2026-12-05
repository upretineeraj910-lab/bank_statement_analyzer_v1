"""Dedicated parser for ICICI Bank text-based e-statements.

Supports both ICICI Bank PDF layouts via positioned PDF text (PyMuPDF):
1. 7-Column Internet Banking Layout:
   S No. | Transaction Date (DD.MM.YYYY) | Cheque Number | Transaction Remarks | Withdrawal | Deposit | Balance
2. 6-Column e-Statement / iMobile Layout (Single & Multi-Account Savings + Linked Current/OD):
   DATE (DD-MM-YYYY) | MODE** | PARTICULARS | DEPOSITS | WITHDRAWALS | BALANCE
   Handles negative OD balances formatted as `(-) 41,504.31`, multiple B/F + TOTAL sections,
   and single-line Sweep rows without narration wrap leakage.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional

import fitz

_DATE_DOT_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
_DATE_DASH_RE = re.compile(r"^\d{2}-\d{2}-\d{4}$")
_AMOUNT_RE = re.compile(r"^\d[\d,]*\.\d{2}$")
_FOOTER_MARKERS = {
    "sincerly", "sincerely", "legends", "www.icici.bank.in", "www.icicibank.com",
    "never", "share", "this", "team", "dial", "privilege", "-banking", "banking",
}


def _date_iso(value: str) -> str:
    for fmt in ("%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _default_category(narration: str, debit: float, credit: float) -> str:
    text = narration.upper()
    if any(x in text for x in ("EMI", "LOAN", "NACH", "MANDATE", "ACH/", "ADINGEN_PAYU")):
        return "LOAN_EMI"
    if any(x in text for x in ("SALARY", "PAYROLL")):
        return "SALARY" if credit else "OTHER"
    if any(x in text for x in ("ATM", "CASH", "NFS/CASH")):
        return "CASH_WITHDRAWAL" if debit else "OTHER"
    if any(x in text for x in ("NEFT", "RTGS", "IMPS", "UPI", "INF/", "CMS/")):
        return "TRANSFER"
    return "OTHER"


def _extract_metadata(doc, metadata: dict) -> None:
    p0_text = doc[0].get_text("text") if len(doc) > 0 else ""
    full_text = "\n".join(page.get_text("text") for page in doc)

    # Account numbers (collects Savings + Linked Current/OD if multiple exist)
    accs = re.findall(
        r"(?:Saving|Savings|Current|Salary)?\s*Account\s+(?:no\.?|Number\s*:?)\s*(\d{9,18})",
        full_text,
        re.I,
    )
    if not accs:
        accs = re.findall(r"(?:Savings|Current)\s+A/c\s+(\d{9,18})", p0_text, re.I)
    unique_accs = list(dict.fromkeys(a.strip() for a in accs if a.strip()))
    if unique_accs:
        metadata["account_no"] = " / ".join(unique_accs)

    # Customer ID & IFSC
    cust = re.search(r"Cust\s*ID\s*:\s*(\d{6,15})", p0_text, re.I)
    if cust:
        metadata["cust_id"] = cust.group(1).strip()

    ifsc = re.search(r"\b(ICIC0[A-Z0-9]{6})\b", full_text, re.I)
    if ifsc:
        metadata["ifsc"] = ifsc.group(1).upper()

    # Statement Period
    period = re.search(r"for\s+the\s+period\s+([^\r\n]+)", full_text, re.I)
    if period:
        metadata["period"] = period.group(1).strip()

    # Base Branch
    br_m = re.search(r"Your\s+Base\s+Branch\s*:\s*([^\r\n]+)", p0_text, re.I)
    if br_m:
        metadata["branch"] = br_m.group(1).strip().rstrip(",")

    # Borrower Name on Page 1
    if len(doc) > 0:
        p0_words = doc[0].get_text("words")
        name_lines = {}
        for w in p0_words:
            if w[0] < 260 and 115 <= w[1] <= 185:
                y_key = round(w[1], 1)
                name_lines.setdefault(y_key, []).append((w[0], w[4]))
        for y_k in sorted(name_lines.keys()):
            cand = " ".join(t for _, t in sorted(name_lines[y_k])).strip()
            if (
                cand
                and re.match(r"^(?:MR\.?|MRS\.?|MS\.?|MISS)?\s*[A-Z][A-Z\s\.]{3,45}$", cand)
                and not any(
                    bad in cand
                    for bad in ("STATEMENT", "ACCOUNT", "ICICI", "MHW1", "WBF", "SUMMARY", "PRIVILEGE")
                )
            ):
                metadata["borrower_name"] = cand
                break


def _parse_7col_page(page, metadata, categorize_fn, date_parser) -> list[dict]:
    """Parses 7-column ICICI Internet Banking pages (DD.MM.YYYY)."""
    words = page.get_text("words")
    date_words = [w for w in words if _DATE_DOT_RE.fullmatch(w[4].strip())]
    date_words.sort(key=lambda w: (w[1], w[0]))
    if not date_words:
        return []

    hdr_bottom_y = max(
        (
            w[3]
            for w in words
            if w[1] < date_words[0][1]
            and w[4].strip() in ("(INR)", "Date", "Remarks", "Number")
        ),
        default=0.0,
    )
    footer_y = min(
        (
            w[1]
            for w in words
            if w[4].strip().lower().strip(" ,.:;") in _FOOTER_MARKERS
            and w[1] > date_words[-1][1]
        ),
        default=page.rect.height + 1,
    )

    page_records = []
    for idx, date_word in enumerate(date_words):
        y = date_word[1]
        row_top = max(hdr_bottom_y + 0.5, y - 7.5)
        next_y = (date_words[idx + 1][1] - 7.5) if idx + 1 < len(date_words) else footer_y
        if next_y <= row_top:
            next_y = footer_y

        row_amounts = [
            w
            for w in words
            if abs(w[1] - y) <= 2.5
            and _AMOUNT_RE.fullmatch(w[4].replace(",", ""))
            and w[0] > 350
        ]
        debit = credit = balance = 0.0
        for word in row_amounts:
            amount = float(word[4].replace(",", ""))
            x0 = word[0]
            if x0 >= 520:
                balance = amount
            elif x0 >= 465:
                credit = amount
            else:
                debit = amount

        if balance == 0 and debit <= 0 and credit <= 0:
            continue

        narration_parts = []
        for word in words:
            x0, y0, _x1, _y1, value = word[:5]
            value = value.strip()
            if y0 < row_top or y0 >= next_y or y0 >= footer_y:
                continue
            if _DATE_DOT_RE.fullmatch(value) or _AMOUNT_RE.fullmatch(value.replace(",", "")):
                continue
            if abs(y0 - y) <= 2.5 and x0 < 55 and value.isdigit():
                continue
            if value.lower().strip(" ,.:;") in _FOOTER_MARKERS:
                continue
            narration_parts.append((round(y0, 1), x0, value))

        narration = " ".join(
            item[2] for item in sorted(narration_parts, key=lambda z: (z[0], z[1]))
        )
        narration = re.sub(r"\s+", " ", narration).strip() or "ICICI Bank transaction"

        txn_date = date_word[4].strip()
        iso_date = date_parser(txn_date) if date_parser else _date_iso(txn_date)
        category = (
            categorize_fn(narration, debit, credit)
            if categorize_fn
            else _default_category(narration, debit, credit)
        )
        page_records.append({
            "bank": "ICICI Bank",
            "account_no": metadata["account_no"],
            "txn_date": txn_date,
            "iso_date": iso_date,
            "narration": narration,
            "debit": round(debit, 2),
            "credit": round(credit, 2),
            "balance": round(balance, 2),
            "category": category,
        })
    return page_records


def _parse_6col_page(page, metadata, categorize_fn, date_parser) -> tuple[list[dict], list[float]]:
    """Parses 6-column ICICI e-Statement pages (including negative OD balances & multi-account sections)."""
    words = page.get_text("words")
    date_words = [
        w for w in words if w[0] < 75 and _DATE_DASH_RE.fullmatch(w[4].strip())
    ]
    date_words.sort(key=lambda w: (w[1], w[0]))
    if not date_words:
        return [], []

    # Collect all section headers ("DATE / MODE** / PARTICULARS / DEPOSITS / WITHDRAWALS / BALANCE")
    section_headers = [
        w for w in words
        if w[4].strip() in ("DATE", "MODE**", "PARTICULARS", "DEPOSITS", "WITHDRAWALS", "BALANCE")
    ]
    # Hard section boundaries ("Statement of Transactions In ...", "TOTAL", "Account Related...", "Page X of Y")
    section_banners = [
        w[1] for w in words
        if (w[4].strip() == "Statement" and w[0] < 50)
        or (w[4].strip() == "TOTAL" and 140 <= w[0] <= 190)
        or (w[4].strip() == "Account" and w[0] < 60)
        or (w[4].strip() == "Page" and w[0] > 480)
    ]

    bf_balances: list[float] = []
    page_records: list[dict] = []

    for idx, date_word in enumerate(date_words):
        y = date_word[1]

        # Nearest table header above this row
        hdr_bottom_y = max(
            (w[3] for w in section_headers if w[1] < y),
            default=0.0,
        )

        # Amounts on the date baseline (including negative sign `(-)` or `-()` in balance column)
        row_amounts = [
            w
            for w in words
            if abs(w[1] - y) <= 2.5
            and _AMOUNT_RE.fullmatch(w[4].replace(",", ""))
            and w[0] > 350
        ]
        neg_markers = [
            w
            for w in words
            if abs(w[1] - y) <= 3.0
            and w[0] >= 515
            and w[4].strip() in ("(-)", "-()", "-")
        ]
        is_neg_balance = len(neg_markers) > 0

        debit = credit = balance = 0.0
        for word in row_amounts:
            amount = float(word[4].replace(",", ""))
            x0 = word[0]
            if x0 >= 520:
                balance = -amount if is_neg_balance else amount
            elif x0 >= 440:
                debit = amount
            elif x0 >= 360:
                credit = amount

        # Brought Forward (B/F) opening balance row (starts an account section)
        bf_words = [
            w
            for w in words
            if abs(w[1] - y) <= 2.5 and w[4].strip() == "B/F" and 150 <= w[0] <= 200
        ]
        if bf_words and debit == 0.0 and credit == 0.0:
            bf_balances.append(balance)
            continue

        # Lower bound of any B/F row immediately above this row
        prev_bf_bottom = max(
            (w[3] + 0.5 for w in words if w[1] < y and w[4].strip() == "B/F" and 150 <= w[0] <= 200),
            default=0.0,
        )

        row_top = max(hdr_bottom_y + 0.5, prev_bf_bottom, y - 11.5)

        # Check if next row has a wrapped line above its date baseline or is a single-line Sweep/B/F row
        next_has_preline = True
        if idx + 1 < len(date_words):
            ny = date_words[idx + 1][1]
            above_next = [
                w[4].strip() for w in words
                if (ny - 11.5) <= w[1] < (ny - 2.5) and w[0] >= 150
            ]
            if not above_next:
                next_has_preline = False

        next_offset = 11.2 if next_has_preline else 3.0
        next_date_top = (date_words[idx + 1][1] - next_offset) if idx + 1 < len(date_words) else (page.rect.height + 1)
        next_banner_top = min((by - 2.0 for by in section_banners if by > y), default=page.rect.height + 1)
        next_y = min(next_date_top, next_banner_top)
        if next_y <= row_top:
            next_y = next_banner_top

        if debit <= 0 and credit <= 0:
            continue

        narration_parts = []
        mode_parts = []
        for word in words:
            x0, y0, _x1, _y1, value = word[:5]
            value = value.strip()
            if y0 < row_top or y0 >= next_y:
                continue
            if x0 < 72:
                continue
            if x0 >= 360 and (_AMOUNT_RE.fullmatch(value.replace(",", "")) or value in ("(-)", "-()", "-")):
                continue
            if value in ("(-)", "-()") and x0 >= 515:
                continue
            if 72 <= x0 < 155:
                mode_parts.append((round(y0, 1), x0, value))
            else:
                narration_parts.append((round(y0, 1), x0, value))

        narration = " ".join(
            item[2] for item in sorted(narration_parts, key=lambda z: (z[0], z[1]))
        )
        mode = " ".join(
            item[2] for item in sorted(mode_parts, key=lambda z: (z[0], z[1]))
        ).strip()
        narration = re.sub(r"\s+", " ", narration).strip()
        if mode and mode not in narration:
            narration = f"[{mode}] {narration}".strip()
        if not narration:
            narration = "ICICI Bank transaction"

        txn_date = date_word[4].strip()
        iso_date = date_parser(txn_date) if date_parser else _date_iso(txn_date)
        category = (
            categorize_fn(narration, debit, credit)
            if categorize_fn
            else _default_category(narration, debit, credit)
        )
        page_records.append({
            "bank": "ICICI Bank",
            "account_no": metadata["account_no"],
            "txn_date": txn_date,
            "iso_date": iso_date,
            "narration": narration,
            "debit": round(debit, 2),
            "credit": round(credit, 2),
            "balance": round(balance, 2),
            "category": category,
        })

    return page_records, bf_balances


def parse_icici_pdf(
    pdf_source,
    password=None,
    categorize_fn: Optional[Callable] = None,
    date_parser: Optional[Callable] = None,
):
    metadata = {
        "bank": "ICICI Bank",
        "borrower_name": "ICICI Account Holder",
        "account_no": "",
        "branch": "ICICI Bank Branch",
        "sol_id": "",
        "ifsc": "",
        "cust_id": "",
        "email": "",
        "mobile": "",
        "account_type": "Savings Account",
        "period": "",
        "opening_balance": 0.0,
        "closing_balance": 0.0,
        "total_withdrawals": 0.0,
        "total_deposits": 0.0,
    }
    records = []
    all_bf_balances: list[float] = []
    doc = None
    try:
        if isinstance(pdf_source, (bytes, bytearray)):
            doc = fitz.open(stream=bytes(pdf_source), filetype="pdf")
        else:
            doc = fitz.open(pdf_source)
        if doc.is_encrypted:
            if not password or not doc.authenticate(password):
                raise ValueError("ICICI Bank PDF is password protected or password is incorrect")

        _extract_metadata(doc, metadata)
        if "/" in metadata["account_no"]:
            metadata["account_type"] = "Savings + Current/OD Linked"

        for page in doc:
            page_text = page.get_text("text")
            is_6col = (
                "MODE**" in page_text
                or ("DEPOSITS" in page_text and "WITHDRAWALS" in page_text and "PARTICULARS" in page_text)
            )
            if is_6col:
                page_recs, bfs = _parse_6col_page(page, metadata, categorize_fn, date_parser)
                all_bf_balances.extend(bfs)
                records.extend(page_recs)
            else:
                records.extend(_parse_7col_page(page, metadata, categorize_fn, date_parser))

        if records:
            first = records[0]
            # Sum all B/F balances (handles both single-account and Savings + Current/OD multi-account PDFs)
            metadata["opening_balance"] = (
                round(sum(all_bf_balances), 2)
                if all_bf_balances
                else round(first["balance"] + first["debit"] - first["credit"], 2)
            )
            metadata["closing_balance"] = records[-1]["balance"]
            metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
            metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
            if not metadata["period"]:
                metadata["period"] = f"{records[0]['txn_date']} to {records[-1]['txn_date']}"
    finally:
        if doc:
            doc.close()
    return records, metadata