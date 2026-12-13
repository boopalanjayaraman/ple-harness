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

"""PRD-13's parts below the loop, on synthetic memories and files: the budget (money, time, pass 1's ceiling), the
deliverable's blank parts, the gaps ranked for an improvement round and the items made from them, the findings list
written by code, and the fallback's report section."""

import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace

import openpyxl

from v6.deliverables.blank_parts import blank_parts
from v6.deliverables.check import check
from v6.deliverables.entities import (CheckProblem, CheckReport, DeliverableSpec, FindingsSpec, OutputSpec,
                                      RegisterSpec, SheetSpec)
from v6.deliverables.fallback_report import write_fallback_section
from v6.deliverables.findings import write_findings
from v6.deliverables.untraced import untraced_numbers
from v6.entities import LoopSettings
from v6.loop.budget import Budget
from v6.loop.gaps import GAP_TEXT, close_gone, closed_gaps, code_gaps, gap_items, rank_gaps
from v6.memory.entities import Calculation, Document, Fact, Finding, Page, PlanChange, Requirement, Source, WorkItem
from v6.memory.fact_conflicts import fact_conflicts
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession


class Clock:
  def __init__(self):
    self.now = 0.0

  def __call__(self):
    return self.now


def budget(limit: float = 15.0, spent: float = 0.0, time_left=None) -> tuple[Budget, Clock, SimpleNamespace]:
  models = SimpleNamespace(settings=SimpleNamespace(usd_limit=limit), spent=spent)
  models.dollars_spent = lambda: models.spent
  clock = Clock()
  return Budget(LoopSettings(), models, SimpleNamespace(time_left=lambda: time_left), clock), clock, models


class BudgetTest(unittest.TestCase):

  def test_pass_1s_ceiling_is_30_percent_of_the_money_and_10_more_for_the_overrun(self):
    run, _, models = budget(15.0)
    self.assertEqual((run.pass1_ceiling_usd(), run.pass1_calls()), (4.5, 112))
    models.spent = 4.6
    self.assertEqual((run.pass1_reached(), run.pass1_reached(overrun=True)), (True, False))
    models.spent = 6.0
    self.assertTrue(run.pass1_reached(overrun=True))
    self.assertFalse(budget(0.0, 99.0)[0].pass1_reached())              # no money limit: no ceiling

  def test_new_work_stops_at_4_h_15_min_and_final_assembly_by_4_5_h(self):
    run, clock, _ = budget()
    clock.now = 15299
    self.assertEqual((run.new_work_stop(0), run.final_stop()), ("", ""))
    clock.now = 15300
    self.assertEqual((run.new_work_stop(0), run.final_stop()), ("time limit", ""))
    clock.now = 16200
    self.assertEqual(run.final_stop(), "time limit")
    near, _, _ = budget(time_left=1400)                                   # the platform's deadline too near
    self.assertEqual(near.new_work_stop(0), "time limit")

  def test_final_assemblys_money_is_kept_back_from_new_work(self):
    run, _, models = budget(15.0)
    models.spent = 12.0                                                   # 100 calls: $0.12 a call
    self.assertAlmostEqual(run.final_reserve_usd(100), 8 * 0.12 * 2)
    self.assertEqual(run.new_work_stop(100), "")
    models.spent = 13.2
    self.assertEqual(run.new_work_stop(110), "cost limit")              # 15 - 13.2 < 8 calls at twice $0.12
    self.assertEqual(run.state(110).usd_left, 0.0)


