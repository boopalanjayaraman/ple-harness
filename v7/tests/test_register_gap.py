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
"""The register coverage check (D-107 (a), draft), on a made-up register and intake database, and its place in the
loop: one round back to the worker, the rest to the verifier, off unless V7_REGISTER_CHECK is set."""

import io
import json
import sqlite3
import unittest
import zipfile

import openpyxl

from v7.tests import fakes  # noqa: F401  pylint: disable=unused-import  (sets the test API key before the harness)
from v7.tests.test_harness import DONE, PLAN, HarnessTest, Script
from v7 import harness
from v7.gate import register_gap as gap


def database():
  conn = sqlite3.connect(":memory:")
  conn.executescript("""
    CREATE TABLE documents (id INTEGER PRIMARY KEY, path TEXT, status TEXT);
    CREATE TABLE extracted_requirements (id INTEGER PRIMARY KEY, document_id INTEGER, page INTEGER,
      clause_or_section TEXT, subject TEXT, requirement_text TEXT);
    CREATE TABLE extracted_criteria (id INTEGER PRIMARY KEY, document_id INTEGER, page INTEGER,
      clause_or_section TEXT, parameter TEXT, verbatim_quote TEXT);
    CREATE TABLE doc_tables (id INTEGER PRIMARY KEY, document_id INTEGER, rows TEXT);
  """)
  conn.executemany("INSERT INTO documents VALUES (?,?,?)", [
      (1, "task/criteria/ALPHA_STD_Rev2.pdf", "governing"), (2, "task/SPEC_Beta_Amd0003.pdf", "governing"),
      (3, "task/admin/RFI_Log_PRJ-0042.xlsx", "governing"), (4, "task/criteria/ALPHA_STD_Rev1.pdf", "superseded"),
      (5, "task/criteria/GAMMA_Guide.pdf", "current")])
  rows = [(1, "2.1", "Cover"), (1, "2.1", "Cover again"), (1, "2.2", "Spacing"), (1, "3.1.4", "Depth"),
          (1, "5.2", "Penetrations"), (1, "1.1", "Applicability"), (2, "1.3", "Scope")] + \
         [(2, "4.6", f"Rate part {n}") for n in range(15)] + [(4, "2.1", "Old cover"), (5, "7.7", "Guide rule")]
  conn.executemany("INSERT INTO extracted_requirements (document_id, clause_or_section, subject) VALUES (?,?,?)", rows)
  conn.execute("INSERT INTO extracted_criteria (document_id, clause_or_section, parameter) VALUES (2, '4.6', 'Rate')")
  conn.execute("INSERT INTO doc_tables (document_id, rows) VALUES (3, ?)", (json.dumps([
      ["RFI", "Question", "Response", "Status"], ["RFI-01", "May we do A?", "No.", "Closed"],
      ["RFI-02", "May we do B?", "Withdrawn by the contractor.", "Withdrawn"],
      ["RFI-03", "Is C needed?", "Yes.", "Closed"], ["RFI-04", "Is D open?", "", "Open"]]),))
  return conn


def workbook(register_rows, header=("req_id", "document", "clause", "requirement"), sheet="Register"):
  book = openpyxl.Workbook()
  book.active.title = "Summary"
  ws = book.create_sheet(sheet)
  ws.append(list(header))
  for row in register_rows:
    ws.append(list(row))
  data = io.BytesIO()
  book.save(data)
  return data.getvalue()


REGISTER = [("R1", "ALPHA STD Rev 2; OTHER-REF C-7", "2.1; 9.9", "cover"),
            ("R2", "ALPHA STD Rev 2", "3.1, 5.1-5.3", "depth and walls"),
            ("R3", "SPEC Beta Amd 0003", "Part 4", "rates"),
            ("R4", "RFI Log PRJ-0042", "RFI-03", "answer"),
            ("R5", "OTHER-REF Rev 2", "2.2", "not Alpha: a revision token alone names no document")]
TABLE_ONLY = ("R6", "ALPHA STD Rev 2", "Table 3-1", "a table number is no clause")


