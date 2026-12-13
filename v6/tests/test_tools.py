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

"""PRD-6 acceptance tests for the tool layer, against a stand-in session (local folders) and a test memory."""

import asyncio
import json
import os
import shlex
import sys
import tempfile
import unittest

from v6.memory.entities import Document, Page, SearchQuery
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession
from v6.tools.layer import CAP_TOKENS, CHARS_PER_TOKEN, ToolLayer, openai_tools


class Task:
  """A task container stand-in: a task folder with an input file and an output folder, a scripts folder, and the
  tool layer over a memory holding one extracted document."""

  def __init__(self):
    base = tempfile.mkdtemp()
    self.root = os.path.join(base, "task")
    self.output = os.path.join(self.root, "output")
    self.scripts = os.path.join(base, "agent_mem")
    os.makedirs(self.output)
    os.makedirs(self.scripts)
    with open(os.path.join(self.root, "spec.txt"), "w") as f:
      f.write("original input")
    self.memory = Memory.open(os.path.join(base, "harness_mem"))
    doc = self.memory.add_document(Document(path="spec.pdf", kind="pdf", size=1, title="Spec"))
    for n in range(1, 8):
      self.memory.add_page(Page(document_id=doc, location=f"p{n}", heading=f"Section {n}",
                                text=f"Page {n} text. Clause 4.{n} limit {n * 10} kV."))
    session = LocalSession("x", self.root)
    self.layer = ToolLayer(session, self.memory, os.path.join(base, "harness_mem"), self.root, [self.output],
                           agent_mem_root=self.scripts)
    self.step = 0

  def call(self, name, **args):
    self.step += 1
    return asyncio.run(self.layer.call(name, args, self.step, f"c{self.step}"))