class Files:
  """A memory and a task folder with a report and a workbook in its spec."""

  def __init__(self):
    base = tempfile.mkdtemp()
    self.root = os.path.join(base, "task")
    os.makedirs(os.path.join(self.root, "output"))
    self.memory = Memory.open(os.path.join(base, "mem"))
    self.session = LocalSession("x", self.root)
    self.report = os.path.join(self.root, "output", "report.md")
    self.book = os.path.join(self.root, "output", "study.xlsx")
    self.spec = DeliverableSpec(outputs=[
        OutputSpec(name=self.report, format="md", sections=["Summary", "Costs"]),
        OutputSpec(name=self.book, format="xlsx", sheets=[SheetSpec("Items", rows=[["W01"]]), SheetSpec("Notes")])])

  def write(self, path, text):
    with open(path, "w") as f:
      f.write(text)

  def workbook(self, items, notes):
    book = openpyxl.Workbook()
    book.active.title = "Items"
    for row in items:
      book.active.append(row)
    sheet = book.create_sheet("Notes")
    for row in notes:
      sheet.append(row)
    book.save(self.book)

  def blank(self):
    return asyncio.run(blank_parts(self.spec, self.session))


class BlankPartsTest(unittest.TestCase):

  def test_missing_files_leave_every_part_blank(self):
    self.assertEqual(Files().blank(), ["report.md#Summary", "report.md#Costs", "study.xlsx/Items", "study.xlsx/Notes"])

  def test_a_section_without_content_and_a_sheet_with_only_keys_or_placeholders_are_blank(self):
    files = Files()
    files.write(files.report, "# Report\n## Summary\nDone.\n## Costs\n")
    files.workbook([["item_id", "cost"], ["W01", "TBD"]], [["note"], ["checked"]])
    self.assertEqual(files.blank(), ["report.md#Costs", "study.xlsx/Items"])
    files.workbook([["item_id", "cost"], ["W01", 1200]], [["note"], ["checked"]])
    self.assertEqual(files.blank(), ["report.md#Costs"])


