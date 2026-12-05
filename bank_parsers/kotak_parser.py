"""Dedicated parser for Kotak Mahindra Bank e-statements."""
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


def parse_kotak_pdf(pdf_source, password=None):
    metadata = {
        "bank": "Kotak Mahindra Bank",
        "borrower_name": "Kotak Account Holder",
        "account_no": "",
        "branch": "Kotak Mahindra Branch",
        "sol_id": "",
        "ifsc": "KKBK0000000",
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

    raw_text = ""
    try:
        doc = pymupdf.open(stream=pdf_source if isinstance(pdf_source, bytes) else None,
                           filename=pdf_source if isinstance(pdf_source, str) else None)
        if doc.is_encrypted and password:
            doc.authenticate(password)
        p0_text = doc[0].get_text()

        per_m = re.search(r'([0-9]{1,2}\s+[A-Za-z]{3}\s+\d{4}\s*-\s*[0-9]{1,2}\s+[A-Za-z]{3}\s+\d{4})', p0_text, re.I)
        if per_m:
            metadata["period"] = per_m.group(1).strip()

        name_m = re.search(r'([A-Z][A-Za-z\s\.]{2,45})\s*\n\s*CRN\b', p0_text)
        if name_m:
            metadata["borrower_name"] = name_m.group(1).strip()

        acc_m = re.search(r'Account No\.?\s*([0-9]+)', p0_text, re.I)
        if acc_m:
            metadata["account_no"] = acc_m.group(1).strip()

        ifsc_m = re.search(r'IFSC Code\s*([A-Z0-9]+)', p0_text, re.I)
        if ifsc_m:
            metadata["ifsc"] = ifsc_m.group(1).strip()

        br_m = re.search(r'Branch\s+([^\n\r]+)', p0_text, re.I)
        if br_m:
            metadata["branch"] = br_m.group(1).strip()

        open_m = re.search(r'Opening Balance\s*[-–\s]*([\d,]+\.\d{2})', p0_text, re.I)
        if open_m:
            metadata["opening_balance"] = clean_amount(open_m.group(1))

        for page in doc:
            pt = page.get_text()
            m_end_stmt = re.search(r'End\s+of\s+Statement', pt, re.I)
            if m_end_stmt:
                raw_text += "\n" + pt[:m_end_stmt.start()]
                break
            raw_text += "\n" + pt
        doc.close()
    except Exception as e:
        print(f"Kotak Metadata error: {e}")

    if metadata["borrower_name"] and metadata["borrower_name"] != "Kotak Account Holder":
        raw_text = re.sub(re.escape(metadata["borrower_name"]) + r'\s+Account No\.\s+\d+\s+Account Statement[^\n]*', ' ', raw_text, flags=re.I)
    raw_text = re.sub(r'Statement Generated on[\s\S]{0,60}?Page\s+\d+\s+of\s+\d+', ' ', raw_text, flags=re.I)
    raw_text = re.sub(r'Savings Account Transactions[\s\S]{0,120}?Balance', ' ', raw_text, flags=re.I)

    txn_pat = re.compile(r'(?m)^(\d{1,4})\s+(\d{2}\s+[A-Za-z]{3}\s+\d{4})\s+')
    matches = list(txn_pat.finditer(raw_text))

    records = []
    prev_bal = metadata["opening_balance"]

    for idx, m in enumerate(matches):
        dt = m.group(2).strip()
        end_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
        chunk = re.sub(r'\s+', ' ', raw_text[m.end():end_pos]).strip()

        nums = re.findall(r'\b[\d,]+\.\d{2}\b', chunk)
        if len(nums) < 2:
            continue

        bal = clean_amount(nums[-1])
        amt = clean_amount(nums[-2])
        narr = re.sub(r'\b' + re.escape(nums[-2]) + r'\s+' + re.escape(nums[-1]) + r'\s*$', '', chunk).strip()

        if not records and prev_bal == 0.0:
            prev_bal = _infer_opening_balance(bal, amt, narr)
            metadata["opening_balance"] = prev_bal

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
            "bank": "Kotak Mahindra Bank",
            "account_no": metadata["account_no"],
            "txn_date": dt,
            "iso_date": parse_iso_date(dt),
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
