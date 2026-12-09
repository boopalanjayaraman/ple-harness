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

"""The per-item scoring report (dev tooling only): for each scored task and each item, the text score, each check
with its result and message, the objective, whether the item counts, and for each item that failed a check or has a
low objective, the cause of each failure.

Never part of the submission, and nothing in it reaches the harness: it reads the grader's output files after a run
(verifier/metrics.json) and the deliverable the run left; it never reads grader code.

Decisions:
  - Everything comes from the grader's own per-item output (per_item in metrics.json): score, p, O_raw, O, the failed
    checks and a note per check. Its other per-item fields (P, G, A, costs) are shown as given, unnamed: the output
    does not say what they mean. The calibrated objective is given for the run only, not per item.
  - The output does not say which checks are hard; checks are shown by name as the grader gives them. Missing
    register rows are shown as their own failed check ("register"), from the item's register_missing list. A failed
    check with no per-item note that the run-level findings_found lists as false gets that as its message ("finding
    not found").
  - A cause is read from the check's note by these rules, in order (no rule, "unknown"):
      1. the item's id is not in the deliverable's item-id column, or the note says the item is not there:
         missing item;
      2. the note names an error (an exception or a file that will not open): format or structure;
      3. the note says missing, no, none or not in: missing value;
      4. the note compares two numbers ("A vs B"): wrong unit when one is about 100 or 1,000 times the other (within
         2%), else wrong value (numerical);
      5. the note gives a value against a limit ("T 2993/6000"): wrong value (numerical);
      6. the note says a choice is not allowed or not the best ("not permitted", "admissible False", "is not the
         lowest"): wrong choice (non-numerical), a category added for these, since none of the others fits;
      7. the note gives a design value the check rejected (a standalone number, as in "spacing 500 ft" or "conduit
         size 4.0"; not the digits inside an id like C01 or SS1-F1): wrong value (numerical);
    A check with no note is "unknown"; then, where the run's copied memory.db exists, the item's recorded requirement
    values are looked for in the item's rows of the deliverable, and any not found make it "missing value".
  - A low objective is O below LOW_OBJECTIVE; an item with one and no failed check gets one "unknown".
  - Register figures come from the output as given: the run's hard-requirement recall, rows filed and wrong rows,
    and each item's missing rows. A recall per item is shown only if the output gives one (it has not so far); it is
    never worked out from guesses about which requirements bind which item.
"""

from __future__ import annotations

import io
import json
import pathlib
import re
import sqlite3
import zipfile

from entities import CheckResult, ItemReport, RegisterFigures

LOW_OBJECTIVE = 0.5
CAUSES = ("missing item", "missing value", "wrong value (numerical)", "wrong unit", "wrong choice (non-numerical)",
          "format or structure", "unknown")
STANDALONE_NUMBER = r"(?<![\w.\-])\d+(?:\.\d+)?(?![\w\-])"   # 500, 4.21, 0.0; not the 1 of SS1-F1 or the 01 of C01
NUMBER = r"-?\d+(?:\.\d+)?"


def find_trials(run_dir: pathlib.Path) -> list[tuple[str, pathlib.Path]]:
  """Every graded trial under a run folder, as (task, trial folder); the task is the trial's name before "__"."""
  trials = sorted({m.parent.parent for m in run_dir.glob("**/verifier/metrics.json")})
  return [(t.name.split("__")[0], t) for t in trials]