class GapsTest(unittest.TestCase):

  def setUp(self):
    self.files = Files()
    self.memory = self.files.memory
    doc = self.memory.add_document(Document(path="spec.pdf", kind="pdf", size=1, title="Spec"))
    self.memory.add_page(Page(document_id=doc, location="p1", heading="", text="Cover at least 36 in. Depth 8 ft."))

  def add(self, **fields):
    return self.memory.plan(PlanChange("add", fields={"kind": "work", "pass_name": "draft", "cap": 5, **fields}))

  def test_gaps_are_ranked_in_the_prds_order_code_first(self):
    # A failed hard requirement, a blocking check problem, a proposal naming a finding, an unfinished item.
    result = self.memory.add_record(Requirement(rule="cover", quote="Cover at least 36 in", work_item="W01",
                                                source=Source(document="spec.pdf", page="p1", clause="1")))
    self.memory.update_record(result.record_id, {"status": "failed"})
    self.add(text="a missing finding", pass_name="", kind="fix", gap="finding: two depths disagree")
    stopped = self.add(text="draft W02")
    self.memory.plan_update(stopped.item_id, {"status": "blocked", "note": "stopped: call cap"})
    report = CheckReport(problems=[CheckProblem("study.xlsx", "formula not live", "Items!B2"),
                                   CheckProblem("report.md", "missing section", "Costs"),
                                   CheckProblem("memory", "cited clause not recorded", "2 cited clauses",
                                                blocking=False)])
    code = code_gaps(self.memory, self.files.spec, report, ["report.md#Costs"])
    ranked = rank_gaps(self.memory, code)
    self.assertEqual([g.kind for g in ranked], ["blank part", "unfinished item", "hard requirement",
                                                "hard requirement", "finding"])
    self.assertIn("W01 fails 1 hard requirements: req-1", ranked[2].why)
    self.assertEqual(ranked[4].item_id, "plan-1")
    self.assertNotIn("register", [g.kind for g in ranked])              # no register in the spec: no register gaps

  def test_the_top_gaps_become_capped_items_and_a_gap_worked_twice_is_left_out(self):
    stopped = self.add(text="draft W02")
    self.memory.plan_update(stopped.item_id, {"status": "blocked", "calls_used": 5})
    code = code_gaps(self.memory, self.files.spec, CheckReport(), ["report.md#Costs"])
    ranked = rank_gaps(self.memory, code)
    chosen = gap_items(self.memory, ranked, 1, 3, 15)
    made, reopened = chosen
    self.assertEqual((made.text, made.cap, made.pass_name, made.serves, made.gap),
                     (GAP_TEXT + "report.md#Costs is blank or on placeholders", 15, "round 1", ["report.md#Costs"],
                      "blank part: report.md#Costs is blank or on placeholders"))
    self.assertEqual((reopened.item_id, reopened.cap, reopened.carried, reopened.status), ("plan-1", 20, 1, "pending"))
    # Stopped again after being carried once (D-41): neither is ranked again; the code gap's item is reused.
    self.memory.plan_update("plan-1", {"status": "blocked"})
    self.memory.plan_update(made.item_id, {"status": "blocked"})
    again = rank_gaps(self.memory, code_gaps(self.memory, self.files.spec, CheckReport(), ["report.md#Costs"]))
    self.assertEqual([(g.kind, g.item_id) for g in again], [("blank part", made.item_id)])
    self.memory.plan_update(made.item_id, {"carried": 1})
    self.assertEqual(rank_gaps(self.memory, code_gaps(self.memory, self.files.spec, CheckReport(),
                                                      ["report.md#Costs"])), [])

  def test_with_a_register_each_recording_group_is_a_gap_until_a_round_item_records_it(self):
    spec = self.files.spec
    spec.outputs[1].register = RegisterSpec(file=self.files.book, sheet="Register", columns=["req_id"])
    key = self.add(text="key requirements", outputs=["requirements: design criteria, methods"], status="done")
    groups = [g.why for g in code_gaps(self.memory, spec, CheckReport(), []) if g.kind == "register"]
    self.assertEqual(groups, ["requirements: design criteria not recorded yet",       # pass 1's item doesn't count
                              "requirements: project documents not recorded yet", "requirements: methods not recorded yet",
                              "requirements: cost basis not recorded yet",            # the Costs section prices
                              "requirements: governance not recorded yet"])
    made = gap_items(self.memory, rank_gaps(self.memory, code_gaps(self.memory, spec, CheckReport(), [])), 1, 1, 15)[0]
    self.memory.plan_update(made.item_id, {"status": "done"})
    after = [g.why for g in code_gaps(self.memory, spec, CheckReport(), []) if g.kind == "register"]
    self.assertNotIn("requirements: design criteria not recorded yet", after)
    self.assertEqual(key.pass_name, "draft")

  def test_a_reopened_draft_item_keeps_its_pass(self):
    stopped = self.add(text="draft W02")
    self.memory.plan_update(stopped.item_id, {"status": "blocked"})
    reopened = gap_items(self.memory, rank_gaps(self.memory, []), 1, 3, 15)[0]
    self.assertEqual((reopened.pass_name, reopened.round, reopened.kind), ("draft", 1, "fix"))

  def test_a_gap_is_closed_when_code_no_longer_finds_it_or_its_item_is_done(self):
    proposal = self.add(text="add the costs", pass_name="", kind="fix", gap="report: no costs")
    before = rank_gaps(self.memory, code_gaps(self.memory, self.files.spec, CheckReport(), ["report.md#Costs"]))
    gap_items(self.memory, before, 1, 3, 15)
    self.assertEqual(closed_gaps(before, self.memory, code_gaps(self.memory, self.files.spec, CheckReport(),
                                                                ["report.md#Costs"])), 0)
    self.memory.plan_update(proposal.item_id, {"status": "done"})
    after = code_gaps(self.memory, self.files.spec, CheckReport(), [])
    self.assertEqual(closed_gaps(before, self.memory, after), 2)
    self.assertEqual(close_gone(self.memory, after), 1)                  # the blank part's item, closed by code
    made = next(i for i in self.memory.plan_items() if i.text.startswith(GAP_TEXT))
    self.assertEqual((made.status, made.note), ("done", "the gap is closed"))