class ToolLayerTest(unittest.TestCase):

  def test_the_tool_list_is_fixed_and_identical_on_every_call(self):
    task = Task()
    first = json.dumps(openai_tools(task.layer.list_tools()))
    task.call("run", command="echo hi")
    self.assertEqual(json.dumps(openai_tools(task.layer.list_tools())), first)
    names = [t["function"]["name"] for t in json.loads(first)]
    self.assertEqual(names, ["run", "read", "search", "get", "list", "query", "look", "write", "scaffold", "record",
                             "plan", "check", "finish"])

  def test_a_result_over_the_cap_is_saved_in_full_with_a_preview(self):
    task = Task()
    result = task.call("run", command="python3 -c \"print('\\n'.join('line %d ' % i + 'x' * 80 for i in range(400)))\"")
    self.assertTrue(result.artifact_path)
    with open(result.artifact_path) as f:
      full = f.read()
    self.assertEqual(result.full_chars, len(full))
    self.assertLessEqual(len(result.preview), CAP_TOKENS * CHARS_PER_TOKEN)
    self.assertIn(f"{len(full):,} characters in total", result.preview)
    self.assertIn(result.artifact_path, result.preview)
    self.assertEqual(len(result.preview.splitlines()), 21)   # 20 lines and the note

  def test_a_failing_command_reports_its_error_and_the_error_is_opened_then_closed(self):
    task = Task()
    failed = task.call("run", command="python3 build.py")
    self.assertEqual(failed.status, "error")
    self.assertIn("exit code", failed.preview)
    self.assertEqual(task.memory.next_ready().item_id, "error-1")
    with open(os.path.join(task.root, "build.py"), "w") as f:
      f.write("print('built')")
    self.assertEqual(task.call("run", command="python3 build.py").status, "ok")
    self.assertIsNone(task.memory.next_ready())

  def test_a_command_over_its_time_limit_is_stopped_and_reported(self):
    task = Task()
    result = task.call("run", command="sleep 5", timeout_sec=1)
    self.assertEqual(result.status, "error")
    self.assertIn("time limit", result.preview)

  def test_read_pages_from_memory_and_lines_from_files(self):
    task = Task()
    pages = task.call("read", path="spec.pdf", pages="2-3").preview
    self.assertIn("--- p2 (Section 2)", pages)
    self.assertNotIn("Page 4", pages)
    self.assertIn("pages 1-5 of 7", task.call("read", path="spec.pdf", pages="1-40").preview)   # at most 5 pages
    self.assertIn("1: original input", task.call("read", path=os.path.join(task.root, "spec.txt")).preview)

  def test_search_get_list_and_query(self):
    task = Task()
    hits = task.call("search", words="4.3").preview
    self.assertIn("page-3", hits)
    self.assertIn("spec.pdf p3", task.call("get", id="page-3").preview)
    task.call("record", kind="requirement", fields={"rule": "limit", "quote": "limit 30 kV", "value": "30", "unit": "kV",
                                                     "source": {"document": "spec.pdf", "page": "3", "clause": "4.3"}})
    self.assertIn("req-1", task.call("list", kind="requirement").preview)
    self.assertIn("req-1", task.call("query", sql="SELECT id FROM requirements").preview)
    self.assertEqual(task.call("query", sql="DROP TABLE pages").status, "error")

  def test_write_goes_only_to_allowed_places_never_into_the_inputs(self):
    task = Task()
    self.assertEqual(task.call("write", path=os.path.join(task.output, "a.md"), content="# A").status, "ok")
    self.assertEqual(task.call("write", path=os.path.join(task.scripts, "s.py"), content="x = 1").status, "ok")
    refused = task.call("write", path=os.path.join(task.root, "spec.txt"), content="overwritten")
    self.assertEqual(refused.status, "error")
    with open(os.path.join(task.root, "spec.txt")) as f:
      self.assertEqual(f.read(), "original input")
    self.assertEqual(task.call("write", path=os.path.join(task.output, "../spec.txt"), content="x").status, "error")
    # A relative path is taken under the task's folder.
    self.assertEqual(task.call("write", path="output/b.md", content="# B").status, "ok")
    self.assertTrue(os.path.isfile(os.path.join(task.output, "b.md")))

  def test_record_accepts_a_sourced_quote_and_rejects_a_wrong_one(self):
    task = Task()
    ok = task.call("record", kind="fact", fields={"name": "limit", "value": "30", "unit": "kV", "quote": "limit 30 kV",
                                                  "source": {"document": "spec.pdf", "page": "p3"}})
    self.assertEqual(ok.preview, "recorded fact-1")
    bad = task.call("record", kind="fact", fields={"name": "limit", "value": "99", "quote": "limit 99 kV",
                                                   "source": {"document": "spec.pdf", "page": "p3"}})
    self.assertIn("quote not found", bad.preview)
    self.assertEqual(task.call("record", kind="deliverable", fields={"name": "/out/x.zip", "format": "zip"}).status, "ok")

  def test_plan_and_finish(self):
    task = Task()
    self.assertIn("next ready: plan-1", task.call("plan", action="add", fields={"text": "read the spec"}).preview)
    # In work, finish is refused until a deliverable is built and its check is clean.
    early = task.call("finish", final_message="too early")
    self.assertEqual((early.status, early.finished), ("error", False))
    self.assertIn("no deliverable is built", early.preview)
    report = os.path.join(task.output, "a.md")
    task.call("record", kind="precedence_none", fields={"reason": "one document"})
    task.call("record", kind="deliverable", fields={"name": report, "format": "md", "expected": {"sections": ["A"]}})
    task.call("write", path=report, content="# A\ntext")
    done = task.call("finish", final_message="All done.")
    self.assertTrue(done.finished)
    self.assertEqual(done.final_message, "All done.")

  def test_each_stretch_allows_its_own_tools(self):
    task = Task()
    # The plan step: no run or write, at most two pages a read, and no finish; refusals open no error.
    task.layer.set_stretch("plan", 0)
    self.assertIn("plan step does not run", task.call("run", command="echo hi").preview)
    self.assertEqual(task.call("write", path=os.path.join(task.output, "a.md"), content="x").status, "error")
    self.assertIn("pages 1-2 of 7", task.call("read", path="spec.pdf", pages="1-5").preview)
    self.assertEqual(task.call("finish").status, "error")
    self.assertEqual(task.memory.query("SELECT COUNT(*) FROM errors WHERE key = 'not allowed in this stretch'",
                                       1).rows, [[0]])
    # The review: no write; an added item is a fix item at the top, in the next round; finish ends it.
    task.layer.set_stretch("review", 1)
    self.assertEqual(task.call("write", path=os.path.join(task.output, "a.md"), content="x").status, "error")
    added = task.call("plan", action="add", fields={"text": "add the Costs section", "priority": 3})
    self.assertIn("[fix, pending, priority 500]", added.preview)
    self.assertEqual(task.memory.plan_item("plan-1").round, 2)
    self.assertTrue(task.call("finish").finished)

  def test_an_item_is_done_only_when_the_parts_it_serves_are_not_blank(self):
    task = Task()
    report = os.path.join(task.output, "a.md")
    task.call("record", kind="deliverable", fields={"name": report, "format": "md", "expected": {"sections": ["A"]}})
    task.call("plan", action="add", fields={"text": "write A", "serves": ["a.md#A", "final message"]})
    task.call("write", path=report, content="# A\n")
    refused = task.call("plan", action="update", id="plan-1", fields={"status": "done"})
    self.assertIn("not marked done: these parts it serves are still blank: a.md#A", refused.preview)
    self.assertEqual(task.memory.plan_item("plan-1").status, "in progress")
    task.call("write", path=report, content="# A\ntext under it\n")
    task.call("plan", action="update", id="plan-1", fields={"status": "done"})
    self.assertEqual(task.memory.plan_item("plan-1").status, "done")   # the final message is final assembly's

  def test_an_added_item_belongs_to_pass_1_in_the_draft_and_is_only_proposed_later(self):
    task = Task()
    task.layer.set_stretch("plan", 0, "draft")
    task.call("plan", action="add", fields={"text": "draft W01", "cap": 4, "pass_name": "round 9"})
    task.layer.set_stretch("work", 2, "round 2")
    task.call("plan", action="add", fields={"text": "refine W01"})
    task.layer.set_stretch("review", 2, "round 2")
    task.call("plan", action="add", fields={"text": "a finding is missing", "gap": "finding: two values disagree"})
    items = task.memory.plan_items()
    self.assertEqual([(i.text, i.pass_name, i.cap) for i in sorted(items, key=lambda i: i.item_id)],
                     [("draft W01", "draft", 4), ("refine W01", "", 0), ("a finding is missing", "", 0)])
    self.assertEqual(task.memory.plan_item("plan-3").gap, "finding: two values disagree")

  def test_final_assembly_changes_no_plan_and_always_hands_in(self):
    task = Task()
    task.layer.set_stretch("final", 1, "final assembly")
    self.assertIn("final assembly only assembles", task.call("plan", action="add", fields={"text": "x"}).preview)
    report = os.path.join(task.output, "a.md")
    task.call("record", kind="deliverable", fields={"name": report, "format": "md", "expected": {"sections": ["A"]}})
    done = task.call("finish", final_message="As far as it got.")      # the section is missing: accepted anyway
    self.assertTrue(done.finished)
    self.assertIn("finish accepted: handed in with", done.preview)

  def test_a_deliverable_entry_with_a_wrong_shape_is_refused_with_the_shape(self):
    task = Task()
    bad = task.call("record", kind="deliverable", fields={"name": "/out/x.xlsx", "format": "xlsx", "expected": {
        "sheets": {"Items": ["item_id"]}, "template_path": "t.xlsx"}})
    self.assertEqual(bad.status, "error")
    self.assertIn('sheets must be a list of {"name"', bad.preview)
    self.assertIn("unknown key 'template_path'", bad.preview)
    good = task.call("record", kind="deliverable", fields={"name": "/out/x.xlsx", "format": "xlsx", "expected": {
        "sheets": [{"name": "Items", "header": ["item_id"]}], "live_formulas": {"Items": ["total"]}}})
    self.assertEqual(good.status, "ok")

  def test_record_fixes_from_the_dec_2_run(self):
    task = Task()
    book = task.memory.add_document(Document(path="rates.xlsx", kind="xlsx", size=1, title="Rates"))
    task.memory.add_page(Page(document_id=book, location="sheet Rates", heading="Rates", text="Electrician 52.10 USD"))
    # Quotes sent as objects, and a workbook cited by page number (its first sheet).
    finding = task.call("record", kind="finding", fields={
        "conflict": "two rates", "correction": "the schedule's rate", "sources": [{"document": "spec.pdf", "page": 3}, {"document": "rates.xlsx", "page": 1}],
        "quotes": [{"quote": "limit 30 kV"}, {"quote": "52.10"}]})
    self.assertEqual(finding.preview, "recorded find-1")
    # An id on a new record, and wrong field names: told what to do.
    with_id = task.call("record", kind="work_item", id="C01", fields={"item_id": "C01"})
    self.assertIn("give an id only to update a record that exists", with_id.preview)
    wrong = task.call("record", kind="requirement", fields={"requirement": "x"})
    self.assertIn("a requirement takes: rule, source, quote, work_item", wrong.preview)

  def test_relative_paths_are_made_absolute_under_the_task_folder(self):
    from v6.tools.entities import ToolContext  # pylint: disable=import-outside-toplevel
    from v6.tools.paths import task_path  # pylint: disable=import-outside-toplevel
    ctx = ToolContext(session=None, memory=None, workspace="", task_root="/fs", task_folder="/fs/job")
    self.assertEqual(task_path(ctx, "output/a.xlsx"), "/fs/job/output/a.xlsx")
    self.assertEqual(task_path(ctx, "job/templates/t.xlsx"), "/fs/job/templates/t.xlsx")   # as the file list shows it
    self.assertEqual(task_path(ctx, "/other/b.md"), "/other/b.md")

  def test_a_clause_beside_the_source_is_moved_into_it(self):
    task = Task()
    ok = task.call("record", kind="requirement", fields={"rule": "limit", "quote": "limit 30 kV", "clause": "4.3",
                                                         "value": "30", "unit": "kV",
                                                         "source": {"document": "spec.pdf", "page": "p3"}})
    self.assertEqual(ok.preview, "recorded req-1")
    self.assertEqual(task.memory.query("SELECT clause FROM requirements", 1).rows, [["4.3"]])

  def test_a_requirement_needs_one_clause_never_a_range_or_a_list(self):
    task = Task()
    base = {"rule": "limit", "quote": "limit 30 kV", "source": {"document": "spec.pdf", "page": "p3"}}
    def record(**changes):
      fields = {**base, **changes, "source": {**base["source"], **changes.get("source", {})}}
      return task.call("record", kind="requirement", fields=fields).preview
    self.assertIn("needs its clause", record(value="30"))
    self.assertIn("never a range or a list", record(value="30", source={"clause": "4.7-4.14"}))
    self.assertIn("never a range or a list", record(value="30", source={"clause": "4.2, 4.3"}))
    self.assertEqual(record(source={"clause": "4.2"}), "recorded req-1")   # a value is the model's call, not checked
    self.assertEqual(record(value="30", unit="kV", applies_to=["W01", "W02"], source={"clause": "3-4.3"}),
                     "recorded req-2")
    self.assertEqual(task.memory.query("SELECT work_item FROM requirements WHERE id = 'req-2'", 1).rows,
                     [["W01, W02"]])

  def test_the_three_bugs_of_the_dec_9_run(self):
    task = Task()
    # A search limit given as text.
    self.assertEqual(task.call("search", words="kV", limit="2").status, "ok")
    # A page list in read.
    pages = task.call("read", path="spec.pdf", pages="2,4-5").preview
    self.assertTrue(pages.startswith("pages 2,4,5 of 7"))
    self.assertIn("Page 4", pages)
    self.assertNotIn("Page 3", pages)
    self.assertIn("[not read yet: pages 6,7]", task.call("read", path="spec.pdf", pages="1-7").preview)
    # applies_to on an update.
    task.call("record", kind="requirement", fields={"rule": "limit", "quote": "limit 30 kV", "value": "30",
                                                     "source": {"document": "spec.pdf", "page": "p3", "clause": "4.3"}})
    updated = task.call("record", kind="requirement", id="req-1", fields={"applies_to": "W02"})
    self.assertTrue(updated.preview.startswith("recorded req-1"), updated.preview)
    self.assertEqual(task.memory.query("SELECT work_item FROM requirements", 1).rows, [["W02"]])

  def test_errors_are_not_plan_items(self):
    task = Task()
    task.call("run", command="python3 missing.py")
    refused = task.call("plan", action="update", id="error-1", fields={"status": "done"})
    self.assertIn("errors are not plan items", refused.preview)
    task.call("plan", action="add", fields={"text": "read the spec"})
    with open(task.memory.write_views({}).state_path) as f:
      state = json.load(f)
    self.assertTrue(state["plan"]["next_ready"].startswith("plan-1"))
    self.assertEqual(len(state["open_errors"]), 1)

  def test_a_page_given_as_a_number_is_accepted(self):
    task = Task()
    ok = task.call("record", kind="fact", fields={"name": "limit", "value": "30", "unit": "kV", "quote": "limit 30 kV",
                                                  "source": {"document": "spec.pdf", "page": 3}})
    self.assertEqual(ok.preview, "recorded fact-1")

  def test_every_call_is_logged_as_an_action(self):
    task = Task()
    task.call("run", command="true")
    task.call("nonexistent")
    task.call("search", words="kV")
    rows = task.memory.query("SELECT tool, outcome FROM actions ORDER BY id", 10).rows
    self.assertEqual(rows, [["run", "ok"], ["nonexistent", "error"], ["search", "ok"]])

  def test_the_outbox_is_collected_after_every_run(self):
    task = Task()
    helper = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memory", "script_helper.py")
    script = (f"import importlib.util; s = importlib.util.spec_from_file_location('m', {helper!r}); "
              "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
              "m.note_fact('limit', 30, 'kV', 'spec.pdf', '3', 'limit 30 kV')")
    command = f"AGENT_MEM_DIR={shlex.quote(task.scripts)} {shlex.quote(sys.executable)} -c \"{script}\""
    result = task.call("run", command=command)
    self.assertIn("[memory outbox: 1 records added]", result.preview)
    self.assertEqual([h.item_id for h in task.memory.list_records(SearchQuery(kind="fact"))], ["fact-1"])
    self.assertTrue(os.path.exists(os.path.join(task.scripts, "memory_export.json")))


if __name__ == "__main__":
  unittest.main()