def item_reports(task: str, trial: pathlib.Path) -> list[ItemReport]:
  """One report per item the grader scored, plus the deliverable's items it did not score."""
  metrics = json.loads((trial / "verifier" / "metrics.json").read_text())
  per_item = metrics.get("per_item") or {}
  rows = deliverable_rows(trial)
  memory = next(iter(sorted(trial.glob("agent/**/*.memory.db"))), None)
  reports = []

  # 1. Each graded item: its numbers and checks, as given.
  for item, given in per_item.items():
    report = ItemReport(task=task, item=item, graded=item in (metrics.get("items") or per_item), score=given.get("score"),
                        p=given.get("p"), objective_raw=given.get("O_raw"), objective=given.get("O"),
                        register_missing=len(given.get("register_missing") or []),
                        in_deliverable=(item in rows) if rows is not None else None,
                        other={k: v for k, v in given.items()
                               if k not in ("score", "p", "O_raw", "O", "failed", "register_missing", "notes")})
    notes, failed = given.get("notes") or {}, set(given.get("failed") or [])
    found = metrics.get("findings_found") or {}
    for name in list(notes) + sorted(failed - set(notes)):
      message = str(notes.get(name, "")) or ("finding not found (run-level findings_found)"
                                             if found.get(name) is False else "")
      report.checks.append(CheckResult(name=name, passed=name not in failed, message=message))
    if report.register_missing:
      report.checks.append(CheckResult(name="register", passed=False,
                                       message=f"{report.register_missing} register rows missing"))

    # 2. Causes, for an item that failed a check or has a low objective.
    failing = [c for c in report.checks if not c.passed]
    low = report.objective is not None and report.objective < LOW_OBJECTIVE
    for check in failing:
      check.cause = cause_of(check.message, report.in_deliverable)
    unexplained = [c for c in failing if c.cause == "unknown" and not c.message]
    if unexplained and memory is not None:
      report.fallback = compare_with_memory(memory, item, (rows or {}).get(item, []))
      if report.fallback.startswith("missing"):
        for check in unexplained:
          check.cause = "missing value"
    for check in failing:
      report.causes[check.cause] = report.causes.get(check.cause, 0) + 1
    if low and not failing:
      report.causes["unknown"] = 1
    reports.append(report)

  # 3. Items in the deliverable the grader did not score.
  for item in sorted(set(rows or {}) - set(per_item)):
    reports.append(ItemReport(task=task, item=item, graded=False, in_deliverable=True))
  return reports


def register_figures(trial: pathlib.Path) -> RegisterFigures:
  """The run's register figures from the grader's metrics.json."""
  metrics = json.loads((trial / "verifier" / "metrics.json").read_text())
  per_item = metrics.get("per_item") or {}
  return RegisterFigures(recall_hard=metrics.get("register_recall_hard"), rows_filed=metrics.get("register_rows_filed"),
                         wrong_rows=metrics.get("register_wrong_rows"),
                         missing_by_item={k: len(v.get("register_missing") or []) for k, v in per_item.items()},
                         per_item_recall=any("register_recall" in v for v in per_item.values()))


def register_line(task: str, figures: dict) -> str:
  """One line per task: the register as the grader read it."""
  recall = figures.get("recall_hard")
  return (f"Register, {task}: {figures.get('rows_filed', '-')} rows filed, recall of hard requirements "
          f"{'-' if recall is None else f'{recall:.0%}'}, {figures.get('wrong_rows', '-')} wrong rows; missing rows "
          "per item: " + ", ".join(f"{k} {v}" for k, v in (figures.get("missing_by_item") or {}).items())
          + ("" if figures.get("per_item_recall") else " (the grader's output gives no recall per item)"))


def cause_of(message: str, in_deliverable: bool | None) -> str:
  """A failed check's cause, from its note (rules 1-4 in the decisions above)."""
  text = message.strip()
  if in_deliverable is False or re.search(r"item not in", text, re.I):
    return "missing item"
  if not text:
    return "unknown"
  if re.search(r"\berror\b|exception|cannot (open|read|parse)", text, re.I):
    return "format or structure"
  if re.search(r"\bmissing\b|^no |\bnone\b|not in |not found", text, re.I):
    return "missing value"
  numbers = re.match(rf".*?({NUMBER}).*?\bvs\b.*?({NUMBER})", text)
  if numbers:
    a, b = (abs(float(n)) for n in numbers.groups())
    if a and b and any(abs(max(a, b) / min(a, b) / k - 1) <= 0.02 for k in (100, 1000)):
      return "wrong unit"
    return "wrong value (numerical)"
  if re.search(rf"{NUMBER}\s*/\s*{NUMBER}", text):
    return "wrong value (numerical)"
  if re.search(r"not permitted|admissible (true|false)|is not the lowest", text, re.I):
    return "wrong choice (non-numerical)"
  if re.search(STANDALONE_NUMBER, text):
    return "wrong value (numerical)"
  return "unknown"