class UntracedNumbersTest(unittest.TestCase):

  def setUp(self):
    self.files = Files()
    self.memory = self.files.memory
    doc = self.memory.add_document(Document(path="spec.pdf", kind="pdf", size=1, title="Spec"))
    self.memory.add_page(Page(document_id=doc, location="p1", heading="", text="Cover at least 36 in. Rate 52.10 USD."))
    self.memory.add_record(WorkItem(item_id="W01"))
    self.memory.add_record(Requirement(rule="cover", quote="Cover at least 36 in", work_item="W01", value="36",
                                       source=Source(document="spec.pdf", page="p1", clause="1")))
    self.memory.add_record(Calculation(name="W01 cost", result="1203.46", unit="USD", script="cost.py",
                                       work_item="W01"))

  def untraced(self, spec=None):
    return asyncio.run(untraced_numbers(spec or self.files.spec, self.memory, self.files.session,
                                        os.path.join(self.files.root, "mem")))

  def test_numbers_no_record_holds_are_untraced_by_work_item(self):
    # 1203.5 is the calculation rounded; 36 is the requirement's value; 250 and 65000 came from nowhere (52.10 is
    # in a page and a quote, which don't count); the formula cell and the zero are left out.
    self.files.workbook([["item_id", "cover_in", "cost", "hours", "total", "spares"],
                         ["W01", 36, 1203.5, 250, "=C2+D2", 0], ["note", 65000, 52.1]], [["note"], ["checked"]])
    self.memory.add_record(Requirement(rule="rate", quote="Rate 52.10 USD", source=Source(document="spec.pdf",
                                                                                         page="p1", clause="2")))
    self.assertIn(("Items!C3", 52.1), [(n.location, n.value) for n in self.untraced()])   # a quote alone: untraced
    self.memory.add_record(Fact(name="rate", value="52.10", unit="USD", quote="Rate 52.10 USD",
                                source=Source(document="spec.pdf", page="p1")))
    found = self.untraced()
    self.assertEqual([(n.location, n.value, n.work_item) for n in found],
                     [("Items!D2", 250.0, "W01"), ("Items!B3", 65000.0, "")])   # 52.1 is the fact's value

  def test_the_templates_own_numbers_and_codes_sheets_are_left_out(self):
    template = os.path.join(self.files.root, "template.xlsx")
    book = openpyxl.Workbook()
    book.active.title = "Items"
    book.active.append(["item_id", "hours"])
    book.active.append(["W01", 250])
    book.save(template)
    spec = DeliverableSpec(outputs=[OutputSpec(name=self.files.book, format="xlsx", template=template,
                                               sheets=[SheetSpec("Items"), SheetSpec("Notes")],
                                               register=RegisterSpec(file=self.files.book, sheet="Notes"))])
    self.files.workbook([["item_id", "hours"], ["W01", 250]], [["value"], [999]])
    self.assertEqual(self.untraced(spec), [])

  def test_gaps_rank_untraced_numbers_then_findings_then_the_register(self):
    spec = self.files.spec
    spec.outputs[1].register = RegisterSpec(file=self.files.book, sheet="Register", columns=["req_id"])
    self.memory.add_record(Fact(name="pickup", value="560", unit="A", work_item="W01", quote="Rate 52.10 USD",
                                source=Source(document="spec.pdf", page="p1")))
    other = self.memory.add_document(Document(path="schedule.pdf", kind="pdf", size=1, title="Schedule"))
    self.memory.add_page(Page(document_id=other, location="p1", heading="", text="Pickup 640 A."))
    self.memory.add_record(Fact(name="Pickup", value="640", unit="A", work_item="W01", quote="Pickup 640 A",
                                source=Source(document="schedule.pdf", page="p1")))
    self.files.workbook([["item_id", "hours"], ["W01", 250]], [["note"], ["x"]])
    code = code_gaps(self.memory, spec, CheckReport(), [], self.untraced(), fact_conflicts(self.memory.conn))
    ranked = rank_gaps(self.memory, code)
    self.assertEqual([g.kind for g in ranked][:3], ["untraced number", "finding", "register"])
    self.assertIn("W01: 1 numbers in the deliverable that no calculation or fact produced", ranked[0].why)
    self.assertIn("study.xlsx Items!B2 = 250", ranked[0].why)
    self.assertEqual(ranked[0].work_item, "W01")
    self.assertIn("possible finding: 'pickup' is 560 A in spec.pdf (fact-1) and 640 A in schedule.pdf (fact-2)",
                  ranked[1].why)


