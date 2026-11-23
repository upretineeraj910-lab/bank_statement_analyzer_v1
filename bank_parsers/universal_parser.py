# """Dedicated universal/generic fallback parser for bank statements."""
# from __future__ import annotations

# import re
# from io import BytesIO

# import pdfplumber
# import pymupdf

# from .common import (
#     clean_amount,
#     is_date,
#     is_amount,
#     parse_iso_date,
#     categorize_transaction,
#     _fill_period_from_records,
# )

# BANK_IFSC_MAP = {
#     "SCBL": "Standard Chartered Bank", "ICIC": "ICICI Bank", "HDFC": "HDFC Bank",
#     "SBIN": "State Bank of India", "UTIB": "Axis Bank", "FDRL": "Federal Bank",
#     "IDFB": "IDFC FIRST Bank", "KKBK": "Kotak Mahindra Bank", "PUNB": "Punjab National Bank",
#     "BARB": "Bank of Baroda", "CNRB": "Canara Bank", "UBIN": "Union Bank of India",
#     "INDB": "IndusInd Bank", "YESB": "Yes Bank", "BKID": "Bank of India",
#     "CBIN": "Central Bank of India", "RATN": "RBL Bank"
# }


# def parse_universal_pdf(pdf_source, password=None, detected_bank=None):
#     metadata = {
#         "bank": detected_bank or "General Bank Statement", "borrower_name": "Account Holder",
#         "account_no": "", "branch": "Main Branch", "sol_id": "", "ifsc": "", "cust_id": "",
#         "email": "", "mobile": "", "account_type": "Savings / Current Account", "period": "",
#         "opening_balance": 0.0, "closing_balance": 0.0, "total_withdrawals": 0.0, "total_deposits": 0.0
#     }

#     p0_text = ""
#     header_text = ""
#     try:
#         doc = pymupdf.open(stream=pdf_source if isinstance(pdf_source, bytes) else None,
#                            filename=pdf_source if isinstance(pdf_source, str) else None)
#         if doc.is_encrypted and password:
#             doc.authenticate(password)

#         if len(doc) > 0:
#             p0_text = doc[0].get_text()
#             m_split = re.search(r'\n\s*(?:Date|Txn\s*Date|Tran\s*Date|Value\s*Date|Description|Particulars)\s*[\n\r]', p0_text, re.I)
#             header_text = p0_text[:m_split.start()] if m_split else p0_text[:2000]
#         doc.close()
#     except Exception as e:
#         print(f"Universal Metadata Error: {e}")

#     ifsc_m = (re.search(r'IFSC\s*(?:CODE)?\s*[:\.]?\s*([A-Za-z]{4}[A-Za-z0-9]{7})', header_text, re.I) or
#               re.search(r'\b([A-Za-z]{4}0[A-Za-z0-9]{6})\b', header_text))
#     if ifsc_m:
#         ifsc_code = ifsc_m.group(1).strip().upper()
#         metadata["ifsc"] = ifsc_code
#         prefix = ifsc_code[:4]
#         if prefix in BANK_IFSC_MAP and (not detected_bank or detected_bank in ("Generic", "General Bank Statement", "Unknown")):
#             metadata["bank"] = BANK_IFSC_MAP[prefix]

#     if not metadata["bank"] or metadata["bank"] in ("Generic", "General Bank Statement", "Unknown"):
#         text_upper = header_text.upper()
#         for pfx, bname in BANK_IFSC_MAP.items():
#             if bname.upper() in text_upper:
#                 metadata["bank"] = bname
#                 break

#     acc_m = (re.search(r'(?:Account|A/C|Acct)\s*(?:Number|No\.?|Num|#)?\s*[:\.]?\s*([0-9]{9,18})', header_text, re.I) or
#              re.search(r'\b([0-9]{11,18})\b', header_text))
#     if acc_m:
#         metadata["account_no"] = acc_m.group(1).strip()

