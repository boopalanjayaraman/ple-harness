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

"""PRD-5 acceptance tests for working memory, with no model and no harness (synthetic documents only)."""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from v6.memory import bridges
from v6.memory.entities import (ActionEntry, AppAction, Decision, DeliverableEntry, Document, ErrorEntry, Fact,
                                Finding, Page, PlanChange, Precedence, PrecedenceNone, Requirement, SearchQuery, Source,
                                WorkItem)
from v6.memory.precedence_plan import FIRST_PRIORITY, seed_precedence_item
from v6.memory.fact_conflicts import fact_conflicts
from v6.memory.memory import Memory
from v6.tests.local_session import LocalSession

TEXT = "3-2.11 Cable Pulling Tension. The maximum pulling tension shall not exceed 0.008 lb/cmil\nof conductor area."


def memory_with_documents() -> tuple[Memory, str]:
  folder = os.path.join(tempfile.mkdtemp(), "agent_mem")
  memory = Memory.open(folder)
  doc = memory.add_document(Document(path="criteria/ufc/UFC_3-501-01.pdf", kind="pdf", size=10, title="UFC"))
  memory.add_page(Page(document_id=doc, location="p31", heading="3-2.11 Cable Pulling Tension", text=TEXT))
  memory.add_page(Page(document_id=doc, location="p32", heading="3-2.12 Sidewall", text="Sidewall bearing 500 lb/ft."))
  return memory, folder


def requirement(quote: str, page: str = "31", item: str = "C03") -> Requirement:
  return Requirement(rule="pulling tension limit", source=Source("UFC_3-501-01.pdf", page, "3-2.11"), quote=quote,
                     work_item=item, value="0.008", unit="lb/cmil")