class FindingsAndFallbackTest(unittest.TestCase):

  def setUp(self):
    self.files = Files()
    memory = self.files.memory
    doc = memory.add_document(Document(path="specs/spec.pdf", kind="pdf", size=1, title="Spec", revision="C"))
    memory.add_page(Page(document_id=doc, location="p1", heading="", text="Depth 8 ft. Depth 9 ft on sheet 2."))
    memory.add_record(Finding(conflict="depth 8 ft or 9 ft", correction="9 ft",
                              sources=[Source(document="specs/spec.pdf", page="p1", clause="Table 2")],
                              quotes=["Depth 8 ft"], decision="9 ft", reason="the later sheet"))

  def test_the_findings_sheet_is_written_by_code_with_its_columns_by_name(self):
    findings = os.path.join(self.files.root, "output", "findings.xlsx")
    spec = DeliverableSpec(outputs=[OutputSpec(name=findings, format="xlsx", findings=FindingsSpec(
        file=findings, sheet="Findings", columns=["Finding ID", "Description", "Source", "Resolution", "Owner"]))])
    result = asyncio.run(write_findings(spec, self.files.memory, self.files.session))
    self.assertEqual((result.rows, result.note), (1, ""))
    rows = list(openpyxl.load_workbook(findings)["Findings"].iter_rows(values_only=True))
    self.assertEqual(rows[1], ("find-1", "depth 8 ft or 9 ft", "spec.pdf, Rev C", "9 ft", None))

  def test_every_findings_column_is_filled_from_the_record(self):
    # Run18 fix 1: the task's columns: the file name with its revision, the page with its clause, defect, correction.
    findings = os.path.join(self.files.root, "output", "findings.xlsx")
    spec = DeliverableSpec(outputs=[OutputSpec(name=findings, format="xlsx", findings=FindingsSpec(
        file=findings, sheet="Findings", columns=["finding_id", "document", "location", "defect", "correction"]))])
    asyncio.run(write_findings(spec, self.files.memory, self.files.session))
    rows = list(openpyxl.load_workbook(findings)["Findings"].iter_rows(values_only=True))
    self.assertEqual(rows[1], ("find-1", "spec.pdf, Rev C", "p1, Table 2", "depth 8 ft or 9 ft", "9 ft"))
    report = asyncio.run(check(spec, self.files.session, self.files.memory))
    self.assertNotIn("findings row incomplete", [p.kind for p in report.problems])

  def test_the_fallback_section_lists_findings_assumptions_and_what_wasnt_done(self):
    memory = self.files.memory
    memory.plan(PlanChange("add", fields={"text": "draft W01", "status": "blocked", "note": "stopped: call cap"}))
    self.files.write(self.files.report, "# Report\n## Summary\nDraft.\n")
    result = asyncio.run(write_fallback_section(self.files.spec, memory, self.files.session))
    self.assertEqual(result.file, self.files.report)
    with open(self.files.report) as f:
      text = f.read()
    self.assertIn("## Summary\nDraft.\n\n## Run notes (written by code at hand-in)", text)
    self.assertIn("- find-1: depth 8 ft or 9 ft. Used: 9 ft.", text)
    self.assertIn("### Assumptions\n- draft W01: stopped: call cap", text)
    self.assertIn("### Not done\n- draft W01 (blocked)", text)


if __name__ == "__main__":
  unittest.main()
