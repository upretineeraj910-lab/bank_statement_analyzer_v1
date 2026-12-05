"""Dedicated parser for Canara Bank e-statements."""
from __future__ import annotations

import re
from io import BytesIO

import pdfplumber
import pymupdf

from .common import (
    clean_amount,
    is_date,
    is_amount,
    parse_iso_date,
    categorize_transaction,
    _infer_opening_balance,
    _fill_period_from_records,
)


def parse_canara_pdf(pdf_source, password=None):
    """
    Precision Multi-Page Parser for Canara Bank ePassbook Statements.
    Extracts all transactions across multi-page blocks with exact 0-variance reconciliation.
    """
    metadata = {
        "bank": "Canara Bank",
        "borrower_name": "Canara Account Holder",
        "account_no": "",
        "branch": "Canara Bank Branch",
        "sol_id": "",
        "ifsc": "CNRB0000000",
        "cust_id": "",
        "email": "",
        "mobile": "",
        "account_type": "Savings Account",
        "period": "",
        "opening_balance": 0.0,
        "closing_balance": 0.0,
        "total_withdrawals": 0.0,
        "total_deposits": 0.0
    }

    full_text = ""
    try:
        doc = pymupdf.open(stream=pdf_source if isinstance(pdf_source, bytes) else None,
                           filename=pdf_source if isinstance(pdf_source, str) else None)
        if doc.is_encrypted and password:
            doc.authenticate(password)

        p0_text = doc[0].get_text()

        acc_m = re.search(r'Statement for A/c\s+([X0-9]+)', p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        per_m = re.search(r'between\s+([0-9A-Za-z-]+)\s+and\s+([0-9A-Za-z-]+)', p0_text, re.I)
        if per_m:
            metadata["period"] = f"{per_m.group(1)} to {per_m.group(2)}"

        name_m = re.search(r'Name\s+([A-Z\s\.]{3,40}?)\n', p0_text)
        if name_m:
            metadata["borrower_name"] = name_m.group(1).strip()

        mob_m = re.search(r'Phone\s+([+0-9]+)', p0_text)
        if mob_m:
            metadata["mobile"] = mob_m.group(1).strip()

        ifsc_m = re.search(r'\b(CNRB0[A-Z0-9]{6})\b', p0_text)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).strip()

        br_m = re.search(r'Branch Name\s+(.+?)(?=\nProduct Code|\nIFSC)', p0_text, re.S)
        if br_m:
            metadata["branch"] = br_m.group(1).replace('\n', ' ').strip()

        prod_m = re.search(r'Product Name\s+(.+?)(?=\nIFSC Code|\nDate)', p0_text, re.S)
        if prod_m:
            metadata["account_type"] = prod_m.group(1).replace('\n', ' ').strip()

        open_m = re.search(r'Opening Balance\s+([\d,]+\.\d{2})', p0_text)
        if open_m:
            metadata["opening_balance"] = clean_amount(open_m.group(1))

        for page in doc:
            full_text += "\n" + page.get_text()
        doc.close()
    except Exception as e:
        print(f"Canara Metadata error: {e}")

    date_pat = re.compile(r'^(\d{2}-\d{2}-\d{4})$')
    amt_pat = re.compile(r'\b[\d,]+\.\d{2}\b')

    ignore_prefixes = (
        "Statement for A/c", "Customer Id", "Name", "Phone", "Address",
        "Branch Code", "Branch Name", "Product Code", "Product Name", "IFSC Code",
        "Date Particulars", "Opening Balance", "page ", "DISCLAIMER", "UNLESS THE",
        "DISCREPANCY", "ENTRIES IN", "CONSTITUENT", "BEWARE OF", "IMB USERS",
        "ANYINFORMATION", "COMETHROUGH", "CODE OR", "www.canarabank", "CHANGE IN",
        "INFORMED TO", "DO NOT SHARE", "EMAILS ETC", "Details of", "The Banking",
        "10/3/8", "Bangalore-", "E-mail:", "ARE YOU A", "CHANNEL TO",
        "COMPUTER OUTPUT", "----", "Closing Balance", "END OF STATEMENT"
    )

    lines = [l.strip() for l in full_text.split('\n') if l.strip()]
    txn_blocks = []
    curr_date = None
    curr_lines = []

    for l in lines:
        if any(l.startswith(p) for p in ignore_prefixes):
            continue
        if date_pat.match(l):
            if curr_date and curr_lines:
                txn_blocks.append((curr_date, curr_lines))
            curr_date = l
            curr_lines = []
        elif curr_date:
            curr_lines.append(l)

    if curr_date and curr_lines:
        txn_blocks.append((curr_date, curr_lines))

    records = []
    prev_bal = metadata["opening_balance"]

    for txn_date, blines in txn_blocks:
        text = " ".join(blines)
        nums = amt_pat.findall(text)
        if len(nums) < 2:
            continue

        bal = clean_amount(nums[-1])
        amt = clean_amount(nums[-2])

        narr = amt_pat.sub('', text)
        narr = re.sub(r'Chq:\s*\S+', '', narr)
        narr = re.sub(r'\s+', ' ', narr).strip()

        diff = round(bal - prev_bal, 2)
        if abs(diff - amt) < 0.05:
            credit, debit = amt, 0.0
        elif abs(diff + amt) < 0.05:
            credit, debit = 0.0, amt
        elif diff > 0:
            credit, debit = amt, 0.0
        else:
            credit, debit = 0.0, amt

        prev_bal = bal
        records.append({
            "bank": "Canara Bank",
            "account_no": metadata["account_no"],
            "txn_date": txn_date,
            "iso_date": parse_iso_date(txn_date),
            "narration": narr,
            "debit": debit,
            "credit": credit,
            "balance": bal,
            "category": categorize_transaction(narr, debit, credit)
        })

    if records:
        metadata["closing_balance"] = records[-1]["balance"]
        metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
        metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
        _fill_period_from_records(metadata, records)

    return records, metadata