#     name_m = (re.search(r'^(?:MR|MS|MRS)\.?\s+([A-Za-z\s\.]+?)(?:\r?\n|$)', header_text, re.M | re.I) or
#               re.search(r'(?:Customer|Account\s*Holder|Borrower|A/C)?\s*Name\s*[:\.]?\s*([A-Za-z\s\.]+?)(?:\r?\n|$)', header_text, re.I))
#     if name_m:
#         cand = name_m.group(1).strip()
#         cand = re.sub(r'\s+BRANCH.*$', '', cand, flags=re.I).strip()
#         if cand and not any(k in cand.upper() for k in ["BANK", "STATEMENT", "BRANCH", "ACCOUNT", "PERIOD", "PAGE"]):
#             metadata["borrower_name"] = f"MR {cand}" if not cand.upper().startswith(("MR", "MS", "MRS")) else cand

#     records = []
#     try:
#         pdf_target = BytesIO(pdf_source) if isinstance(pdf_source, bytes) else pdf_source
#         with pdfplumber.open(pdf_target, password=password) as pdf:
#             col_date = -1
#             col_narration = -1
#             col_chq = -1
#             col_debit = -1
#             col_credit = -1
#             col_balance = -1

#             for page in pdf.pages:
#                 tables = page.extract_tables()
#                 if not tables:
#                     tables = page.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"})
#                 if not tables:
#                     continue

#                 for table in tables:
#                     if not table or len(table) < 2:
#                         continue

#                     for row_idx, row in enumerate(table):
#                         if not row or not any(row):
#                             continue
#                         row_strs = [str(c or "").strip() for c in row]
#                         row_lower = [s.lower() for s in row_strs]

#                         has_date_hdr = any(any(k in s for k in ["date", "txn", "tran"]) for s in row_lower)
#                         has_amt_hdr = any(any(k in s for k in ["withdrawal", "deposit", "debit", "credit", "balance", "amount", "bal", "dr", "cr"]) for s in row_lower)

#                         if has_amt_hdr and (has_date_hdr or row_idx == 0):
#                             for idx, s in enumerate(row_lower):
#                                 if ("txn" in s or "tran" in s or "date" in s) and col_date == -1:
#                                     col_date = idx
#                                 elif any(k in s for k in ["particular", "narration", "desc", "remark", "detail"]):
#                                     col_narration = idx
#                                 elif any(k in s for k in ["cheque", "chq", "ref"]):
#                                     col_chq = idx
#                                 elif any(k in s for k in ["withdrawal", "debit", "dr"]):
#                                     col_debit = idx
#                                 elif any(k in s for k in ["deposit", "credit", "cr"]):
#                                     col_credit = idx
#                                 elif "balance" in s or "bal" in s:
#                                     col_balance = idx
#                             continue

#                         if any("total" in s for s in row_lower) or any("closing balance" in s for s in row_lower):
#                             continue

#                         row_text_all = " ".join(row_strs).upper()
#                         if ("BALANCE FORWARD" in row_text_all or "OPENING BALANCE" in row_text_all or "B/F" in row_text_all):
#                             amts = [clean_amount(c) for c in row_strs if is_amount(c)]
#                             if amts:
#                                 metadata["opening_balance"] = amts[-1]
#                                 continue

#                         row_date = None
#                         date_idx = -1
#                         if col_date >= 0 and col_date < len(row_strs) and is_date(row_strs[col_date]):
#                             row_date = row_strs[col_date].split('\n')[0].strip()
#                             date_idx = col_date
#                         else:
#                             for idx, cell in enumerate(row_strs):
#                                 if is_date(cell):
#                                     row_date = cell.split('\n')[0].strip()
#                                     date_idx = idx
#                                     break

#                         if not row_date:
#                             if records:
#                                 rem_text = row_strs[col_narration] if 0 <= col_narration < len(row_strs) else " ".join([c for c in row_strs if len(c) > 3 and not is_amount(c)])
#                                 if rem_text and not any(k in rem_text.upper() for k in ["PAGE", "TOTAL", "OPENING"]):
#                                     records[-1]["narration"] = f"{records[-1]['narration']} {rem_text}".strip()
#                             continue