def deliverable_rows(trial: pathlib.Path) -> dict[str, list[list[str]]] | None:
  """The deliverable workbook's rows by item id (any sheet whose first column is an item id), from the run's copy of
  the deliverables; None when no workbook is there or openpyxl is not installed (the VM's own Python)."""
  try:
    import openpyxl  # pylint: disable=import-outside-toplevel
  except ImportError:
    return None
  # 1. The workbook: in a zip, or on its own.
  data = None
  for path in sorted((trial / "deliverables").glob("**/*")):
    if path.suffix == ".zip":
      with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.endswith((".xlsx", ".xlsm"))), None)
        data = z.read(name) if name else None
    elif path.suffix in (".xlsx", ".xlsm"):
      data = path.read_bytes()
    if data:
      break
  if not data:
    return None

  # 2. Rows by item id.
  rows: dict[str, list[list[str]]] = {}
  book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False)
  for sheet in book.worksheets:
    values = list(sheet.iter_rows(values_only=True))
    if not values or re.sub(r"[\s_\-]+", "", str(values[0][0] or "")).lower() not in ("itemid", "item"):
      continue
    for row in values[1:]:
      if row and row[0] not in (None, ""):
        rows.setdefault(str(row[0]).strip(), []).append(["" if v is None else str(v) for v in row])
  return rows


def compare_with_memory(memory: pathlib.Path, item: str, rows: list[list[str]]) -> str:
  """The item's recorded requirement values, looked for in its rows of the deliverable."""
  connection = sqlite3.connect(f"file:{memory}?mode=ro", uri=True)
  try:
    values = [r[0] for r in connection.execute(
        "SELECT json_extract(fields, '$.value') FROM records WHERE kind = 'requirement' AND current = 1 "
        "AND work_item = ? AND json_extract(fields, '$.value') NOT IN ('', 'None')", (item,))]
  finally:
    connection.close()
  if not values:
    return f"no requirement with a value is recorded for {item} in memory"
  cells = " ".join(" ".join(r) for r in rows)
  missing = [v for v in values if str(v) not in cells]
  if missing:
    return f"missing: {len(missing)} of {len(values)} recorded requirement values for {item} are not in its rows"
  return f"all {len(values)} recorded requirement values for {item} are in its rows"


def cause_counts(reports: list[ItemReport]) -> dict[str, int]:
  """Failed checks by cause, over every item."""
  counts = {cause: 0 for cause in CAUSES}
  for report in reports:
    for cause, n in report.causes.items():
      counts[cause] += n
  return {cause: n for cause, n in counts.items() if n}


def items_markdown(reports: list[ItemReport]) -> str:
  """The per-item table, then each item's failed checks with their causes."""
  def number(value: float | None) -> str:
    return "-" if value is None else f"{value:.4g}"
  counts = cause_counts(reports)
  lines = ["Failed checks by cause: " + (", ".join(f"{c} {n}" for c, n in counts.items()) or "none"), "",
           "| task | item | counts | score | p | O_raw | O | checks failed | register rows missing | in deliverable | causes |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
  for r in reports:
    failed = sum(1 for c in r.checks if not c.passed)
    causes = ", ".join(f"{c} {n}" for c, n in r.causes.items()) or "-"
    present = "-" if r.in_deliverable is None else ("yes" if r.in_deliverable else "no")
    lines.append(f"| {r.task} | {r.item} | {'yes' if r.graded else 'no (not graded)'} | {number(r.score)} | "
                 f"{number(r.p)} | {number(r.objective_raw)} | {number(r.objective)} | {failed} of {len(r.checks)} | "
                 f"{r.register_missing} | {present} | {causes} |")
  for r in reports:
    failing = [c for c in r.checks if not c.passed]
    if not failing and not r.fallback:
      continue
    lines += ["", f"**{r.task} {r.item}**" + (f" (other fields as given: {r.other})" if r.other else "")]
    lines += [f"- {c.name}: {c.message or '(no message)'} -> {c.cause}" for c in failing]
    if r.fallback:
      lines.append(f"- memory comparison: {r.fallback}")
  return "\n".join(lines) + "\n"
