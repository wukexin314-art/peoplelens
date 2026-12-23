"""Read CSV or XLSX input rows and write CSV output for the PeopleLens scripts."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import zipfile
from pathlib import Path
from typing import Any, Iterable


XLSX_SUFFIXES = {".xlsx", ".xlsm"}


def decode_text(path: Path) -> str:
    """Read UTF-8, or the GBK that Chinese Excel writes; refuse anything else instead of garbling it."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("gb18030")
    except UnicodeDecodeError:
        text = ""
    # Western encodings can also decode as GB18030, but only into characters outside everyday Chinese.
    foreign = re.sub(r"[\x00-\x7f]+", "", text)
    if foreign and len(foreign.encode("gb2312", "ignore")) / 2 >= 0.9 * len(foreign):
        return text
    raise ValueError(f"{path.name} is not UTF-8 or GBK text. Save it as CSV UTF-8 and run again.")


def read_xlsx(path: Path, sheet: str | None, need_choice: bool = False) -> tuple[list[list[Any]], str]:
    """Return one sheet's values; need_choice refuses to guess when a workbook has several sheets."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("XLSX support requires openpyxl. Export to CSV or install openpyxl.") from exc
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError(f"{path.name} cannot be opened as XLSX. It may be damaged or password-protected.") from exc
    try:
        names = [worksheet.title for worksheet in workbook.worksheets]
        if sheet is not None and sheet not in names:
            raise ValueError(f"Sheet {sheet!r} not found. Available sheets: {', '.join(names)}")
        if sheet is None and need_choice and len(names) > 1:
            raise ValueError(f"The workbook has several sheets. Choose one with --sheet: {', '.join(names)}")
        worksheet = workbook[sheet] if sheet is not None else workbook.active
        # Some exporters store a wrong sheet size, which would silently cut off rows.
        worksheet.reset_dimensions()
        return [list(row) for row in worksheet.iter_rows(values_only=True)], worksheet.title
    finally:
        workbook.close()


def cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(sep=" ")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_rows(path: Path, sheet: str | None = None) -> tuple[list[str], list[dict[str, str]]]:
    if path.suffix.lower() in XLSX_SUFFIXES:
        table = [[cell_text(value) for value in row] for row in read_xlsx(path, sheet, need_choice=True)[0]]
    elif sheet is not None:
        raise ValueError("--sheet only applies to XLSX files")
    else:
        table = [[value.strip() for value in row] for row in csv.reader(io.StringIO(decode_text(path), newline=""))]
    table = [row for row in table if any(row)]
    if not table:
        raise ValueError("The input file has no header row")
    headers = table[0]
    rows = []
    for row in table[1:]:
        if any(row[len(headers):]):
            raise ValueError("A data row has more cells than the header, so its values may be in the wrong columns")
        rows.append(dict(zip(headers, row + [""] * (len(headers) - len(row)))))
    return headers, rows


def write_csv(path: Path, fieldnames: Iterable[str], rows: Iterable[dict[str, Any]]) -> None:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(fieldnames), extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    text = buffer.getvalue()
    # Excel needs the byte-order mark to show Chinese text; plain English files stay unmarked.
    path.write_text(text, encoding="utf-8" if text.isascii() else "utf-8-sig", newline="")