#                         debit = 0.0
#                         credit = 0.0
#                         balance = 0.0

#                         if col_debit >= 0 and col_credit >= 0 and col_balance >= 0 and max(col_debit, col_credit, col_balance) < len(row_strs):
#                             debit = clean_amount(row_strs[col_debit])
#                             credit = clean_amount(row_strs[col_credit])
#                             balance = clean_amount(row_strs[col_balance])
#                         else:
#                             num_vals = [clean_amount(c) for idx, c in enumerate(row_strs) if idx != date_idx and is_amount(c)]
#                             if len(num_vals) >= 3:
#                                 balance = num_vals[-1]
#                                 debit = num_vals[-3]
#                                 credit = num_vals[-2]
#                             elif len(num_vals) == 2 and records:
#                                 balance = num_vals[-1]
#                                 amt = num_vals[-2]
#                                 diff = round(balance - records[-1]["balance"], 2)
#                                 credit = amt if diff > 0 else 0.0
#                                 debit = amt if diff <= 0 else 0.0

#                         narration = row_strs[col_narration].replace('\n', ' ').strip() if 0 <= col_narration < len(row_strs) else " ".join([c for i, c in enumerate(row_strs) if i != date_idx and not is_amount(c)])
#                         if col_chq >= 0 and col_chq < len(row_strs) and row_strs[col_chq].strip() and row_strs[col_chq].strip() not in narration:
#                             narration = f"{narration} Ref:{row_strs[col_chq].strip()}"

#                         narration = re.sub(r'\s+', ' ', narration).strip()
#                         category = categorize_transaction(narration, debit, credit)

#                         records.append({
#                             "bank": metadata["bank"],
#                             "account_no": metadata.get("account_no", ""),
#                             "txn_date": row_date,
#                             "iso_date": parse_iso_date(row_date),
#                             "narration": narration,
#                             "debit": debit,
#                             "credit": credit,
#                             "balance": balance,
#                             "category": category
#                         })
#     except Exception as e:
#         print(f"Universal Table Extractor error: {e}")

#     if records:
#         if metadata["opening_balance"] == 0.0 and len(records) > 0:
#             first_diff = records[0]["credit"] - records[0]["debit"]
#             metadata["opening_balance"] = round(records[0]["balance"] - first_diff, 2)
#         metadata["closing_balance"] = records[-1]["balance"]
#         metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
#         metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
#         _fill_period_from_records(metadata, records)

#     return records, metadata



import re
from io import BytesIO
import pymupdf
import pdfplumber

MONTH_MAP = {
    'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
    'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'
}

_UNIV_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_AMT_TOKEN = re.compile(r'^\(?-?[\d,]+\.\d{2}\)?(?:CR|DR)?$', re.I)
_BF_MARKERS = ("BALANCE FORWARD", "BROUGHT FORWARD", "OPENING BALANCE", "B/F")
_HEADER_WORDS = ("DATE", "BALANCE", "NARRATION", "REMARKS", "PARTICULARS", "DEBIT", "CREDIT", "WITHDRAWAL", "DEPOSIT", "CHEQUE")


def is_date(val):
    if not val or not str(val).strip():
        return False
    s = str(val).split('\n')[0].strip()
    if re.match(r'^\d{1,2}[\s\-\/\.][A-Za-z]{3,9}[\s\-\/\.]\d{2,4}$', s):
        return True
    if re.match(r'^[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{2,4}$', s):
        return True
    if re.match(r'^\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}$', s):
        return True
    if re.match(r'^\d{4}-\d{1,2}-\d{1,2}$', s):
        return True
    return False


def is_amount(val):
    if not val or not str(val).strip():
        return False
    s = str(val).strip().replace(',', '').replace(' ', '').upper()
    s = re.sub(r'^(?:RS\.?|INR)\.?\s*', '', s)
    s = re.sub(r'(?:CR|DR)$', '', s)
    if not s:
        return False
    return bool(re.match(r'^-?\d+(?:\.\d{1,2})?$', s))


