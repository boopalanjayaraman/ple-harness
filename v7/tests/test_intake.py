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
"""PRD-V7S-03 acceptance tests, offline (synthetic files, scripted model): Phase 0, prose in cells, the quote
verifier, bisect-on-truncation, overlap dedup, 1-hop promotion, precedence, vision payload, telemetry."""

import asyncio
import json
import os
import unittest

from v7.tests.fakes import (FakeModel, make_pdf, make_png, make_rfi_workbook, settings_for, temp_root,
                            user_text)
from v6.tests.local_session import LocalSession
from v7.intake.run import run_v7_intake
from v7.intake.verify import normalize, found
from v7.money import Meter

TASK = "Prepare a cable and conduit study for a made-up substation."


def run(coro):
  return asyncio.run(coro)


def answer(rows=None, **extra):
  base = {"requirements": [], "criteria": [], "project_info": [], "conflicts": [], "refs": []}
  base.update(rows or {})
  base.update(extra)
  return {"text": json.dumps(base)}


class Phase0Test(unittest.TestCase):

  def test_python_base_no_model_calls_and_unsupported_files(self):
    root = temp_root()
    work = os.path.join(root, "task")
    os.makedirs(work)
    make_pdf(os.path.join(work, "spec.pdf"), ["Section 1\nThe cable shall be rated 15 kV.", "",
                                               "Sheet E-101 drawing"], scanned=[2], drawing=[3])
    make_rfi_workbook(os.path.join(work, "rfi_log.xlsx"))
    make_png(os.path.join(work, "site_photo.png"), 300)
    make_png(os.path.join(work, "icon.png"), 16)
    for name in ("model.ifc", "plan.dwg", "notes.xyz"):
      with open(os.path.join(work, name), "w") as f:
        f.write("binary-ish content " * 50)
    session = LocalSession(TASK, work)
    model = FakeModel(lambda phase, req: self.fail(f"no model call expected, got {phase}"))
    settings = settings_for(root, stop_after_phase0=True)
    memory, result = run(run_v7_intake(session, settings, Meter(settings), model=model,
                                       stop_after_phase0=True))
    self.assertEqual(model.sent, [])
    unparsed = {r["path"]: r["extraction"] for r in memory.conn.execute("SELECT * FROM unparsed_files")}
    self.assertEqual(set(unparsed), {"model.ifc", "plan.dwg", "notes.xyz"})
    self.assertTrue(all(v.startswith("unsupported") for v in unparsed.values()))
    kinds = sorted(r["note"] for r in memory.conn.execute("SELECT note FROM images"))
    self.assertEqual(kinds, ["drawing_pdf", "scanned_page", "standalone_image"])   # the icon is skipped
    details = json.loads(memory.conn.execute("SELECT details FROM documents WHERE path = 'rfi_log.xlsx'")
                         .fetchone()[0])
    self.assertEqual(details["prose_candidates"][0]["columns"], ["Question", "Answer"])
    self.assertIn("estimate of Phases 1-4", result.summary)
    self.assertIn("v6_intake", result.telemetry[0].parts)
    self.assertIn("Phase 0 seconds by step", result.summary)
    self.assertTrue(os.path.exists(os.path.join(settings.memory_dir, "intake_summary.md")))
    # No duplicate temporary copies left in the memory folder: only the database, pictures and the summary files.
    self.assertEqual(sorted(os.listdir(settings.memory_dir)),
                     ["intake_summary.md", "memory.db", "page_imgs", "system_env.json"])


