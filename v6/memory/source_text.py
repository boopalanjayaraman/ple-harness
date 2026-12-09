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

"""The original words of a requirement, found by code on the cited page and stored word for word as source_text
(PRD-11 item 10, D-34: the model's rule is its own wording; attribution is exact). On Dec 9, 18 of 30 tool errors
were quotes whose page was right but whose words were not, or quotes left out.

How the passage is found, on the cited page of the cited document:
  1. A cell or row cited in a table ("cell": "B7" or "row 7"): of a workbook's sheet (page "sheet Rates"), or of a
     table intake extracted from a PDF page (page "p12 table 2", as search and get show it; PRD-11 item 18): that
     cell, or the row with its column names.
  2. A quote: the same words on the page, ignoring spacing, case, punctuation and number formats (9.5 % and 9.5
     percent; 1,200 and 1200; 8.50 and 8.5; a date with or without 00:00:00): the matching passage is stored.
  3. Not found exactly: the closest passage of the same length; stored when it is close enough (CLOSE_ENOUGH of its
     words in order) and holds every number in the quote (D-36). Otherwise the record is refused, showing the closest passages on that page, and on another page
     of the document where one matches better.
  4. No quote: the clause's own text on the page, from the clause number to the next clause number.
"""

from __future__ import annotations

import difflib
import json
import re
import sqlite3

from .entities import Requirement
from .source_check import find_document

CLOSE_ENOUGH = 0.8
SHOWN = 3
TOKEN = re.compile(r"[A-Za-z]+|\d+(?:[.,]\d+)*|%")
CLOCK = re.compile(r"\b00:00(?::00)?\b")
NEXT_CLAUSE = re.compile(r"\n\s*(?:\d+(?:[.\-]\d+)+|[A-Z]\.\d+)\s")


def tokens(text: str) -> list[tuple[str, int, int]]:
  """The text's words and numbers, normalised, with where each starts and ends in the text."""
  clocks = [m.span() for m in CLOCK.finditer(text)]
  out = []
  for match in TOKEN.finditer(text):
    if any(a <= match.start() < b for a, b in clocks):
      continue
    word = match.group()
    if word == "%":
      word = "percent"
    elif word[0].isdigit():
      number = word.replace(",", "")
      word = number.rstrip("0").rstrip(".") if "." in number else number.lstrip("0") or "0"
    else:
      word = word.lower()
    out.append((word, match.start(), match.end()))
  return out


def find_source_text(conn: sqlite3.Connection, requirement: Requirement) -> tuple[str, str]:
  """(the original words, "") or ("", why the record is refused)."""
  source = requirement.source
  doc_id, reason = find_document(conn, source.document)
  if doc_id is None:
    return "", reason

  # 1. A workbook cell or row.
  if source.cell.strip():
    return cell_text(conn, doc_id, source.page, source.cell)

  # 2. The cited page (a bare number is that page, else the document's n-th page).
  pages = conn.execute("SELECT location, text FROM pages WHERE document_id = ? ORDER BY id", (doc_id,)).fetchall()
  page = str(source.page).strip()
  wanted = f"p{page}" if page.isdigit() else page
  cited = next((p for p in pages if p[0] == wanted), None)
  if cited is None and page.isdigit() and 0 < int(page) <= len(pages):
    cited = pages[int(page) - 1]
  if cited is None:
    return "", f"page {source.page} not found in {source.document}"

  # 3. The quote's words, exactly or close enough; else the clause's own text.
  if requirement.quote.strip():
    return quote_text(requirement.quote, cited, pages)
  text = clause_text(cited[1], source.clause)
  if text:
    return text, ""
  return "", (f"no quote given, and clause {source.clause} was not found on {cited[0]}: give a quote, or a cell or "
              "row for a workbook")


def quote_text(quote: str, cited: tuple[str, str], pages: list[tuple[str, str]]) -> tuple[str, str]:
  """The passage on the cited page matching the quote, or the refusal with the closest passages."""
  wanted = [t[0] for t in tokens(quote)]
  if not wanted:
    return "", "the quote has no words to look for"
  # 1. The same words in order (after normalising).
  found = tokens(cited[1])
  words = [t[0] for t in found]
  for start in range(len(words) - len(wanted) + 1):
    if words[start:start + len(wanted)] == wanted:
      return cited[1][found[start][1]:found[start + len(wanted) - 1][2]], ""

  # 2. The closest passage of the same length: kept when close enough and every number in the quote is in it.
  # Decision (D-36): a one-word difference in a number still passes 80 % ("8 percent of direct cost" against
  # "9 percent of direct cost" is 83 %), so a close match must not change a number.
  best = closest(wanted, cited)
  missing = missing_numbers(wanted, best[1]) if best else []
  if best and best[0] >= CLOSE_ENOUGH and not missing:
    return best[1], ""

  # 3. Refused, with the closest passages here, and on another page if one matches better.
  why = (f"the quote's number {', '.join(missing)} is not in the closest passage; "
         if best and best[0] >= CLOSE_ENOUGH else "")
  shown = [f'"{p}" ({cited[0]})' for _, p in closest_list(wanted, cited)[:SHOWN]]
  elsewhere = [found + (p[0],) for p in pages if p[0] != cited[0] for found in [closest(wanted, p)] if found]
  better = max((e for e in elsewhere if e[0] > (best[0] if best else 0)), default=None, key=lambda e: e[0])
  if better:
    shown.append(f'"{better[1]}" ({better[2]}, a better match than the cited page)')
  return "", (f"quote not found on {cited[0]}; {why}the closest passages are: " + "; ".join(shown) +
              ". Record it again with the right words (or the right page)")


