"""v6's offline tests (no model calls). Run them in the entry's own environment, from the entry's folder:

  uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s v6/tests -t .

The tests need the entry's pinned packages (openpyxl, pymupdf, python-docx, xlrd, openai, from requirements.txt) and
Python 3.12, as in the competition image; a bare `python3` without them fails to import test_deliverables.
"""