class FullIntakeTest(unittest.TestCase):
  """All phases with a scripted model on a small synthetic task."""

  def setUp(self):
    self.root = temp_root()
    self.work = os.path.join(self.root, "task")
    os.makedirs(self.work)

  def intake(self, handler, **changes):
    session = LocalSession(TASK, self.work)
    settings = settings_for(self.root, **changes)
    model = FakeModel(handler)
    meter = Meter(settings)
    memory, result = run(run_v7_intake(session, settings, meter, model=model))
    return memory, result, model

  def test_prose_in_cells_scanned_and_verified(self):
    make_rfi_workbook(os.path.join(self.work, "rfi_log.xlsx"))
    sent_scans = []

    def handler(phase, req):
      text = user_text(req)
      if phase == "triage":
        return {"text": json.dumps({"doc_type": "spreadsheet", "summary": "RFI log", "relevance": "yes",
                                    "prose_targets": [{"sheet": "RFI Log", "columns": ["Question", "Answer",
                                                                                       "Bogus"]}]})}
      if phase == "precedence":
        return {"text": json.dumps({"documents": [{"document_id": 1, "status": "current", "rank": 1}]})}
      if phase == "chunk_scan":
        sent_scans.append(text)
        return answer({"requirements": [{"page": None, "cell_ref": "RFI Log!R2C3", "subject": "conduit fill",
                                         "value": "40%", "unit": "%", "condition_or_exc":
                                         "unless the run is under 600 mm long",
                                         "verbatim_quote": "Conduit fill shall not exceed 40% unless the run is "
                                                           "under 600 mm long."}]})
      return {"text": "{}"}

    memory, _, _ = self.intake(handler)
    card = memory.conn.execute("SELECT prose_targets_json, scan_needed FROM triage_cards").fetchone()
    self.assertEqual(json.loads(card[0]), [{"sheet": "RFI Log", "columns": ["Question", "Answer"]}])
    self.assertEqual(card[1], 1)
    self.assertEqual(len(sent_scans), 1)
    # Only prose cells went to the scan: no numeric column values, no formulas.
    self.assertIn("RFI Log!R2C3", sent_scans[0])
    self.assertNotIn("1200", sent_scans[0])
    self.assertNotIn("=D2*2", sent_scans[0])
    row = memory.conn.execute("SELECT * FROM extracted_requirements").fetchone()
    self.assertEqual((row["source_kind"], row["cell_ref"], row["quote_verified"]), ("cell_prose", "RFI Log!R2C3", 1))
    self.assertIn("unless", row["condition_or_exc"])

  def test_bisect_on_truncation_and_overlap_dedup(self):
    pages = [f"Clause {n}.1 The value for item {n} shall be {n * 100} kW." for n in range(1, 6)]
    make_pdf(os.path.join(self.work, "spec.pdf"), pages)
    calls = []

    def handler(phase, req):
      text = user_text(req)
      if phase == "triage":
        return {"text": json.dumps({"doc_type": "spec", "relevance": "yes"})}
      if phase == "precedence":
        return {"text": json.dumps({"documents": [{"document_id": 1, "status": "governing", "rank": 1}]})}
      if phase == "chunk_scan":
        numbers = [int(n) for n in __import__("re").findall(r"=== page (\d+) ===", text)]
        calls.append(numbers)
        if len(numbers) > 2:   # a whole chunk: cut off at the output limit, so it is bisected
          return {"text": '{"requirements": [', "finish_reason": "length"}
        # every chunk reports page 3's clause: the overlap row must be kept once
        rows = [{"page": n, "subject": f"item {n}", "value": f"{n * 100}", "unit": "kW",
                 "verbatim_quote": f"The value for item {n} shall be {n * 100} kW."} for n in numbers]
        if 3 not in numbers:
          rows.append({"page": 3, "subject": "item 3", "value": "300", "unit": "kW",
                       "verbatim_quote": "The value for item 3 shall be 300 kW."})
        return answer({"requirements": rows})
      return {"text": "{}"}

    memory, result, _ = self.intake(handler, chunk_pages=4, chunk_overlap_pages=1)
    # Chunks [1-4] and [4-5]; [1-4] is cut off and split into [1-2] and [3-4].
    self.assertIn([1, 2, 3, 4], calls)
    self.assertIn([1, 2], calls)
    self.assertIn([3, 4], calls)
    scan = next(t for t in result.telemetry if t.phase == "chunk_scan")
    self.assertGreaterEqual(scan.retries_or_splits, 1)
    subjects = [r[0] for r in memory.conn.execute("SELECT subject FROM extracted_requirements ORDER BY page")]
    self.assertEqual(subjects, ["item 1", "item 2", "item 3", "item 4", "item 5"])   # page 3 and 4 once each
    self.assertEqual(memory.conn.execute("SELECT MIN(quote_verified) FROM extracted_requirements").fetchone()[0], 1)

  def test_one_hop_promotion(self):
    make_pdf(os.path.join(self.work, "main_spec.pdf"), ["Refer to the Cable Schedule Standard for sizes."])
    make_pdf(os.path.join(self.work, "cable_schedule_standard.pdf"), ["See the Grounding Annex for details."])
    make_pdf(os.path.join(self.work, "grounding_annex.pdf"), ["Ground rods shall be 3 m long."])
    scanned = []

    def handler(phase, req):
      text = user_text(req)
      if phase == "triage":   # the other two are typed as drawings: vision lane, not scanned in Wave 1
        return {"text": json.dumps({"doc_type": "spec" if "main_spec" in text else "drawing_pdf", "relevance": "yes"})}
      if phase == "precedence":
        ids = {c["path"]: c["document_id"] for c in json.loads(text.split("## Triage cards\n", 1)[1])}
        return {"text": json.dumps({"documents": [
            {"document_id": ids["main_spec.pdf"], "status": "governing", "rank": 1}]})}
      if phase == "chunk_scan":
        name = text.split("## Document\n", 1)[1].split(" ", 1)[0]
        scanned.append(name)
        if name == "main_spec.pdf":
          return answer(refs=[{"page": 1, "cited_name": "Cable Schedule Standard"}])
        if name == "cable_schedule_standard.pdf":
          return answer(refs=[{"page": 1, "cited_name": "Grounding Annex"}])
      return answer()

    memory, _, _ = self.intake(handler)
    self.assertEqual(scanned.count("main_spec.pdf"), 1)
    self.assertEqual(scanned.count("cable_schedule_standard.pdf"), 1)   # promoted: cited by a scanned file
    self.assertNotIn("grounding_annex.pdf", scanned)                     # two hops away: not scanned
    ids = {r["path"]: r["id"] for r in memory.conn.execute("SELECT id, path FROM documents")}
    refs = {r["cited_name"]: (r["resolved_doc_id"], r["promoted_for_scan"])
            for r in memory.conn.execute("SELECT * FROM extracted_refs")}
    self.assertEqual(refs["Cable Schedule Standard"], (ids["cable_schedule_standard.pdf"], 1))
    scope = memory.conn.execute("SELECT scan_scope FROM extracted_refs WHERE cited_name = 'Cable Schedule Standard'")
    self.assertEqual(scope.fetchone()[0], "all_pages")
    self.assertEqual(refs["Grounding Annex"], (ids["grounding_annex.pdf"], 0))

  def test_precedence_supersedes_older_revision_both_searchable(self):
    make_pdf(os.path.join(self.work, "spec_revA.pdf"), ["Revision A. Breaker rating 1200 A."])
    make_pdf(os.path.join(self.work, "spec_revB.pdf"), ["Revision B supersedes Revision A. Breaker rating 2000 A."])

    def handler(phase, req):
      if phase == "triage":
        return {"text": json.dumps({"doc_type": "spec", "relevance": "yes"})}
      if phase == "precedence":
        return {"text": json.dumps({"documents": [
            {"document_id": 1, "status": "superseded", "rank": None,
             "basis": {"document_id": 2, "page_or_clause": "p1", "quote": "Revision B supersedes Revision A."}},
            {"document_id": 2, "status": "governing", "rank": 1}]})}
      return answer()

    memory, _, _ = self.intake(handler)
    rows = {r["path"]: (r["status"], r["basis"]) for r in memory.conn.execute("SELECT path, status, basis "
                                                                               "FROM documents")}
    self.assertEqual(rows["spec_revA.pdf"][0], "superseded")
    self.assertIn("supersedes", json.loads(rows["spec_revA.pdf"][1])["quote"])
    self.assertEqual(memory.conn.execute("SELECT scan_needed FROM triage_cards WHERE document_id = 1").fetchone()[0],
                     0)
    hits = memory.conn.execute("SELECT COUNT(*) FROM pages_fts WHERE pages_fts MATCH 'breaker'").fetchone()[0]
    self.assertEqual(hits, 2)

  def test_kept_images_always_reach_vision_unparsed_stay_listed(self):
    make_png(os.path.join(self.work, "photo.png"), 300)
    make_png(os.path.join(self.work, "icon.png"), 16)
    with open(os.path.join(self.work, "model.ifc"), "w") as f:
      f.write("ISO-10303-21; made-up content " * 20)
    sent = []

    def handler(phase, req):
      sent.append(phase)
      if phase == "precedence":   # no standing given: the kept image is "unknown" and goes to vision
        return {"text": json.dumps({"documents": []})}
      if phase == "vision_pass":
        return {"text": json.dumps({"title": "PHOTO"})}
      return {"text": "{}"}

    memory, result, _ = self.intake(handler)
    self.assertNotIn("triage", sent)                  # images and unparsed files: cards from code
    self.assertEqual(sent.count("vision_pass"), 1)    # the photo, not the icon
    self.assertIn("## Unparsed files", result.summary)
    self.assertIn("model.ifc: unsupported", result.summary)

  def test_stop_after_phase2(self):
    make_pdf(os.path.join(self.work, "spec.pdf"), ["Clause 1. A value."])
    sent = []

    def handler(phase, req):
      sent.append(phase)
      if phase == "precedence":
        return {"text": json.dumps({"documents": [{"document_id": 1, "status": "governing", "rank": 1}]})}
      return {"text": json.dumps({"doc_type": "spec", "relevance": "yes"})}

    memory, result, _ = self.intake(handler, stop_after_phase2=True)
    self.assertEqual(sent, ["triage", "precedence"])
    self.assertEqual(memory.conn.execute("SELECT scan_needed FROM triage_cards").fetchone()[0], 1)
    self.assertEqual([t.phase for t in result.telemetry], ["python_base", "triage", "precedence"])
    self.assertIn("stopped after Phase 2", result.summary)

  def route_of(self, memory):
    return {r["path"]: (r["route_lane"], r["scan_needed"], r["vision_needed"]) for r in memory.conn.execute(
        "SELECT d.path, t.route_lane, t.scan_needed, t.vision_needed FROM documents d JOIN triage_cards t "
        "ON t.document_id = d.id")}

  def standing_handler(self, standings, doc_type="data", targets=None, scan=None):
    """Triage answers with doc_type (and prose targets by file), precedence with the given statuses by path; the
    chunk scan answers with scan(path, text) or nothing."""
    def handler(phase, req):
      text = user_text(req)
      if phase == "triage":
        name = text.split("name: ", 1)[1].split("\n", 1)[0]
        return {"text": json.dumps({"doc_type": doc_type, "relevance": "yes",
                                    "prose_targets": (targets or {}).get(name, [])})}
      if phase == "precedence":
        self.precedence_prompt = req["messages"][0]["content"]
        ids = {c["path"]: c["document_id"] for c in json.loads(text.split("## Triage cards\n", 1)[1])}
        return {"text": json.dumps({"documents": [{"document_id": ids[p], "status": st} for p, st in
                                                  standings.items()]})}
      if phase == "chunk_scan":
        name = text.split("## Document\n", 1)[1].split(" ", 1)[0]
        self.scanned.append(name)
        return scan(name, text) if scan else answer()
      if phase == "vision_pass":
        self.seen_pictures.append(user_text(req))
        return {"text": json.dumps({"title": "x"})}
      return {"text": "{}"}
    self.scanned, self.seen_pictures = [], []
    return handler

  def test_9_format_over_the_data_label(self):
    make_pdf(os.path.join(self.work, "supplier_quote.pdf"), ["Quote: 400 m of cable at $12.50 per m."])
    with open(os.path.join(self.work, "tree_survey.csv"), "w") as f:
      f.write("tree,dbh_in,remarks\nT1,14,Protect in place; root zone extends under the duct bank route.\n"
              "T2,22,Remove before trenching; arborist approval is required.\n")
    with open(os.path.join(self.work, "boring_b01.csv"), "w") as f:
      f.write("depth_ft,blows,moisture\n1,12,14.2\n2,15,13.8\n")
    handler = self.standing_handler({"supplier_quote.pdf": "current", "tree_survey.csv": "current",
                                     "boring_b01.csv": "current"},
                                    targets={"tree_survey.csv": [{"sheet": "p1", "columns": ["remarks"]}]})
    memory, _, _ = self.intake(handler)
    routes = self.route_of(memory)
    self.assertEqual(routes["supplier_quote.pdf"][:2], ("LLM_SCAN_FULL", 1))       # labelled "data", still scanned
    self.assertEqual(routes["tree_survey.csv"][:2], ("LLM_SCAN_PROSE_CELLS", 1))   # remarks only
    cells = memory.conn.execute("SELECT t.est_tokens FROM triage_cards t JOIN documents d ON d.id = t.document_id "
                                "WHERE d.path = 'tree_survey.csv'").fetchone()[0]
    self.assertEqual(cells, (len("Protect in place; root zone extends under the duct bank route.")
                             + len("Remove before trenching; arborist approval is required.")) // 4)
    self.assertEqual(routes["boring_b01.csv"][:2], ("PYTHON_INDEX_ONLY", 0))       # numbers stay with code
    self.assertEqual(sorted(self.scanned), ["supplier_quote.pdf", "tree_survey.csv"])

  def test_10_large_non_governing_cap(self):
    long_page = "\n".join("The reference describes general practice for duct banks and manholes." for _ in range(12))
    make_pdf(os.path.join(self.work, "main_spec.pdf"), ["Comply with the Duct Bank Reference Manual."])
    make_pdf(os.path.join(self.work, "duct_bank_reference_manual.pdf"), [long_page, long_page])

    def scan(name, text):
      return answer(refs=[{"page": 1, "cited_name": "Duct Bank Reference Manual"}]) if name == "main_spec.pdf" \
          else answer()
    handler = self.standing_handler({"main_spec.pdf": "governing", "duct_bank_reference_manual.pdf": "current"},
                                    doc_type="spec", scan=scan)
    memory, result, _ = self.intake(handler, max_auto_scan_tokens=200, max_governing_scan_tokens=400)
    self.assertEqual(self.route_of(memory)["duct_bank_reference_manual.pdf"][:2], ("FTS_ONLY_DEFER_TO_WAVE2", 0))
    self.assertEqual(self.scanned, ["main_spec.pdf"])          # cited by a Wave 1 file, still not scanned whole
    ref = memory.conn.execute("SELECT promoted_for_scan, scan_scope FROM extracted_refs").fetchone()
    self.assertEqual(tuple(ref), (0, "deferred:fts_only"))
    self.assertIn("## Deferred Large References (FTS5 Searchable)", result.summary)
    self.assertIn("duct_bank_reference_manual.pdf: 2 pages", result.summary)
    self.assertIn("cited by main_spec.pdf", result.summary)
    hits = memory.conn.execute("SELECT COUNT(*) FROM pages_fts WHERE pages_fts MATCH 'manholes'").fetchone()[0]
    self.assertGreater(hits, 0)                                 # searchable

  def test_10b_page_gate_for_non_governing(self):
    make_pdf(os.path.join(self.work, "criteria_reference.pdf"), [f"Page {n}." for n in range(1, 8)])
    handler = self.standing_handler({"criteria_reference.pdf": "current"}, doc_type="standard")
    memory, _, _ = self.intake(handler, max_auto_scan_pages=5)
    self.assertEqual(self.route_of(memory)["criteria_reference.pdf"][:2], ("FTS_ONLY_DEFER_TO_WAVE2", 0))

  def test_11_governing_ceiling(self):
    page = "\n".join("The contractor shall provide the duct bank as shown on the drawings." for _ in range(10))
    make_pdf(os.path.join(self.work, "spec_small.pdf"), [page, page])          # about 1,400 characters: 350 tokens
    make_pdf(os.path.join(self.work, "spec_large.pdf"), [page, page, page, page, page])
    handler = self.standing_handler({"spec_small.pdf": "governing", "spec_large.pdf": "governing"}, doc_type="spec")
    memory, _, _ = self.intake(handler, max_auto_scan_tokens=200, max_governing_scan_tokens=500)
    routes = self.route_of(memory)
    self.assertEqual(routes["spec_small.pdf"][0], "LLM_SCAN_FULL")             # over the general cap, governing
    self.assertEqual(routes["spec_large.pdf"][0], "FTS_ONLY_DEFER_TO_WAVE2")   # over the governing ceiling

  def test_12_xml_size_gate(self):
    with open(os.path.join(self.work, "rule_small.xml"), "w") as f:
      f.write("<part><p>Walls shall be sloped <i>not steeper</i> than 1.5:1 unless shored.</p></part>")
    with open(os.path.join(self.work, "rule_large.xml"), "w") as f:
      f.write("<part>" + "<p>Protective systems shall be designed by a registered engineer.</p>" * 40 + "</part>")
    handler = self.standing_handler({"rule_small.xml": "current", "rule_large.xml": "current"}, doc_type="standard")
    memory, _, _ = self.intake(handler, max_auto_scan_tokens=200)
    routes = self.route_of(memory)
    self.assertEqual(routes["rule_small.xml"][:2], ("LLM_SCAN_STRIPPED_TEXT", 1))
    self.assertEqual(routes["rule_large.xml"][:2], ("FTS_ONLY_DEFER_TO_WAVE2", 0))
    xml = memory.conn.execute("SELECT x.text FROM xml_text x JOIN documents d ON d.id = x.document_id "
                              "WHERE d.path = 'rule_small.xml'").fetchone()[0]
    self.assertIn("Walls shall be sloped\nnot steeper\nthan 1.5:1 unless shored.", xml)   # trailing text kept

  def test_13_revision_chain_and_vision_filter(self):
    make_pdf(os.path.join(self.work, "wage_determination_mod2.pdf"), ["Modification 2 rates.", "Sheet"], drawing=[2])
    make_pdf(os.path.join(self.work, "wage_determination_mod5.pdf"), ["Modification 5 rates."])
    make_png(os.path.join(self.work, "old_site_photo.png"), 300)
    handler = self.standing_handler({"wage_determination_mod2.pdf": "superseded",
                                     "wage_determination_mod5.pdf": "current", "old_site_photo.png": "superseded"},
                                    doc_type="data")
    memory, _, _ = self.intake(handler)
    self.assertIn("highest or latest number supersedes earlier ones", self.precedence_prompt)
    routes = self.route_of(memory)
    self.assertEqual(routes["wage_determination_mod2.pdf"], ("PYTHON_INDEX_ONLY", 0, 0))   # figure page skipped
    self.assertEqual(routes["old_site_photo.png"][2], 1)                                    # kept image still runs
    self.assertEqual(len(self.seen_pictures), 1)
    self.assertIn("old_site_photo.png", self.seen_pictures[0])

  def test_drawing_sheet_by_paths_whatever_its_text(self):
    # D-110: 200 vector paths and a long text layer (more than the old 1,500-character limit) is a drawing sheet.
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for n in range(200):
      page.draw_line((20 + n * 2, 20), (20 + n * 2, 400))
    for row in range(40):
      page.insert_text((30, 420 + row * 9), f"NOTE {row}: PIPE REACH {row} 18 IN RCP AT 0.50 % SLOPE, SEE PROFILE", fontsize=6)
    doc.new_page().insert_text((72, 72), "General notes only.")
    doc.save(os.path.join(self.work, "plan_sheet.pdf"))
    memory, _, _ = self.intake(self.standing_handler({"plan_sheet.pdf": "current"}, doc_type="spec"))
    row = memory.conn.execute("SELECT details FROM documents WHERE path = 'plan_sheet.pdf'").fetchone()
    self.assertEqual(json.loads(row["details"])["drawing_pages"], [1])
    self.assertEqual([r[0] for r in memory.conn.execute("SELECT page FROM images")], ["p1"])
    self.assertEqual(len(self.seen_pictures), 1)

  def test_drawing_pdf_label_reads_every_page(self):
    # D-110: a file triage labels drawing_pdf has every page read by vision, even text-only pages with few paths
    # (the Dec 19 estimate run's plan sheets: 0 to 29 paths, 1,200 to 4,100 characters each); not when irrelevant.
    make_pdf(os.path.join(self.work, "plans_c1_c3.pdf"), ["C-1 cover " * 200, "C-2 storm drain " * 150, "C-3 profile"])
    make_pdf(os.path.join(self.work, "old_plans.pdf"), ["L-1 landscape", "L-2 landscape"])
    memory, _, _ = self.intake(self.standing_handler({"plans_c1_c3.pdf": "governing", "old_plans.pdf": "irrelevant"},
                                                     doc_type="drawing_pdf"))
    routes = self.route_of(memory)
    self.assertEqual(routes["plans_c1_c3.pdf"][2], 1)
    self.assertEqual(routes["old_plans.pdf"][2], 0)
    self.assertEqual(len(self.seen_pictures), 3)
    self.assertTrue(all("plans_c1_c3.pdf" in seen for seen in self.seen_pictures))

  def test_resume_after_phase2_and_compare_chunk_size(self):
    pages = [f"Clause {n}. Item {n} shall be {n * 10} mm." for n in range(1, 13)]
    make_pdf(os.path.join(self.work, "spec.pdf"), pages)
    phases = []

    def handler(phase, req):
      phases.append(phase)
      if phase == "precedence":
        return {"text": json.dumps({"documents": [{"document_id": 1, "status": "governing", "rank": 1}]})}
      if phase.startswith("chunk_scan"):
        numbers = [int(n) for n in __import__("re").findall(r"=== page (\d+) ===", user_text(req))]
        return answer({"requirements": [{"page": n, "subject": f"item {n}", "value": f"{n * 10}", "unit": "mm",
                                         "verbatim_quote": f"Item {n} shall be {n * 10} mm."} for n in numbers]})
      return {"text": json.dumps({"doc_type": "spec", "relevance": "yes"})}

    # 1. A first run up to the routing; its database is what a dev run resumes from.
    first, _, _ = self.intake(handler, stop_after_phase2=True)
    saved = os.path.join(self.root, "saved.db")
    first.snapshot(saved)
    phases.clear()
    # 2. Resumed after Phase 2: no Phase 0, triage or precedence calls; the scan, vision and the comparison run.
    settings_root = os.path.join(self.root, "second")
    session = LocalSession(TASK, self.work)
    settings = settings_for(settings_root, resume_db=saved, resume_after="phase2", compare_chunk_pages=6,
                            compare_docs="spec.pdf", chunk_pages=20)
    memory, result = run(run_v7_intake(session, settings, Meter(settings), model=FakeModel(handler)))
    self.assertNotIn("triage", phases)
    self.assertNotIn("precedence", phases)
    self.assertEqual(phases.count("chunk_scan"), 1)        # 12 pages: one chunk at size 20
    self.assertEqual(phases.count("chunk_scan_6"), 3)      # pages 1-6, 6-11, 11-12 at size 6
    self.assertEqual(memory.conn.execute("SELECT COUNT(*) FROM extracted_requirements").fetchone()[0], 12)
    copy = __import__("sqlite3").connect(os.path.join(settings.memory_dir + "_chunk6", "memory.db"))
    self.assertEqual(copy.execute("SELECT COUNT(*) FROM extracted_requirements").fetchone()[0], 12)
    self.assertEqual([t.phase for t in result.telemetry], ["chunk_scan", "vision_pass", "chunk_scan_6"])

  def test_triage_prefix_is_task_first(self):
    make_pdf(os.path.join(self.work, "spec.pdf"), ["Clause 1. A value."])
    seen = []

    def handler(phase, req):
      if phase in ("triage", "precedence"):
        seen.append(req["messages"])
      if phase == "precedence":
        return {"text": json.dumps({"documents": []})}
      return {"text": "{}"}

    self.intake(handler)
    for messages in seen:
      self.assertEqual(messages[0]["role"], "system")
      self.assertTrue(messages[1]["content"].startswith(f"## Task\n{TASK}\n\n"))

  def test_vision_payload_and_telemetry(self):
    make_png(os.path.join(self.work, "one_line.png"), 300)
    seen = []

    def handler(phase, req):
      if phase == "precedence":
        return {"text": json.dumps({"documents": [{"document_id": 1, "status": "current"}]})}
      if phase == "vision_pass":
        seen.append(req["messages"])
        return {"text": json.dumps({"title": "ONE-LINE DIAGRAM", "callouts": [{"label": "T1", "text": "2 MVA"}],
                                    "summary": "a one-line diagram"})}
      return {"text": "{}"}

    memory, result, _ = self.intake(handler)
    self.assertEqual(len(seen), 1)
    # The prompt prefix is fixed (system prompt) and the user message starts with the task, so it can be cached.
    user = seen[0][-1]
    self.assertEqual(user["role"], "user")
    self.assertTrue(any(p.get("type") == "image_url" and p["image_url"]["url"].startswith("data:image/png;base64,")
                        for p in user["content"]))
    self.assertFalse(any(m["role"] == "tool" for m in seen[0]))
    note = memory.conn.execute("SELECT * FROM vision_notes").fetchone()
    self.assertEqual(note["title"], "ONE-LINE DIAGRAM")
    phases = [r["phase"] for r in memory.conn.execute("SELECT phase FROM intake_telemetry ORDER BY id")]
    self.assertEqual(phases, ["python_base", "triage", "precedence", "chunk_scan", "vision_pass"])
    vision = next(t for t in result.telemetry if t.phase == "vision_pass")
    self.assertEqual((vision.calls, vision.prompt_tokens, vision.cached_tokens, vision.output_tokens,
                      vision.thinking_tokens), (1, 1000, 100, 200, 50))
    self.assertGreater(vision.cost_usd, 0)
    self.assertIn("## Intake telemetry", result.summary)


class VerifierTest(unittest.TestCase):

  def test_normalized_matches(self):
    source = normalize("The fill shall not ex-\nceed 9.5 percent of 1,200 mm² at ≥ 40 °C – see note.")
    for quote in ("shall not exceed 0.095 of 1200 mm²", "not  exceed 9.5%  of 1,200",
                  "at >= 40 deg C - see note", "The fill shall ... 1200 mm²"):
      self.assertGreaterEqual(found(quote, source), 0, quote)
    self.assertEqual(found("shall not exceed 10% of 1,200", source), -1)

  def test_section_numbers_untouched(self):
    self.assertIn("3.2.1", normalize("See clause 3.2.1 for details."))


if __name__ == "__main__":
  unittest.main()