class RegisterGapTest(unittest.TestCase):

  def report(self, rows=REGISTER):
    return gap.register_gaps(database(), [("out/study.xlsx", workbook(rows))])

  def states(self, report):
    return {(k.doc, k.key): k.state for k in report.keys}

  def test_states(self):
    report = self.report()
    self.assertEqual(report.register, "study.xlsx / Register")
    self.assertEqual(report.register_rows, 5)
    s = self.states(report)
    alpha, beta, rfi = "ALPHA_STD_Rev2.pdf", "SPEC_Beta_Amd0003.pdf", "RFI_Log_PRJ-0042.xlsx"
    self.assertEqual(s[(alpha, "2.1")], "cited")
    self.assertEqual(s[(alpha, "3.1")], "cited")              # 3.1.4 counts as 3.1
    self.assertEqual(s[(alpha, "5.2")], "cited")              # inside the range 5.1-5.3
    self.assertEqual(s[(alpha, "2.2")], "uncited")            # cited for another document only
    self.assertEqual(s[(alpha, "1.1")], "uncited")
    self.assertEqual(s[(beta, "4.6")], "whole_part_only")     # Part 4 only
    self.assertEqual(s[(beta, "1.3")], "uncited")             # Part 4 does not hold Part 1
    self.assertEqual(s[(rfi, "RFI-03")], "cited")
    self.assertEqual(s[(rfi, "RFI-01")], "whole_part_only")   # the log cited, not this RFI
    self.assertNotIn((rfi, "RFI-02"), s)                      # withdrawn
    self.assertNotIn((rfi, "RFI-04"), s)                      # not answered
    self.assertFalse(any(k.doc in ("ALPHA_STD_Rev1.pdf", "GAMMA_Guide.pdf") for k in report.keys))

  def test_document_named_without_a_clause_is_broad(self):
    s = self.states(self.report(REGISTER + [TABLE_ONLY]))
    # "Table 3-1" is no clause: the row names the document only, so its uncited clauses become broad citations
    self.assertEqual(s[("ALPHA_STD_Rev2.pdf", "1.1")], "whole_part_only")
    self.assertEqual(s[("ALPHA_STD_Rev2.pdf", "2.2")], "whole_part_only")
    self.assertEqual(s[("ALPHA_STD_Rev2.pdf", "2.1")], "cited")

  def test_one_key_per_clause(self):
    keys = [k for k in self.report().keys if k.doc == "SPEC_Beta_Amd0003.pdf" and k.key == "4.6"]
    self.assertEqual(len(keys), 1)
    self.assertEqual(keys[0].rows, 16)   # 15 requirements and 1 criterion behind one key

  def test_gap_text_is_compact(self):
    text = self.report().text()
    self.assertIn("- ALPHA_STD_Rev2.pdf: not cited: 2.2 (Spacing); 1.1 (Applicability)", text)
    self.assertIn("- SPEC_Beta_Amd0003.pdf: not cited: 1.3 (Scope) | cited only as a whole Part or document: 4.6", text)
    self.assertIn("RFI-01 (May we do A?)", text)
    self.assertNotIn("2.1", text.split("ALPHA_STD_Rev2.pdf")[1].split("\n")[0].replace("2.2", ""))

  def test_no_register_table_no_check(self):
    report = gap.register_gaps(database(), [("out/costs.xlsx", workbook([("a", "b")], header=("item", "cost"),
                                                                          sheet="Costs"))])
    self.assertEqual(report.register, "")
    self.assertEqual(report.keys, [])

  def test_workbooks_in_a_zip(self):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
      z.writestr("study.xlsx", workbook(REGISTER))
      z.writestr("report.md", "text")
    found = gap.workbooks_in("out/package.zip", data.getvalue())
    self.assertEqual([name for name, _ in found], ["out/package.zip!study.xlsx"])
    self.assertEqual(gap.register_gaps(database(), found).register_rows, 5)

  def test_shared_connection_left_as_it_was(self):
    conn = database()
    gap.register_gaps(conn, [("out/study.xlsx", workbook(REGISTER))])
    self.assertIsNone(conn.row_factory)


def fake_report(state):
  report = gap.GapReport(register="study.xlsx / Register", register_rows=3)
  report.keys = [gap.Key(1, "A.pdf", "2.2", "clause", "Spacing", 1, state)]
  return report


class RegisterRoundTest(unittest.TestCase):
  """The loop's side: gaps go back to the worker once, what is left goes to the verifier; never a gate failure."""

  setUp, go = HarnessTest.setUp, HarnessTest.go

  def tearDown(self):
    harness.register_gaps = gap.register_gaps

  def test_off_by_default(self):
    calls = []
    harness.register_gaps = lambda *a: calls.append(1) or fake_report("uncited")
    self.go(Script(planner=[{"text": PLAN}], **DONE))
    self.assertEqual(calls, [])

  def test_gaps_go_back_once_then_to_the_verifier(self):
    harness.register_gaps = lambda *a: fake_report("uncited")
    write = {"tool_calls": [{"name": "write_file", "arguments": {"path": "output/result.md", "content": "Result: 42"}}]}
    script = Script(planner=[{"text": PLAN}], worker=[write, {"text": "done"}, {"text": "2.2: N/A: not a rule"}],
                    verifier_1=[{"text": "PASS"}])
    runner, _, model, records = self.go(script, register_check=True)
    workers = [s for s in model.sent if s["phase"] == "worker"]
    bounced = [m for m in workers[-1]["messages"] if m["role"] == "user"
               and str(m["content"]).startswith("The harness compared the register")]
    self.assertEqual(len(bounced), 1)
    self.assertIn("- A.pdf: not cited: 2.2 (Spacing)", bounced[0]["content"])
    review = next(s for s in model.sent if s["phase"] == "verifier_1")["messages"][1]["content"]
    self.assertIn("## Register coverage (from the harness)", review)
    self.assertIn("register check: 3 register rows; 1 clauses and RFIs, 1 not cited, 0 cited only as a whole Part",
                  runner.session.logs)
    self.assertTrue(all(g["passed"] for g in records if g["record"] == "gate"))   # never a gate failure
    self.assertFalse(any("Spacing" in line for line in runner.session.logs))       # counts only in the log

  def test_nothing_missing_nothing_sent(self):
    harness.register_gaps = lambda *a: fake_report("cited")
    _, _, model, _ = self.go(Script(planner=[{"text": PLAN}], **DONE), register_check=True)
    self.assertEqual(model.phases().count("worker"), 2)
    review = next(s for s in model.sent if s["phase"] == "verifier_1")["messages"][1]["content"]
    self.assertNotIn("Register coverage", review)

  def test_no_register_table_nothing_sent(self):
    harness.register_gaps = lambda *a: gap.GapReport()
    runner, _, model, _ = self.go(Script(planner=[{"text": PLAN}], **DONE), register_check=True)
    self.assertEqual(model.phases().count("worker"), 2)
    self.assertIn("register check: no register table in the deliverables", runner.session.logs)


if __name__ == "__main__":
  unittest.main()
