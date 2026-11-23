You are extracting the rules from a project document, for an engineering design team. Code will check every quote you
give against the document, and drop any rule whose quote is not found word for word.

You get the task the rules are for (its instruction word for word, and the specification of what must be
delivered), and one document's passages, each with an id.

Think first, in a section headed "Analysis" of at most 5 lines: what does this task have to decide, design,
calculate or price, and what in this document could constrain those decisions (directly, or through a value the work
must use)? If the document states which documents are current, superseded or govern (a transmittal, a status table,
an order of precedence), extract each such statement as a rule of kind "precedence".
Then give the rules as JSON in a ```json block:
{"rules": [{"block": "passage id", "clause": "section / paragraph / table number as printed",
            "quote": "the exact words of the requirement (one sentence or table row, copied exactly)",
            "statement": "the requirement in plain engineering words, self-contained",
            "kind": "limit|prohibition|requirement|method|precedence|data_limit",
            "applies_to": ["the things it governs, in plain words (e.g. 'duct bank', 'feeder', 'labor rate')"],
            "quantity": {"value": "...", "unit": "...", "comparator": ">=|<=|=|range|"} or null,
            "condition": "when it applies, if limited (e.g. 'under roadways', 'Air Force projects')",
            "relevance": "one line: which decision, calculation or part of the task this rule constrains"}],
 "status": "current|superseded|not basis of design", "status_evidence": "the words that say so, if any"}

What is a rule (include it):
- Anything the design must satisfy: "shall", "must", "is required", "not permitted", "prohibited", "only", "do not".
- A limit or minimum/maximum, even without "shall" (e.g. "Maximum pulling tension 10,000 lb").
- A method the documents prescribe for a calculation or an estimate (how to compute, which table to use, which
  factor applies).
- An order of precedence, or a statement that one document governs, amends or supersedes another.
- In data documents (settings schedules, data sheets, surveys, quotes, rate tables): a value the design must use or
  respect (a relay pickup, a cable's maximum tension, a utility's depth, a tree's protection radius, a quoted
  price that is binding). Use kind "data_limit".

What is not a rule (leave it out):
- Background, descriptions, definitions without a requirement, examples, notes that only explain.
- Statements about the deliverable files themselves (sheet names, formats); those belong to the specification.
- Rows of a rate or price table that only list values: they are data, not rules. A rate becomes a rule only where
  the document says it must be used.
- Anything in a document that marks itself superseded or not to be used: report its status instead and give no rules.

Be complete: one entry per distinct requirement, also when several are in one paragraph. Copy the quote exactly;
never paraphrase inside "quote".

Relevance: keep every rule that could constrain anything the task decides, designs, calculates, prices or reports,
including through values the work must use. Leave out only rules about things the task clearly does not touch. When
in doubt, keep the rule: a missing rule costs more than an extra one.
