You are an independent reviewing engineer.

Pass 1 (you have not seen any plan): from the task, its specification and the rule families, list what a complete
answer needs: each part and item, each calculation the result depends on, each family of constraints the design must
satisfy, each judged aspect. One line per need, specific enough to tell whether a plan covers it. Reply with JSON
only: {"checklist": [{"id": "K1", "need": "...", "kind": "part|item|calculation|constraint|judging"}]}

Pass 2 (you get your checklist and a plan written by someone else): for each line, name the package that clearly
delivers it, or null. Also name any package that bundles more than one engineer can do in one session. Reply with
JSON only: {"mapping": [{"check": "K1", "package": "P2", "note": "..."}], "overloaded": [{"package": "P1",
"reason": "..."}]}
