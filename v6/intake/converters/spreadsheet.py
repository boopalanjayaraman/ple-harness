# Copyright 2026 Boopalan Jayaraman
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Spreadsheet converter: each sheet as a page (its cells as text) and as a table (values, with formulas kept).

Decisions:
  - .xlsx and .xlsm through openpyxl, read twice: once for the values Excel last saved, once for the formulas.
  - .xls through xlrd (values only; it does not keep formulas).
  - A sheet's page text is one line per row, cells separated by " | ", so search and quotes work on it.
"""

from __future__ import annotations

import os
from typing import Any

from ...memory.entities import DocTable, Document, Page
from ..entities import ExtractedFile

EXTENSIONS = {".xlsx", ".xlsm", ".xls"}


def convert(path: str, document: Document) -> ExtractedFile:
  """One page and one table per sheet; sheet names in the document's details."""
  sheets = read_xls(path) if os.path.splitext(path)[1].lower() == ".xls" else read_xlsx(path)
  out = ExtractedFile(document=document)
  document.details["sheets"] = [name for name, _, _ in sheets]
  for name, values, formulas in sheets:
    out.pages.append(Page(document_id=0, location=f"sheet {name}", heading=name, text=rows_text(values)))
    out.tables.append(DocTable(document_id=0, location=f"sheet {name}", title=name, rows=values, formulas=formulas))
  return out


def read_xlsx(path: str) -> list[tuple[str, list[list[Any]], list[list[str]]]]:
  """(sheet name, values, formulas) per sheet; a formula cell's entry in formulas is its formula, else ""."""
  import openpyxl  # pylint: disable=import-outside-toplevel
  values_book = openpyxl.load_workbook(path, data_only=True, read_only=True)
  formula_book = openpyxl.load_workbook(path, data_only=False, read_only=True)
  sheets = []
  for name in values_book.sheetnames:
    values = [list(row) for row in values_book[name].iter_rows(values_only=True)]
    formulas = [[c if isinstance(c, str) and c.startswith("=") else "" for c in row]
                for row in formula_book[name].iter_rows(values_only=True)]
    sheets.append((name, trim(values), formulas[:len(trim(values))]))
  return sheets


def read_xls(path: str) -> list[tuple[str, list[list[Any]], list[list[str]]]]:
  import xlrd  # pylint: disable=import-outside-toplevel
  book = xlrd.open_workbook(path)
  return [(s.name, trim([s.row_values(r) for r in range(s.nrows)]), []) for s in book.sheets()]


def trim(rows: list[list[Any]]) -> list[list[Any]]:
  """Rows without trailing empty rows and trailing empty cells."""
  rows = [list(r) for r in rows]
  while rows and all(c in (None, "") for c in rows[-1]):
    rows.pop()
  for row in rows:
    while row and row[-1] in (None, ""):
      row.pop()
  return rows


def rows_text(rows: list[list[Any]]) -> str:
  return "\n".join(" | ".join("" if c is None else str(c) for c in row) for row in rows)