def clean_amount(val, is_balance=False):
    if val is None:
        return 0.0
    s = str(val).strip()
    if not s:
        return 0.0
    u = s.upper().replace(',', '').replace(' ', '').replace('\u20b9', '')
    u = re.sub(r'^(?:RS\.?|INR)\.?', '', u)
    neg = False
    if u.startswith('(') and u.endswith(')'):
        neg, u = True, u[1:-1]
    if u.endswith('DR'):
        u = u[:-2]
        neg = neg or is_balance
    elif u.endswith('CR'):
        u = u[:-2]
    try:
        v = float(u)
    except ValueError:
        return 0.0
    return -abs(v) if neg else v


def parse_iso_date(date_str):
    if not date_str:
        return ""
    s = str(date_str).split('\n')[0].strip()
    s = re.sub(r'\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?.*$', '', s, flags=re.I).strip()

    m0 = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', s)
    if m0:
        y, mo, d = m0.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"

    m1 = re.match(r'^(\d{1,2})[\s\-\/\.]([A-Za-z]{3,9})[\s\-\/\.](\d{2,4})$', s)
    if m1:
        d, mon, y = m1.groups()
        mon_lower = mon[:3].lower()
        if mon_lower in MONTH_MAP:
            mo = MONTH_MAP[mon_lower]
            year = f"20{y}" if len(y) == 2 else y
            return f"{int(year):04d}-{mo}-{int(d):02d}"

    m2 = re.match(r'^([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{2,4})$', s)
    if m2:
        mon, d, y = m2.groups()
        mon_lower = mon[:3].lower()
        if mon_lower in MONTH_MAP:
            mo = MONTH_MAP[mon_lower]
            year = f"20{y}" if len(y) == 2 else y
            return f"{int(year):04d}-{mo}-{int(d):02d}"

    m3 = re.match(r'^(\d{1,2})[\/\-\.](\d{1,2})[\/\-\.](\d{2,4})$', s)
    if m3:
        d, mo, y = m3.groups()
        year = f"20{y}" if len(y) == 2 else y
        return f"{int(year):04d}-{int(mo):02d}-{int(d):02d}"

    return s


def _infer_opening_balance(balance, amt, narration):
    n = narration.upper()
    if round(balance - amt, 2) < 0:
        return round(balance + amt, 2)
    credit_hint = any(k in n for k in ["NEFT CR", "NEFT-CR", "RTGS CR", "SALARY", "INT.PD", "INTEREST", "REFUND", "REV", "CREDIT"])
    return round(balance - amt, 2) if credit_hint else round(balance + amt, 2)


def _fill_period_from_records(metadata, records):
    if records and not metadata.get("period"):
        dates = sorted(r["iso_date"] for r in records if r.get("iso_date"))
        if dates:
            metadata["period"] = f"{dates[0]} to {dates[-1]}"


def _categorize(narr, debit, credit):
    from analyzer_engine import categorize_transaction
    return categorize_transaction(narr, debit, credit)


def _is_reverse_chrono(dates):
    iso = [parse_iso_date(d) for d in dates]
    iso = [d for d in iso if _UNIV_DATE_RE.match(d)]
    return len(iso) >= 2 and iso[0] > iso[-1]


def _normalize_order(records):
    if _is_reverse_chrono([r.get("txn_date") for r in records]):
        return records[::-1]
    return records


def _is_noise_row(text):
    t = text.upper()
    return any(k in t for k in (
        "OPENING BALANCE", "CLOSING BALANCE", "TRANSACTION TOTAL", "PAGE ", "PARTICULARS", "TRAN DATE",
        "WITHDRAWALS", "DEPOSITS", "STATEMENT", "LEGENDS", "REGISTERED OFFICE", "END OF"
    ))


def _new_metadata(bank, borrower, branch, ifsc, account_type="Savings Account"):
    return {
        "bank": bank, "borrower_name": borrower, "account_no": "", "branch": branch, "sol_id": "",
        "ifsc": ifsc, "cust_id": "", "email": "", "mobile": "", "account_type": account_type,
        "period": "", "opening_balance": 0.0, "closing_balance": 0.0,
        "total_withdrawals": 0.0, "total_deposits": 0.0,
        "totals_printed": False, "parse_gaps": 0,
    }