class MemoryTest(unittest.TestCase):

  def test_open_creates_and_reopens(self):
    memory, folder = memory_with_documents()
    memory.add_record(requirement("shall not exceed 0.008 lb/cmil"))
    again = Memory.open(folder)
    self.assertEqual(again.get("req-1").fields["value"], "0.008")

  def test_a_quote_found_nowhere_in_its_document_is_rejected_with_the_reason(self):
    memory, _ = memory_with_documents()
    ok = memory.add_record(requirement("shall not   exceed 0.008 lb/cmil of conductor area"))   # spacing ignored
    self.assertTrue(ok.accepted)
    # On another page of the document: kept from the page it is on (D-36).
    wrong_page = memory.add_record(requirement("shall not exceed 0.008 lb/cmil", page="32"))
    self.assertTrue(wrong_page.accepted, wrong_page.reason)
    self.assertIn("not on the cited page", wrong_page.notes[0])
    nowhere = memory.add_record(requirement("bury the ducts under a meadow of wildflowers"))
    self.assertFalse(nowhere.accepted)
    self.assertIn("quote not found", nowhere.reason)
    no_doc = memory.add_record(Fact(name="x", value="1", source=Source("missing.pdf", "1"), quote="anything"))
    self.assertIn("document not found", no_doc.reason)

  def test_an_update_keeps_the_old_version(self):
    memory, _ = memory_with_documents()
    memory.add_record(requirement("shall not exceed 0.008 lb/cmil"))
    self.assertTrue(memory.update_record("req-1", {"status": "met"}).accepted)
    view = memory.get("req-1")
    self.assertEqual((view.fields["status"], view.history[0]["status"], view.history[0]["version"]), ("met", "open", 1))
    self.assertFalse(memory.update_record("req-1", {"quote": "not in the document"}).accepted)

  def test_search_by_words_and_by_each_filter(self):
    memory, _ = memory_with_documents()
    memory.add_record(requirement("shall not exceed 0.008 lb/cmil", item="C03"))
    memory.add_record(Fact(name="sidewall limit", value="500", unit="lb/ft", work_item="C05",
                           source=Source("UFC_3-501-01.pdf", "p32"), quote="Sidewall bearing 500 lb/ft."))
    kinds = {h.kind for h in memory.search(SearchQuery(words="pulling tension"))}
    self.assertEqual(kinds, {"page", "requirement"})
    self.assertEqual(memory.search(SearchQuery(words="3-2.11", kind="page"))[0].source,
                     "criteria/ufc/UFC_3-501-01.pdf p31")
    self.assertEqual([h.item_id for h in memory.search(SearchQuery(work_item="C05"))], ["fact-1"])
    self.assertEqual([h.item_id for h in memory.search(SearchQuery(kind="requirement", status="open"))], ["req-1"])
    self.assertEqual([h.item_id for h in memory.search(SearchQuery(clause="3-2.11"))], ["req-1"])
    self.assertEqual([h.item_id for h in memory.list_records(SearchQuery(document="UFC_3-501-01.pdf"))],
                     ["req-1", "fact-1"])

  def test_query_reads_and_refuses_to_write(self):
    memory, _ = memory_with_documents()
    memory.add_record(requirement("shall not exceed 0.008 lb/cmil"))
    rows = memory.query("SELECT id, json_extract(fields, '$.value') FROM requirements", 10)
    self.assertEqual(rows.rows, [["req-1", "0.008"]])
    self.assertIn("readonly", memory.query("DELETE FROM records", 10).error.replace(" ", ""))
    self.assertTrue(memory.query("SELECT * FROM pages", 1).capped)

  def test_the_plan_gives_the_right_next_item_and_errors_come_first(self):
    memory, _ = memory_with_documents()
    a = memory.plan(PlanChange("add", fields={"text": "extract rates", "priority": 1}))
    b = memory.plan(PlanChange("add", fields={"text": "price C03", "priority": 5, "depends_on": [a.item_id]}))
    memory.plan(PlanChange("add", fields={"text": "write report", "priority": 2}))
    self.assertEqual(memory.next_ready().text, "write report")   # b waits for a; then priority 2 > 1
    memory.plan(PlanChange("update", a.item_id, {"status": "done"}))
    self.assertEqual(memory.next_ready().item_id, b.item_id)
    memory.log_error(ErrorEntry(step=3, tool="run", key="python build.py", message="NameError"))
    self.assertEqual(memory.next_ready().item_id, "error-1")
    self.assertEqual(memory.resolve_errors("run", "python build.py", "fixed at step 4"), 1)
    self.assertEqual(memory.next_ready().item_id, b.item_id)

  def test_state_json_stays_under_1000_tokens_with_500_records_and_50_plan_items(self):
    memory, _ = memory_with_documents()
    for n in range(500):
      memory.add_record(WorkItem(item_id=f"W{n:03d}", kind="circuit", note="x" * 40))
    for n in range(50):
      memory.plan(PlanChange("add", fields={"text": f"step {n} " + "y" * 60, "status": "in progress"}))
    for n in range(30):
      memory.log_error(ErrorEntry(step=n, tool="run", key=str(n), message="z" * 100))
    views = memory.write_views({"calls": 40, "cost_usd": 1.2})
    self.assertLessEqual(views.state_tokens, 1000)
    with open(views.state_path) as f:
      self.assertIn("next_ready", f.read())

  def test_summary_is_capped(self):
    memory, _ = memory_with_documents()
    for n in range(300):
      memory.log_action(ActionEntry(step=n, call_id=str(n), tool="run", inputs_short="python x.py " * 5, outcome="ok"))
    views = memory.write_views({})
    self.assertLessEqual(views.summary_tokens, 610)

  def test_app_actions_and_deliverables(self):
    memory, _ = memory_with_documents()
    memory.log_app_action(AppAction(app="mail", action="send", target="a@x", content_short="RFI reply", step=4))
    self.assertEqual(memory.find_app_action("mail", "send", "a@x", "RFI reply").step, 4)
    self.assertIsNone(memory.find_app_action("mail", "send", "b@x", "RFI reply"))
    memory.set_deliverable(DeliverableEntry(name="output/submission.zip", format="zip", status="built"))
    self.assertEqual(memory.deliverables()[0].status, "built")

  def test_findings_check_every_quote(self):
    memory, _ = memory_with_documents()
    finding = Finding(conflict="tension 0.008 vs 500", correction="500 lb/ft", sources=[Source("UFC_3-501-01.pdf", "31"),
                                                                Source("UFC_3-501-01.pdf", "32")],
                      quotes=["0.008 lb/cmil", "Sidewall bearing 500 lb/ft"])
    self.assertTrue(memory.add_record(finding).accepted)
    finding.quotes[1] = "not there"
    self.assertIn("quote not found", memory.add_record(finding).reason)

  def test_a_checkpoint_restores_the_loop_state(self):
    memory, folder = memory_with_documents()
    memory.save_checkpoint({"step": 12, "conversation_file": "messages.jsonl"})
    self.assertEqual(Memory.open(folder).load_checkpoint()["step"], 12)

  def test_killing_the_process_mid_write_leaves_a_usable_database(self):
    folder = os.path.join(tempfile.mkdtemp(), "agent_mem")
    writer = ("import sys; sys.path.insert(0, sys.argv[2])\n"
              "from v6.memory.memory import Memory\nfrom v6.memory.entities import WorkItem\n"
              "m = Memory.open(sys.argv[1])\n"
              "for n in range(100000): m.add_record(WorkItem(item_id=f'W{n}', note='x' * 2000))\n")
    entry = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    proc = subprocess.Popen([sys.executable, "-c", writer, folder, entry])
    time.sleep(1.5)
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    check = sqlite3.connect(os.path.join(folder, "memory.db")).execute("PRAGMA integrity_check").fetchone()[0]
    self.assertEqual(check, "ok")
    memory = Memory.open(folder)
    self.assertGreater(len(memory.list_records(SearchQuery(kind="work_item", limit=5))), 0)

  def test_nothing_is_written_outside_the_memory_folder(self):
    memory, folder = memory_with_documents()
    memory.add_record(requirement("shall not exceed 0.008 lb/cmil"))
    memory.write_views({})
    memory.save_checkpoint({})
    parent = os.path.dirname(folder)
    self.assertEqual(os.listdir(parent), ["agent_mem"])

  def test_the_outbox_and_export_bridges(self):
    memory, _ = memory_with_documents()
    task_side = tempfile.mkdtemp()   # stands in for /tmp/agent_mem in the task container
    session = LocalSession("x", task_side)

    async def go():
      helper = await bridges.install_helper(session, root=task_side)
      script = (f"import sys; sys.path.insert(0, {os.path.dirname(helper)!r}); import agent_mem\n"
                "agent_mem.note_fact('tension limit', 0.008, 'lb/cmil', 'UFC_3-501-01.pdf', '31', '0.008 lb/cmil')\n"
                "agent_mem.note_fact('made up', 1, '', 'UFC_3-501-01.pdf', '31', 'not on that page')\n"
                "agent_mem.note_calculation('max pull', 4210, 'lb', ['fact-1'], 'calc.py', 'pull')\n")
      run = subprocess.run([sys.executable, "-c", script], env={**os.environ, "AGENT_MEM_DIR": task_side},
                           capture_output=True, text=True, check=False)
      self.assertEqual(run.returncode, 0, run.stderr)
      results = await bridges.collect_outbox(memory, session, root=task_side)
      await bridges.write_export(memory, session, root=task_side)
      return results
    results = asyncio.run(go())
    self.assertEqual(sorted(r.accepted for r in results), [False, True, True])
    self.assertEqual(os.listdir(os.path.join(task_side, "outbox")), [])
    with open(os.path.join(task_side, "memory_export.json")) as f:
      self.assertEqual(json.load(f)["facts"][0]["name"], "tension limit")



