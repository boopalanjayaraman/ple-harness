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
"""The register writer (D-110 item (a), draft), on a made-up intake database: which rows it writes, in the
template's columns, duplicates removed, and the worker's register_row additions."""

import io
import json
import sqlite3
import unittest

import openpyxl

from v7.gate import register_gap as gap
from v7.gate import register_writer as w


def database(template=True):
  conn = sqlite3.connect(":memory:")
  conn.executescript("""
    CREATE TABLE documents (id INTEGER PRIMARY KEY, path TEXT, status TEXT);
    CREATE TABLE extracted_requirements (id INTEGER PRIMARY KEY, document_id INTEGER, page INTEGER, cell_ref TEXT,
      clause_or_section TEXT, subject TEXT, requirement_text TEXT, value TEXT, unit TEXT, condition_or_exc TEXT,
      hard_or_soft TEXT, verbatim_quote TEXT);
    CREATE TABLE extracted_criteria (id INTEGER PRIMARY KEY, document_id INTEGER, page INTEGER,
      clause_or_section TEXT, parameter TEXT, verbatim_quote TEXT);
    CREATE TABLE doc_tables (id INTEGER PRIMARY KEY, document_id INTEGER, location TEXT, rows TEXT);
  """)
  conn.executemany("INSERT INTO documents VALUES (?,?,?)", [
      (1, "task/criteria/ALPHA_STD_Rev2.pdf", "governing"), (2, "task/admin/RFI_Log_PRJ-0042.xlsx", "governing"),
      (3, "task/ref/GAMMA_Guide_2024.pdf", "current"), (4, "task/criteria/ALPHA_STD_Rev1.pdf", "superseded"),
      (5, "task/templates/study_TEMPLATE.xlsx", "current")])
  conn.executemany("INSERT INTO extracted_requirements (document_id, page, clause_or_section, requirement_text, "
                   "value, unit, condition_or_exc, hard_or_soft, verbatim_quote) VALUES (?,?,?,?,?,?,?,?,?)", [
      (1, 3, "2.1", "Cover shall be at least 600 mm.", "600", "mm", "", "hard", "at least 600 mm"),
      (1, 3, "2.1", "Cover shall be at least 600 mm (repeated).", "600", "mm", "", "hard", ""),   # a duplicate
      (1, 4, "2.1", "Cover under roads shall be 900 mm.", "900", "mm", "under roads", "hard", ""),
      (1, 5, "2.2", "Spacing should be 300 mm.", "300", "mm", "", "soft", ""),                    # soft: left out
      (1, 6, "3.1.4", "Depth shall be recorded.", "", "", "", "hard", ""),
      (3, 2, "7.7", "Guide rule shall apply.", "", "", "", "hard", ""),                           # current
      (4, 3, "2.1", "Old cover 500 mm.", "500", "mm", "", "hard", "")])                           # superseded
  conn.execute("INSERT INTO doc_tables (document_id, location, rows) VALUES (2, 'sheet Log', ?)", (json.dumps([
      ["RFI", "Question", "Response", "Status"], ["RFI-01", "May we do A?", "No.", "Closed"],
      ["RFI-02", "May we do B?", "Withdrawn by the contractor.", "Withdrawn"], ["RFI-03", "Is C needed?", "Yes.",
                                                                                "Closed"],
      ["RFI-04", "Is D open?", "", "Open"]]),))
  if template:
    conn.execute("INSERT INTO doc_tables (document_id, location, rows) VALUES (5, 'sheet Register', ?)",
                 (json.dumps([["req_id", "document", "clause", "requirement", "value", "applies_to"]]),))
  return conn


class RegisterWriterTest(unittest.TestCase):

  def test_template_columns_and_meanings(self):
    conn = database()
    self.assertEqual(w.template_columns(conn), ["req_id", "document", "clause", "requirement", "value", "applies_to"])
    self.assertEqual(w.column_meanings(w.template_columns(conn)), ["id", "document", "clause", "requirement", "value",
                                                                   ""])
    self.assertEqual(w.template_columns(database(template=False)), w.DEFAULT_COLUMNS)

  def test_rows_governing_hard_and_answered_rfis(self):
    rows = w.build_rows(database())
    self.assertEqual([(r.document, r.clause, r.value) for r in rows], [
        ("ALPHA_STD_Rev2.pdf", "2.1", "600"), ("ALPHA_STD_Rev2.pdf", "2.1", "900"), ("ALPHA_STD_Rev2.pdf", "3.1.4", ""),
        ("RFI_Log_PRJ-0042.xlsx", "RFI-01", ""), ("RFI_Log_PRJ-0042.xlsx", "RFI-03", "")])
    rfi = next(r for r in rows if r.clause == "RFI-03")
    self.assertEqual((rfi.requirement, rfi.condition, rfi.source), ("Yes.", "Is C needed?", "rfi"))

  def test_current_documents_only_when_asked(self):
    self.assertIn("GAMMA_Guide_2024.pdf", [r.document for r in w.build_rows(database(), include_current=True)])
    self.assertNotIn("GAMMA_Guide_2024.pdf", [r.document for r in w.build_rows(database())])

  def test_table_in_template_columns(self):
    lines = w.register(database())
    self.assertEqual(lines[0], ["req_id", "document", "clause", "requirement", "value", "applies_to"])
    self.assertEqual(lines[1], ["R-001", "ALPHA_STD_Rev2.pdf", "2.1", "Cover shall be at least 600 mm.", "600 mm", ""])
    self.assertEqual(len(lines), 1 + 5)

  def test_worker_rows_added_once(self):
    conn = database()
    self.assertEqual(w.add_row(conn, {"document": "ALPHA STD Rev 2", "clause": "4.2", "requirement": "Seal ducts.",
                                      "applies_to": "C01"}), "added: ALPHA STD Rev 2 4.2")
    self.assertTrue(w.add_row(conn, {"document": "ALPHA STD Rev 2", "clause": "2.1", "requirement": "Cover.",
                                     "value": "600", "unit": "mm"}).startswith("not added"))
    self.assertTrue(w.add_row(conn, {"document": "ALPHA STD Rev 2", "clause": "4.2", "requirement": "Again."})
                    .startswith("not added"))
    self.assertTrue(w.add_row(conn, {"document": "ALPHA STD Rev 2", "requirement": "No clause."}).startswith("error"))
    lines = w.register(conn)
    self.assertEqual(lines[-1], ["R-006", "ALPHA STD Rev 2", "4.2", "Seal ducts.", "", "C01"])

  def test_the_coverage_check_finds_its_rows_cited(self):
    conn = database()
    report = gap.register_gaps(conn, [("register.xlsx", w.workbook(w.register(conn)))])
    # the only gap is the soft clause: the check keys every extracted clause, the writer writes hard ones only
    self.assertEqual([(k.key, k.state) for k in report.gaps], [("2.2", "uncited")])

  def test_workbook_round_trip(self):
    book = openpyxl.load_workbook(io.BytesIO(w.workbook(w.register(database()))))
    self.assertEqual(book.sheetnames, ["Register"])
    self.assertEqual(book["Register"].max_row, 6)


if __name__ == "__main__":
  unittest.main()