def _open_doc(src, password=None):
    if isinstance(src, (bytes, bytearray)):
        doc = pymupdf.open(stream=bytes(src), filetype="pdf")
    else:
        doc = pymupdf.open(src)
    if doc.is_encrypted and password:
        doc.authenticate(password)
    return doc


def _plumber_target(src):
    return BytesIO(src) if isinstance(src, (bytes, bytearray)) else src


def _finalize_metadata(metadata, records, from_first_row=True):
    if not records:
        return
    if metadata["opening_balance"] == 0.0 and from_first_row:
        first = records[0]
        metadata["opening_balance"] = round(first["balance"] - first["credit"] + first["debit"], 2)
    if metadata["closing_balance"] == 0.0:
        metadata["closing_balance"] = records[-1]["balance"]
    if metadata["total_withdrawals"] == 0.0 and metadata["total_deposits"] == 0.0:
        metadata["total_withdrawals"] = round(sum(r["debit"] for r in records), 2)
        metadata["total_deposits"] = round(sum(r["credit"] for r in records), 2)
    _fill_period_from_records(metadata, records)


def _derive_rows_from_balances(raw_rows, metadata, bank, opening_known):
    if raw_rows and _is_reverse_chrono([r["date"] for r in raw_rows]):
        raw_rows = raw_rows[::-1]
    prev = metadata["opening_balance"] if opening_known else None
    records = []
    gaps = 0
    for r in raw_rows:
        bal, amt, narr = r["balance"], r.get("amt"), r["narration"]
        if prev is None:
            prev = bal if amt is None else _infer_opening_balance(bal, amt, narr)
            metadata["opening_balance"] = prev
        diff = round(bal - prev, 2)
        if amt is not None and abs(abs(diff) - amt) > 0.01:
            gaps += 1
        credit = diff if diff > 0 else 0.0
        debit = -diff if diff < 0 else 0.0
        prev = bal
        records.append({
            "bank": bank, "account_no": metadata["account_no"], "txn_date": r["date"],
            "iso_date": parse_iso_date(r["date"]), "narration": narr,
            "debit": debit, "credit": credit, "balance": bal,
            "category": _categorize(narr, debit, credit),
        })
    metadata["parse_gaps"] = int(metadata.get("parse_gaps", 0)) + gaps
    return records