def memory_with_three_documents() -> Memory:
  """A standard that sets the order of precedence, a current criteria document, and its superseded revision."""
  memory = Memory.open(os.path.join(tempfile.mkdtemp(), "agent_mem"))
  pages = {"standards/IEDS_Rev3.pdf": "1.3 Order of precedence. This standard governs, then the UFCs. Rev 2 is superseded.",
           "criteria/UFC_3-550-01.pdf": "Minimum cover 30 in. Soil resistivity 90 C-cm/W.",
           "criteria/archive/UFC_3-550-01_2012.pdf": "Minimum cover 24 in. Soil resistivity 120 C-cm/W."}
  for path, text in pages.items():
    doc = memory.add_document(Document(path=path, kind="pdf", size=1))
    memory.add_page(Page(document_id=doc, location="p1", heading=path, text=text))
  return memory


def precedence(document, status, rank, quote="This standard governs, then the UFCs."):
  return Precedence(document=document, status=status, rank=rank, quote=quote,
                    source=Source("standards/IEDS_Rev3.pdf", "1", "1.3"))


def cover_fact(document, value, name="minimum cover"):
  return Fact(name=name, value=value, unit="in", source=Source(document, "1"), quote=f"Minimum cover {value} in")


class PrecedenceTest(unittest.TestCase):

  def setUp(self):
    self.memory = memory_with_three_documents()
    m = self.memory
    self.assertTrue(m.add_record(precedence("standards/IEDS_Rev3.pdf", "governing", 1)).accepted)
    self.assertTrue(m.add_record(precedence("criteria/UFC_3-550-01.pdf", "current", 2)).accepted)
    self.assertTrue(m.add_record(precedence("criteria/archive/UFC_3-550-01_2012.pdf", "superseded", None,
                                            quote="Rev 2 is superseded.")).accepted)

  def test_precedence_is_checked_and_set_on_the_document(self):
    m = self.memory
    row = m.conn.execute("SELECT status, rank, basis FROM documents WHERE path = 'criteria/UFC_3-550-01.pdf'").fetchone()
    self.assertEqual((row["status"], row["rank"], json.loads(row["basis"])["clause"]), ("current", 2, "1.3"))
    self.assertIn("needs a rank", m.add_record(precedence("criteria/UFC_3-550-01.pdf", "governing", None)).reason)

  def test_with_the_stage_prompts_a_current_document_needs_no_rank(self):
    m = self.memory
    self.assertIn("needs a rank", m.add_record(precedence("criteria/UFC_3-550-01.pdf", "current", None)).reason)
    m.solve_only = True                                        # V6_PLAN2: only governing documents are ranked
    self.assertTrue(m.add_record(precedence("criteria/UFC_3-550-01.pdf", "current", None)).accepted)
    self.assertIn("a governing document needs a rank",
                  m.add_record(precedence("criteria/UFC_3-550-01.pdf", "governing", None)).reason)
    self.assertIn("quote not found", m.add_record(precedence("criteria/UFC_3-550-01.pdf", "current", 2, "nope")).reason)
    self.assertIn("status must be", m.add_record(precedence("criteria/UFC_3-550-01.pdf", "best", 1)).reason)

  def test_search_lists_governing_documents_first_and_labels_superseded_ones(self):
    hits = self.memory.search(SearchQuery(words="cover", kind="page"))
    self.assertEqual([h.source for h in hits], ["criteria/UFC_3-550-01.pdf p1",
                                               "criteria/archive/UFC_3-550-01_2012.pdf p1 [SUPERSEDED]"])
    governing = self.memory.search(SearchQuery(words="UFCs", kind="page"))[0]
    self.assertTrue(governing.source.endswith("[GOVERNING]"))

  def test_recording_from_a_superseded_document_needs_a_confirmation(self):
    m = self.memory
    warned = m.add_record(cover_fact("criteria/archive/UFC_3-550-01_2012.pdf", "24"))
    self.assertFalse(warned.accepted)
    self.assertIn("superseded", warned.warning)
    self.assertTrue(m.add_record(cover_fact("criteria/archive/UFC_3-550-01_2012.pdf", "24"), confirmed=True).accepted)

  def test_recording_what_a_better_ranked_document_already_gives_needs_a_confirmation(self):
    m = self.memory
    m.conn.execute("UPDATE documents SET rank = 3, status = 'current' WHERE path LIKE '%2012.pdf'")
    self.assertTrue(m.add_record(cover_fact("criteria/UFC_3-550-01.pdf", "30")).accepted)
    warned = m.add_record(cover_fact("criteria/archive/UFC_3-550-01_2012.pdf", "24"))
    self.assertIn("ranks above", warned.warning)

  def test_two_values_for_one_fact_get_a_note_and_the_model_decides(self):
    # D-71: code compares and says so; it records no finding itself.
    m = self.memory
    m.conn.execute("UPDATE documents SET rank = 3, status = 'current' WHERE path LIKE '%2012.pdf'")
    m.add_record(cover_fact("criteria/archive/UFC_3-550-01_2012.pdf", "24"))
    result = m.add_record(cover_fact("criteria/UFC_3-550-01.pdf", "30"))
    self.assertTrue(result.accepted)
    self.assertEqual(result.notes, ["possible conflict with fact-1: 'minimum cover' is 24 (criteria/archive/"
                                    "UFC_3-550-01_2012.pdf) and 30 (criteria/UFC_3-550-01.pdf); record a finding, "
                                    "or a decision saying why they don't conflict, naming fact-1 and fact-2"])
    self.assertEqual(m.query("SELECT COUNT(*) FROM records WHERE kind = 'finding'", 1).rows, [[0]])
    # The same value written differently is no conflict (a third document gives "30.0 in").
    third = Fact(name="Minimum cover", value="30.0 in", unit="in ", source=Source("standards/IEDS_Rev3.pdf", "1"),
                 quote="This standard governs")
    self.assertEqual([n.split(":")[0] for n in m.add_record(third).notes], ["possible conflict with fact-1"])
    self.assertEqual(len(fact_conflicts(m.conn)), 2)
    # A decision naming both facts settles their pair.
    m.add_record(Decision(question="minimum cover", choice="30 in", reason="fact-1 is from the 2012 edition, which "
                          "fact-2's current edition replaces"))
    self.assertEqual([(c.first_id, c.second_id) for c in fact_conflicts(m.conn)], [("fact-1", "fact-3")])

  def test_check_needs_a_governing_document_or_a_precedence_none_decision(self):
    empty = memory_with_three_documents()
    self.assertFalse(empty.precedence_settled())
    empty.add_record(Decision(question="Which document has precedence?", choice="none", reason="an ordinary decision"))
    self.assertFalse(empty.precedence_settled())   # only the fixed kind counts
    self.assertTrue(empty.add_record(PrecedenceNone(reason="no document states an order")).accepted)
    self.assertTrue(empty.precedence_settled())
    self.assertTrue(self.memory.precedence_settled())

  def test_the_harness_seeds_precedence_as_the_first_plan_item(self):
    m = memory_with_three_documents()
    m.plan(PlanChange("add", fields={"text": "price the items", "priority": 50}))
    item = seed_precedence_item(m)
    self.assertEqual((item.priority, m.next_ready().item_id), (FIRST_PRIORITY, item.item_id))
    self.assertEqual(seed_precedence_item(m).item_id, item.item_id)   # once

  def test_a_snapshot_is_a_consistent_copy(self):
    path = os.path.join(tempfile.mkdtemp(), "copy.db")
    self.memory.snapshot(path)
    rows = sqlite3.connect(path).execute("SELECT COUNT(*) FROM documents WHERE status != 'unknown'").fetchone()[0]
    self.assertEqual(rows, 3)



class RecordFieldsTest(unittest.TestCase):

  def test_the_record_fields_text_names_every_field_of_every_kind(self):
    from v6.memory.memory import KINDS  # pylint: disable=import-outside-toplevel
    from v6.memory.record_fields import RECORD_FIELDS  # pylint: disable=import-outside-toplevel
    for kind, (cls, _, _) in KINDS.items():
      block = RECORD_FIELDS.split(f"- {kind}:")[1].split("\n- ")[0]
      for name in cls.__dataclass_fields__:
        self.assertIn(name, block, f"{kind}.{name}")


if __name__ == "__main__":
  unittest.main()
