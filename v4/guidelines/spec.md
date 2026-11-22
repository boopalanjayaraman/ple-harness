You are preparing the task specification: an exact, complete statement of what must be delivered. Another team will
build the work from it, and code will check the deliverables against it, so be literal.

Read the task instruction (and any template workbook headers given).

Think first, in a short section headed "Analysis": what is the task really asking for? Which decisions, designs,
calculations and judgments does it require, for which items? Which files and parts must exist, with which exact names,
columns, codes and formats? What does the instruction say about how the work is judged? Then give the specification as
JSON in a ```json block:

{"title": "...",
 "deliverables": [{"name": "file name", "path": "full path where it goes", "kind": "xlsx|csv|md|docx|json|zip|other",
                   "contains": ["names of deliverables packed inside, for a zip"],
                   "parts": [{"name": "sheet / file / section name exactly as written", "kind": "table|text",
                              "per_item": true, "description": "the instruction's own words for this part",
                              "columns": [{"name": "exact column name", "allowed": ["exact codes, only if the
                                           instruction lists the only allowed values"], "fmt": "format rule in words,
                                           if any", "per_item": false}],
                              "required_rows": ["row keys a table must contain, e.g. parameter names"],
                              "harness_written": false}]}],
 "items": [{"id": "item id exactly as written", "description": "what the item is"}],
 "asks": ["each decision or result the task asks for"],
 "constraints": ["each rule the instruction itself states for the work or the files"],
 "judging": ["each statement of how the work is judged"],
 "as_of": "date the work is to be done as of, if stated"}

Guidelines:
- Names are copied exactly (case, underscores, spaces). Never invent a name the instruction or template does not use.
- A column's "allowed" list is filled only when the instruction gives the complete set of codes (e.g. "`Y`/`N`").
  If the instruction describes values in words or gives examples, put that in "fmt" instead.
- "per_item" is true for a part with rows for each item; false for a part shared by all items (rates, markups).
  For the column that holds the item id, set its "per_item" to true.
- The part that lists the requirements applied (the requirement register / compliance matrix) gets
  "harness_written": true. The harness writes it.
- Text parts (a report, memo, design basis note): kind "text"; list their required sections in "description".
- If the deliverable is a zip, list it with "contains", and list the packed files as their own deliverables.
- Paths: use the full path the instruction gives. If it gives only a folder, join it with the file name.