def _extract_table_records(pdf_source, password, bank, metadata):
    records = []
    col_date = col_narr = col_chq = col_debit = col_credit = col_bal = -1

    with pdfplumber.open(_plumber_target(pdf_source), password=password) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            if not tables:
                tables = page.extract_tables(table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"})
            if not tables:
                continue
            for table in tables:
                if not table or len(table) < 2:
                    continue
                for row_idx, row in enumerate(table):
                    if not row or not any(row):
                        continue
                    row_strs = [str(c or "").strip() for c in row]
                    low = [s.lower() for s in row_strs]

                    has_date_hdr = any(k in s for s in low for k in ("date", "txn", "tran"))
                    has_amt_hdr = any(k in s for s in low for k in ("withdrawal", "deposit", "debit", "credit", "balance", "amount"))
                    if has_amt_hdr and (has_date_hdr or row_idx == 0):
                        for idx, s in enumerate(low):
                            if any(k in s for k in ("remark", "particular", "desc", "narration", "detail")):
                                col_narr = idx
                            elif any(k in s for k in ("cheque", "chq", "ref")):
                                col_chq = idx
                            elif "date" in s and "val" not in s and col_date == -1:
                                col_date = idx
                            elif "withdrawal" in s or "debit" in s or s.strip(". ") == "dr":
                                col_debit = idx
                            elif "deposit" in s or "credit" in s or s.strip(". ") == "cr":
                                col_credit = idx
                            elif "balance" in s or s.strip() == "bal":
                                col_bal = idx
                        continue

                    row_text = " ".join(row_strs).upper()
                    if any(k in row_text for k in ("BALANCE FORWARD", "OPENING BALANCE", "B/F")) and not any(is_date(c) for c in row_strs):
                        amts = [clean_amount(c, True) for c in row_strs if is_amount(c)]
                        if amts:
                            metadata["opening_balance"] = amts[-1]
                        continue
                    if "TOTAL" in row_text or "CLOSING BALANCE" in row_text:
                        continue

                    row_date, date_idx = None, -1
                    if 0 <= col_date < len(row_strs) and is_date(row_strs[col_date]):
                        row_date, date_idx = row_strs[col_date].split('\n')[0].strip(), col_date
                    else:
                        for idx, cell in enumerate(row_strs):
                            if is_date(cell):
                                row_date, date_idx = cell.split('\n')[0].strip(), idx
                                break

                    if not row_date:
                        if records:
                            if 0 <= col_narr < len(row_strs):
                                rem = row_strs[col_narr]
                            else:
                                rem = " ".join(c for c in row_strs if len(c) > 3 and not is_amount(c))
                            has_amount = any(is_amount(row_strs[i]) for i in (col_debit, col_credit, col_bal)
                                             if 0 <= i < len(row_strs))
                            if rem and not has_amount and not _is_noise_row(rem):
                                records[-1]["narration"] = f"{records[-1]['narration']} {rem}".strip()
                        continue

                    debit = credit = balance = 0.0
                    if min(col_debit, col_credit, col_bal) >= 0 and max(col_debit, col_credit, col_bal) < len(row_strs):
                        debit = clean_amount(row_strs[col_debit])
                        credit = clean_amount(row_strs[col_credit])
                        balance = clean_amount(row_strs[col_bal], True)
                    else:
                        nums = [clean_amount(c, i == len(row_strs) - 1) for i, c in enumerate(row_strs) if i != date_idx and is_amount(c)]
                        if len(nums) >= 3:
                            balance, credit, debit = nums[-1], nums[-2], nums[-3]
                        elif len(nums) == 2 and records:
                            balance, amt = nums[-1], nums[-2]
                            diff = round(balance - records[-1]["balance"], 2)
                            credit = amt if diff > 0 else 0.0
                            debit = amt if diff <= 0 else 0.0

                    if 0 <= col_narr < len(row_strs):
                        narration = row_strs[col_narr].replace('\n', ' ').strip()
                    else:
                        narration = " ".join(c.replace('\n', ' ') for i, c in enumerate(row_strs)
                                             if i != date_idx and not is_amount(c) and len(c.strip()) > 1)
                    if 0 <= col_chq < len(row_strs) and row_strs[col_chq].strip() and row_strs[col_chq].strip() not in narration:
                        narration = f"{narration} Ref:{row_strs[col_chq].strip()}"
                    narration = re.sub(r'\s+', ' ', narration).strip()

                    records.append({
                        "bank": bank, "account_no": metadata.get("account_no", ""),
                        "txn_date": row_date, "iso_date": parse_iso_date(row_date), "narration": narration,
                        "debit": debit, "credit": credit, "balance": balance,
                        "category": _categorize(narration, debit, credit),
                    })
    return records


def _trailing_amounts(texts):
    out = []
    for t in reversed(texts):
        if _AMT_TOKEN.match(t):
            out.insert(0, t)
        else:
            break
    return out


def _pick_amount(trailing):
    cands = [abs(clean_amount(t)) for t in trailing[:-1]][-2:]
    nonzero = [c for c in cands if c > 0]
    if len(nonzero) == 1:
        return nonzero[0]
    return cands[-1] if cands else None


def _is_header_line(upper_text):
    return sum(1 for w in _HEADER_WORDS if w in upper_text) >= 2


def parse_text_lines_pdf(pdf_source, password=None, detected_bank=None):
    metadata = _new_metadata(detected_bank or "General Bank Statement", "Account Holder", "Main Branch", "",
                             "Savings / Current Account")
    raw, gaps, opening_known, narr_left = [], 0, False, None
    cur = None

    def flush():
        nonlocal cur, gaps
        if cur is None:
            return
        if cur["bal"] is None:
            gaps += 1
        else:
            raw.append({"date": cur["date"], "narration": re.sub(r'\s+', ' ', " ".join(cur["narr"])).strip(),
                        "amt": cur["amt"], "balance": cur["bal"]})
        cur = None

    doc = _open_doc(pdf_source, password)
    try:
        for pno, page in enumerate(doc):
            if pno == 0:
                p0 = page.get_text()
                m = re.search(r'(?:Account|A/C|Acct)\s*(?:Number|No\.?|Num|#)?\s*[:\.\-]?\s*([0-9]{9,18})', p0, re.I)
                if m:
                    metadata["account_no"] = m.group(1)
                m = re.search(r'IFSC\s*(?:CODE)?\s*[:\.]?\s*([A-Za-z]{4}0[A-Za-z0-9]{6})', p0, re.I)
                if m:
                    metadata["ifsc"] = m.group(1).upper()

            lines = []
            for w in sorted(page.get_text("words"), key=lambda w: (w[1], w[0])):
                if lines and abs(w[1] - lines[-1][0]) <= 3:
                    lines[-1][1].append(w)
                else:
                    lines.append([w[1], [w]])

            for _, lw in lines:
                lw = sorted(lw, key=lambda w: w[0])
                texts = [w[4] for w in lw]
                up = " ".join(texts).upper()
                date_idx = next((i for i, t in enumerate(texts[:4]) if is_date(t)), None)

                if date_idx is not None and not _is_header_line(up):
                    flush()
                    j = date_idx
                    while j < len(texts) and is_date(texts[j]):
                        j += 1
                    trailing = _trailing_amounts(texts[j:])
                    narr = texts[j:len(texts) - len(trailing)] if trailing else texts[j:]
                    if narr and narr_left is None:
                        narr_left = lw[j][0]
                    cur = {"date": texts[date_idx], "narr": narr, "amt": None, "bal": None}
                    if trailing:
                        cur["bal"] = clean_amount(trailing[-1], True)
                        cur["amt"] = _pick_amount(trailing) if len(trailing) >= 2 else None
                    continue

                trailing = _trailing_amounts(texts)
                if any(k in up for k in _BF_MARKERS) and trailing:
                    if not opening_known and not raw and cur is None:
                        metadata["opening_balance"] = clean_amount(trailing[-1], True)
                        opening_known = True
                    continue
                if cur is None or _is_noise_row(up) or _is_header_line(up):
                    continue
                if narr_left is not None and lw[0][0] < narr_left - 3:
                    continue
                if cur["bal"] is None and len(trailing) >= 2:
                    cur["bal"] = clean_amount(trailing[-1], True)
                    cur["amt"] = _pick_amount(trailing)
                    cur["narr"] += texts[:len(texts) - len(trailing)]
                elif not trailing:
                    cur["narr"] += texts
        flush()
    finally:
        doc.close()

    metadata["parse_gaps"] = gaps
    records = _derive_rows_from_balances(raw, metadata, metadata["bank"], opening_known)
    _finalize_metadata(metadata, records, from_first_row=False)
    return records, metadata


def parse_universal_pdf(pdf_source, password=None, detected_bank=None):
    metadata = _new_metadata(detected_bank or "General Bank Statement", "Account Holder", "Main Branch", "",
                             "Savings / Current Account")
    BANK_IFSC_MAP = {
        "SCBL": "Standard Chartered Bank", "ICIC": "ICICI Bank", "HDFC": "HDFC Bank",
        "SBIN": "State Bank of India", "UTIB": "Axis Bank", "FDRL": "Federal Bank",
        "IDFB": "IDFC FIRST Bank", "KKBK": "Kotak Mahindra Bank", "PUNB": "Punjab National Bank",
        "BARB": "Bank of Baroda", "CNRB": "Canara Bank", "UBIN": "Union Bank of India",
        "INDB": "IndusInd Bank", "YESB": "Yes Bank", "BKID": "Bank of India",
        "CBIN": "Central Bank of India", "RATN": "RBL Bank", "UCBA": "UCO Bank"
    }
    generic = ("Generic", "Generic Bank Statement", "General Bank Statement", "Unknown")
    header_text = ""
    try:
        doc = _open_doc(pdf_source, password)
        if len(doc) > 0:
            p0_text = doc[0].get_text()
            m_split = re.search(r'\n\s*(?:Date|Txn\s*Date|Tran\s*Date|Value\s*Date|Description|Particulars)\s*[\n\r]', p0_text, re.I)
            header_text = p0_text[:m_split.start()] if m_split else p0_text[:2000]
        doc.close()
    except Exception as e:
        print(f"Universal metadata error: {e}")

    ifsc_m = (re.search(r'IFSC\s*(?:CODE)?\s*[:\.]?\s*([A-Za-z]{4}[A-Za-z0-9]{7})', header_text, re.I) or
              re.search(r'\b([A-Za-z]{4}0[A-Za-z0-9]{6})\b', header_text))
    if ifsc_m:
        code = ifsc_m.group(1).strip().upper()
        metadata["ifsc"] = code
        if code[:4] in BANK_IFSC_MAP and (not detected_bank or detected_bank in generic):
            metadata["bank"] = BANK_IFSC_MAP[code[:4]]
    if not metadata["bank"] or metadata["bank"] in generic:
        up = header_text.upper()
        for bname in BANK_IFSC_MAP.values():
            if bname.upper() in up:
                metadata["bank"] = bname
                break

    acc_m = (re.search(r'(?:Account|A/C|Acct)\s*(?:Number|No\.?|Num|#)?\s*[:\.]?\s*([0-9]{9,18})', header_text, re.I) or
             re.search(r'\b([0-9]{11,18})\b', header_text))
    if acc_m:
        metadata["account_no"] = acc_m.group(1).strip()
    name_m = (re.search(r'^(?:MR|MS|MRS)\.?\s+([A-Za-z\s\.]+?)(?:\r?\n|$)', header_text, re.M | re.I) or
              re.search(r'(?:Customer|Account\s*Holder|Borrower|A/C)?\s*Name\s*[:\.]?\s*([A-Za-z\s\.]+?)(?:\r?\n|$)', header_text, re.I))
    if name_m:
        cand = re.sub(r'\s+BRANCH.*$', '', name_m.group(1).strip(), flags=re.I).strip()
        if cand and not any(k in cand.upper() for k in ["BANK", "STATEMENT", "BRANCH", "ACCOUNT", "PERIOD", "PAGE"]):
            metadata["borrower_name"] = cand if cand.upper().startswith(("MR", "MS", "MRS")) else f"MR {cand}"

    records = []
    try:
        records = _extract_table_records(pdf_source, password, metadata["bank"], metadata)
    except Exception as e:
        print(f"Universal table extractor error: {e}")
    records = _normalize_order(records)
    _finalize_metadata(metadata, records)

    def _is_clean_reconciled(recs, md):
        if not recs:
            return False
        calc = round(md.get("opening_balance", 0.0) + sum(r["credit"] for r in recs) - sum(r["debit"] for r in recs), 2)
        return abs(calc - md.get("closing_balance", 0.0)) <= 0.05 and int(md.get("parse_gaps", 0)) == 0

    if _is_clean_reconciled(records, metadata):
        return records, metadata

    try:
        txt_recs, txt_meta = parse_text_lines_pdf(pdf_source, password=password, detected_bank=metadata["bank"])
        if txt_recs:
            for k in ("account_no", "ifsc", "borrower_name", "branch"):
                if not txt_meta.get(k) and metadata.get(k):
                    txt_meta[k] = metadata[k]
            if _is_clean_reconciled(txt_recs, txt_meta) or not records:
                return txt_recs, txt_meta
    except Exception as e:
        print(f"Universal text-lines fallback error: {e}")

    return records, metadata