def missing_numbers(wanted: list[str], passage: str) -> list[str]:
  """The quote's numbers (normalised, as tokens gives them) that are not in the passage."""
  there = {t[0] for t in tokens(passage)}
  return [w for w in dict.fromkeys(wanted) if w[0].isdigit() and w not in there]


def closest_list(wanted: list[str], page: tuple[str, str]) -> list[tuple[float, str]]:
  """Every passage of the quote's length on the page, best first, without overlaps; each trimmed to the words that
  match, so a passage starts and ends on the quote's own words."""
  found = tokens(page[1])
  scored = []
  for start in range(0, max(len(found) - len(wanted) + 1, 1)):
    window = found[start:start + len(wanted)]
    if not window:
      continue
    matcher = difflib.SequenceMatcher(None, wanted, [t[0] for t in window])
    blocks = [b for b in matcher.get_matching_blocks() if b.size]
    if not blocks:
      continue
    first, last = window[blocks[0].b], window[blocks[-1].b + blocks[-1].size - 1]
    scored.append((matcher.ratio(), start, page[1][first[1]:last[2]]))
  scored.sort(key=lambda s: -s[0])
  chosen, used = [], set()
  for ratio, start, text in scored:
    if not any(abs(start - u) < len(wanted) for u in used):
      chosen.append((ratio, text))
      used.add(start)
  return chosen


def closest(wanted: list[str], page: tuple[str, str]) -> tuple[float, str] | None:
  found = closest_list(wanted, page)
  return found[0] if found else None


def clause_text(text: str, clause: str) -> str:
  """The clause's text: from its number on the page to the next clause number (at most 1,500 characters)."""
  clause = clause.strip()
  match = re.search(rf"(?:^|\n)\s*{re.escape(clause)}\b", text) if clause else None
  if not match:
    return ""
  rest = text[match.start():].lstrip()
  following = NEXT_CLAUSE.search(rest, len(clause))
  return rest[:following.start() if following else 1500].strip()[:1500]


def cell_text(conn: sqlite3.Connection, doc_id: int, page: str, cell: str) -> tuple[str, str]:
  """A table cell's value, or a row with its column names: a workbook sheet, or a table extracted from a PDF page."""
  # 1. The table: by its location as given ("p12 table 2", "sheet Rates"), else a sheet of that name.
  locations = [page.strip(), page.strip() if page.startswith("sheet ") else f"sheet {page.strip()}"]
  row = next((r for loc in locations for r in [conn.execute(
      "SELECT rows FROM doc_tables WHERE document_id = ? AND location = ?", (doc_id, loc)).fetchone()] if r), None)
  location = locations[0]
  if not row:
    tables = [r[0] for r in conn.execute("SELECT location FROM doc_tables WHERE document_id = ? ORDER BY id LIMIT 8",
                                         (doc_id,))]
    return "", f"no table {location!r} in this document; its tables include: {', '.join(tables) or 'none'}"
  table = json.loads(row[0] or "[]")
  ref = cell.strip()
  numbered = re.fullmatch(r"(?:row\s*)?(\d+)", ref, re.I)
  if numbered:
    n = int(numbered.group(1))
    if not 1 <= n <= len(table):
      return "", f"{location} has no row {n}"
    header = table[0] if table else []
    values = table[n - 1]
    pairs = [f"{header[i] if i < len(header) and n > 1 else ''}: {v}".lstrip(": ") for i, v in enumerate(values)
             if v not in (None, "")]
    return "; ".join(pairs), ""
  letters = re.fullmatch(r"([A-Za-z]+)(\d+)", ref)
  if not letters:
    return "", f"cell {cell!r} is not a cell (B7) or a row (row 7)"
  column = 0
  for letter in letters.group(1).upper():
    column = column * 26 + ord(letter) - 64
  r = int(letters.group(2))
  if r > len(table) or column > len(table[r - 1]) or table[r - 1][column - 1] in (None, ""):
    return "", f"{location}!{ref} is empty"
  return str(table[r - 1][column - 1]), ""
