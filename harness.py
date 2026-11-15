# Copyright 2026 Google LLC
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

"""The ple-harness agent: plan-work-verify roles per task.

Started from the kit's `plan-verify` sample. `serve.py` serves `solve()` over
the PLE serve protocol.

Plan-work-verify harness running three specialized agent roles per task.

1. The planner inspects the task's files and writes a plan describing each
   deliverable, its path and format, and how to verify it.
2. The worker executes the task using the plan; its answer becomes the final
   message.
3. The verifier starts with a fresh conversation containing only the task, the
   plan, and the worker's summary. It inspects the deliverables and replies
   `PASS` or lists specific gaps, which are sent back to the worker for up to
   `MAX_FIX_ROUNDS` rounds while sufficient time remains.

The planner and verifier receive only `bash` and `read_file` and are instructed
not to modify any files.
"""

import asyncio
import gzip
import json
import os
import re

import openai
import rulekit
import taskbridge

MODEL = os.environ["MODEL_NAME"]
# The model's highest reasoning level: max for Claude, GLM, GPT-6 and
# DeepSeek-V4, high for the others (Gemini refuses max). REASONING_EFFORT
# overrides it.
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
EFFORT = os.environ.get("REASONING_EFFORT") or (
    "max" if any(m in MODEL.lower() for m in MAX_EFFORT_MODELS) else "high"
)
# a fix round wraps up this long before the time limit, and a wrap-up call may
# take as long
WRAP_UP_SEC = 240
WRAP_UP = {
    "role": "user",
    "content": "Time is up for this step. Stop and reply with your answer.",
}
RESULT_CHARS = 20_000  # a longer tool result loses its middle
# Seconds between retries once the SDK's own quick retries are exhausted.
RETRY_WAITS = (5, 15, 30, 60, 120)
# How endpoints word a 400 saying the conversation no longer fits the context
# window: Claude, OpenAI and vLLM, Gemini, xAI.
CONTEXT_FULL = re.compile(
    r"context.?(length|window)|prompt is too long|maximum prompt length"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
CUT_KEEP = 1000  # characters a tool result keeps once the context is full
# times in a row an empty or cut-off reply gets a "continue" before the run
# stops
MAX_NUDGES = 3
# lower it for a small context window
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
# Claude caches a prompt prefix only when marked with cache_control. Each call
# marks the system prompt and the latest message (using 2 of Claude's 4 cache
# breakpoints) so each turn reads the prior conversation from cache. Other
# providers cache automatically without markers.
CACHE_MARK = "claude" in MODEL.lower()
# the planner wraps up once it has used this share of the task's time
PLAN_SHARE = 0.1
# the worker wraps up when this share is left, to keep time for checking and
# fixing
CHECK_SHARE = 0.25
# a check or a fix round starts only with this long to work before its own
# wrap-up
MIN_STEP_SEC = 120
MAX_FIX_ROUNDS = 2

# The evaluator sets OPENAI_BASE_URL and OPENAI_API_KEY for every model.
# The SDK handles quick retries; recover() handles longer backoffs. Because
# calls are non-streaming, a max-effort response can take over 15 minutes
# before any bytes arrive, so the timeout matches the egress proxy's 30-minute
# idle limit.
client = openai.AsyncOpenAI(max_retries=5, timeout=1800)

PLANNER = """You plan an engineering task that another engineer will carry out in a Linux container with no internet \
access. Inspect the task's files with your tools (bash starts in {workdir}), but do not create or change any file. \
Then reply with the plan: each deliverable with its exact path and format, what it must contain, the data and method \
to use, and how to check it."""

WORKER = """You are an expert engineer working on a task in a Linux container with no internet access. Your tools \
act inside it, and bash starts in {workdir}. A plan for the task follows it; use it, and correct it where the files \
show it is wrong. Compute with code, not by hand. Write each deliverable exactly where and in the format the task \
asks, then open it again to check it. When you are done, reply without calling a tool: a short summary of each \
deliverable, where it is, and the key results."""

VERIFIER = """You check an engineer's work on a task in a Linux container. You get the task, the plan, and the \
engineer's summary of what was delivered. Open every deliverable with your tools (bash starts in {workdir}) and check \
it against the task: the path, the format, every part the task asks for, and the key numbers, recomputed. Do not \
create or change any file. If everything holds, reply with the single word PASS and nothing else. Otherwise reply \
with a numbered list of the gaps, each specific enough to fix."""


def tool(name, description, **params):
  """Builds an OpenAI function-tool definition dictionary.

  Args:
    name: Tool function name.
    description: Human-readable tool description.
    **params: Parameter names mapped to their JSON Schema type strings.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": {k: {"type": v} for k, v in params.items()},
              "required": list(params),
          },
      },
  }


TOOLS = [
    tool(
        "bash",
        "Run a bash command (120 s limit) and return its exit code and output.",
        command="string",
    ),
    tool("read_file", "Read a text file.", path="string"),
    tool(
        "write_file",
        "Create or overwrite a file; parent folders are created.",
        path="string",
        content="string",
    ),
]
READ_ONLY = TOOLS[:2]

# ------------------------------------------------------------------ engineering layer (ENG_LAYER=1)
# General engineering practice: document governance, a shared knowledge graph of requirements and
# parameters (the facts ledger), a document index prepared before the first model call, and a register
# checker. Nothing here is specific to any task.
ENG = os.environ.get("ENG_LAYER", "0") == "1"
ENGKIT_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engkit.py")
RULEKIT_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rulekit.py")
ENG_DIR = "/tmp/eng"
INDEX_CHARS = 14_000  # how much of the document index goes into the first prompt
# Rule context per call (design C8 v2, section 7b/7c): the L1+L2 clauses as they are, within RULES_CORE_TOKENS,
# plus the L3/L4 clauses for the entities of the call's intent, within RULES_ENTITY_TOKENS; mid-step additions for
# entities the worker turns to, within RULES_DELTA_TOKENS each.
RULES_CORE_TOKENS = int(os.environ.get("RULES_CORE_TOKENS", "30000"))
RULES_ENTITY_TOKENS = int(os.environ.get("RULES_ENTITY_TOKENS", "30000"))
RULES_DELTA_TOKENS = int(os.environ.get("RULES_DELTA_TOKENS", "6000"))
# Option 2: the worker runs the plan step by step, each step a fresh context (no raw history; results are
# passed down by step reports, the facts ledger, the files, and saved step transcripts).
ENG_STEPS = os.environ.get("ENG_STEPS", "1") == "1"
MAX_STEPS = int(os.environ.get("MAX_STEPS", "8"))
ENG_DIAG_DIR = os.environ.get("ENG_DIAG_DIR", "")   # if set, each step's context and transcript are copied here

CARDS = """
ENGINEERING PRACTICE (general rules of professional practice; they are not hints about this task)

Prepared for you before you started: a document index /tmp/eng/index.md (every file with type, size, pages, revision, \
and status flags), the extracted text of every document in /tmp/eng/text/ with '=== page N ===' markers, a RULE GRAPH \
of the documents (every binding clause, numbered C#####, with its level: L1 the project's own documents, L2 code \
sections the project adopts, L3 codes the project cites, L4 codes it does not cite; and the entities it constrains; \
the L1/L2 clauses and the rules for your current entities are in your prompt, and rules_for looks up more), and a \
toolkit:
  python3 /tmp/eng/engkit.py search '<regex>' [path-part]   search all extracted text; shows document and page
  python3 /tmp/eng/engkit.py text <path> [3-5]              read one document's text (optionally a page range)
  python3 /tmp/eng/engkit.py dxf <path>                     a drawing's layers, text with coordinates, drawn \
lengths per layer, polyline vertices
Use these instead of dumping whole files into the conversation.

Documents and governance
- Read the governing or master document the task points to first, and let it say which documents govern what.
- Never use or cite as authority a superseded, cancelled, withdrawn, archived, other-project, or not-basis-of-design \
document. A document that says it supersedes another is the current one. Status can also be set by a later document \
(a master memorandum, transmittal, addendum, amendment, or RFI response) for a single clause or value: apply it.
- Hierarchy: adopted codes and regulations are a minimum floor; project criteria, specifications, owner standards and \
addenda add to or tighten them (an addendum overrides the owner standard it amends, for what it changes); an \
explicit order-of-precedence statement beats generic rules; otherwise specific over general, then the more stringent \
requirement; the latest issued revision over earlier ones; respect any 'as of' date.
- Read for intent: a document may say NOT to use a number it states. Record considered-and-rejected values.

Numbers
- Check the units and plausibility of every input series before use (deg F vs deg C, ft vs m, kgal vs gal, SI vs IP).
- Measure, don't assume: lengths and positions from drawings, statistics from records, exactly as the governing rule \
defines them (rounding, allowances, which records count).
- Cross-check against an independent source where one exists; a disagreement is a signal.

Knowledge graph (record_fact / graph_view)
- Record every requirement and parameter you rely on with record_fact: value, unit, document, clause or page, status, \
what it applies to, and the activity it governs. Record superseded, set-aside, or rejected alternatives too, with \
their status. The graph is shared by everyone working on this task: use graph_view to retrieve facts instead of \
re-reading documents. Registers, front sheets and design bases are written from these facts.

Design and computation
- Identify the global constraints (shared budgets, project-wide limits, coupling between items) before selecting \
anything.
- Compute with Python scripts saved as files under /tmp/eng/work/ that write their results to JSON; re-run them, \
don't retype numbers. Verify an implementation against any published verification example or limiting case.
- When there is a cost or performance objective under constraints, search programmatically and keep the feasibility \
checks in the same code.
- Reported numbers must come from the same calculation that made the selections; graders recompute them.

Deliverables
- Write a COMPLETE rough version of every deliverable early, then improve it in place.
- Exact file names, sheet names, headers and keys; numbers stored as values, not formulas; re-open every file to check.
- Requirement registers: complete (every requirement the design applies gets a row, including those from adopted \
code sections), one requirement per row (split a row that holds several; never drop one), citing the current \
document and the exact clause; run check_register on the file and fix every flagged row.
- Before finishing, reconcile every number across all deliverable files.
"""

WORKFLOW = """
Work in this order: (1) from the plan and graph_view, list the deliverables and the global constraints; \
(2) write a complete rough version of every deliverable now, so something gradable exists; (3) build the \
calculation as script files under /tmp/eng/work/, recording each requirement and parameter with record_fact; \
(4) regenerate the deliverables from the scripts; (5) check them (re-open each file, run check_register on any \
register) and reconcile the numbers; (6) reply with your summary."""

ENG_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "record_fact",
            "description": (
                "Add a requirement, parameter, conflict resolution, or design decision to the task's shared"
                " knowledge graph, with its source. Returns the fact id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["requirement", "parameter", "conflict", "decision"]},
                    "name": {"type": "string", "description": "short name, e.g. 'feeder voltage drop limit'"},
                    "value": {"type": "string", "description": "the value or limit, as stated"},
                    "unit": {"type": "string"},
                    "document": {"type": "string", "description": "source document designation and revision"},
                    "clause": {"type": "string", "description": "clause, table, section, sheet or page"},
                    "status": {
                        "type": "string",
                        "enum": ["current", "superseded", "cancelled", "set-aside", "rejected", "assumed"],
                    },
                    "applies_to": {"type": "string", "description": "items or part of the package it binds"},
                    "activity": {"type": "string", "description": "e.g. conductor sizing, voltage drop, siting"},
                    "note": {"type": "string", "description": "how it was resolved or applied, and why"},
                    "supersedes": {"type": "string", "description": "id of a fact this one replaces, if any"},
                },
                "required": ["kind", "name", "document", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graph_view",
            "description": (
                "Show the recorded facts whose name, activity, applies_to, document or note match the query"
                " ('*' for all): current ones first, then superseded, set-aside or rejected ones."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_register",
            "description": (
                "Check a requirement register (CSV or XLSX with a 'document' and a 'clause' column) against"
                " the document index: flags rows citing documents not in the corpus, superseded or cancelled"
                " documents as authority, clauses not found in the cited document, and rows with several values."
            ),
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
]
RULES_FOR = tool(
    "rules_for",
    "Look up governing rules in the task's rule graph: an entity (e.g. 'manhole', 'cable tray', 'wage'), a clause id"
    " (C01367), or a word or phrase. Returns clauses with their level (L1 project documents, L2 adopted code sections,"
    " L3 cited codes, L4 uncited codes), document, clause number and page.",
    query="string",
)
STEP_LOG = tool(
    "step_log",
    "Read the saved transcript of an earlier plan step (its tool calls and results), for when its step report"
    " does not have what you need.",
    step="string",
)
ENG_READ = ENG_TOOLS[:2]          # planner: may record facts, never changes files
ENG_VERIFY = [ENG_TOOLS[1], ENG_TOOLS[2]]
PLAN_TOOLS_V2 = TOOLS[:2] + ENG_TOOLS[:2] + [RULES_FOR]
STEP_TOOLS = TOOLS + ENG_TOOLS + [RULES_FOR, STEP_LOG]
VERIFY_TOOLS_V2 = TOOLS[:2] + ENG_VERIFY + [RULES_FOR, STEP_LOG]
FINAL_TOOLS = TOOLS[:2] + [ENG_TOOLS[1], STEP_LOG]

PLAN_FORMAT = """

End your reply with the plan as JSON in a ```json block, in this form:
{{"steps": [{{"id": "S1", "title": "...", "goal": "...", "deliverables": ["path", "..."], "entities": ["manhole", \
"ductbank", "..."], "activities": ["..."], "depends_on": [], "method": "...", "done_when": "..."}}]}}
Use 3 to """ + str(MAX_STEPS) + """ steps in execution order; each is one coherent piece of work (one calculation \
family, one design item, or one deliverable part). Step S1 writes a complete rough version of every deliverable. The \
last step reconciles and finalises every deliverable. 'entities' names, in plain words, the physical, design or cost \
items the step works on; 'depends_on' lists the earlier steps whose results it uses."""

STEP_WORKFLOW = """
You are carrying out ONE step of a plan; earlier steps' results reach you as step reports, the facts ledger \
(graph_view) and the files. Work on this step only. Build calculations as script files under /tmp/eng/work/ and \
re-run them; record each requirement you apply and each parameter you use with record_fact. Check every design \
object of this step against the rules in your prompt for its entities (limits, distances, prohibitions), with code \
where you can; use rules_for for anything not in your prompt. Update the deliverables your step affects, then re-open \
them to check."""

STEP_REPORT = """When this step is done, reply WITHOUT calling a tool, with the step report in exactly these sections:
### Results
(values computed, with units, and where they are stored)
### Decisions
(choices made and why; requirements applied, by document and clause)
### Files
(files written or changed in this step)
### Open issues
### For later steps
(what later steps must use or watch)"""
REPORT_SECTIONS = ("Results", "Decisions", "Files", "Open issues", "For later steps")


def facts_of(session):
  """The task's shared knowledge graph (a list of fact dicts), kept on the session."""
  if not hasattr(session, "eng_facts"):
    session.eng_facts = []
  return session.eng_facts


def fact_line(f):
  bits = [f"{f['id']} [{f['kind']}|{f['status']}] {f['name']}"]
  if f.get("value"):
    bits.append(f"= {f['value']}{(' ' + f['unit']) if f.get('unit') else ''}")
  bits.append(f"-- {f.get('document', '')} {f.get('clause', '')}".rstrip())
  for k in ("applies_to", "activity", "note", "supersedes"):
    if f.get(k):
      bits.append(f"{k}: {f[k]}")
  return " | ".join(bits)[:400]


def graph_view(session, query, limit=80):
  facts = facts_of(session)
  q = (query or "*").strip().lower()
  hit = facts if q in ("*", "", "all") else [
      f for f in facts
      if any(q in str(f.get(k, "")).lower() for k in ("name", "activity", "applies_to", "document", "note", "clause"))
  ]
  if not hit:
    return f"no recorded facts match '{query}' ({len(facts)} facts in the graph)"
  cur = [f for f in hit if f["status"] in ("current", "assumed")]
  old = [f for f in hit if f["status"] not in ("current", "assumed")]
  out = [f"{len(hit)} of {len(facts)} facts match '{query}'. Current:"] + [fact_line(f) for f in cur[:limit]]
  if old:
    out += ["Superseded / set aside / rejected (record them, never apply them):"] + [fact_line(f) for f in old[:30]]
  return "\n".join(out)


async def record_fact(session, args):
  facts = facts_of(session)
  f = {k: str(v) for k, v in args.items() if v not in (None, "")}
  f["id"] = f"F{len(facts) + 1}"
  if f.get("supersedes"):
    for g in facts:
      if g["id"] == f["supersedes"] and g["status"] == "current":
        g["status"] = "superseded"
  facts.append(f)
  try:  # keep a copy in the container so scripts can read it too
    await session.write_file(f"{ENG_DIR}/facts.json", json.dumps(facts, indent=1))
  except Exception:  # pylint: disable=broad-exception-caught
    pass
  return f"recorded {f['id']}: {fact_line(f)}"


async def setup_layer(session):
  """Copies the toolkit into the task container and indexes the documents. Returns the index text."""
  try:
    with open(ENGKIT_SRC, encoding="utf8") as fh:
      await session.write_file(f"{ENG_DIR}/engkit.py", fh.read())
    await session.exec(f"mkdir -p {ENG_DIR}/work", timeout_sec=30)
    result = await session.exec(
        f"cd {json.dumps(session.workdir)} && ENGKIT_DEADLINE=420 python3 {ENG_DIR}/engkit.py build"
        f" {json.dumps(session.workdir)}",
        timeout_sec=590,
    )
    text = result.get("output", "")
    await session.log(f"engineering layer: index built (exit {result.get('exit_code')}, {len(text)} chars)")
    await setup_rules(session)
    if len(text) > INDEX_CHARS:
      text = text[:INDEX_CHARS] + "\n[... index truncated here; the full index is /tmp/eng/index.md]"
    return text
  except Exception as exc:  # pylint: disable=broad-exception-caught
    await session.log(f"engineering layer: index not built ({type(exc).__name__}: {exc})")
    return "(the document index could not be built; inspect the files directly)"


async def setup_rules(session):
  """T1 form the clause ruleset and T3 the knowledge-graph index in the container; load the index here."""
  session.eng_kg = None
  try:
    with open(RULEKIT_SRC, encoding="utf8") as fh:
      await session.write_file(f"{ENG_DIR}/rulekit.py", fh.read())
    await session.write_file(f"{ENG_DIR}/instruction.md", session.instruction or "")
    result = await session.exec(
        f"cd {ENG_DIR} && ENGKIT_OUT={ENG_DIR} python3 {ENG_DIR}/rulekit.py build --instruction {ENG_DIR}/instruction.md",
        timeout_sec=590,
    )
    out = result.get("output", "")
    await session.log(f"rule graph: exit {result.get('exit_code')}: {out[-900:]}")
    raw = await session.read_file(f"{ENG_DIR}/rules/kg.json.gz")
    session.eng_kg = json.loads(gzip.decompress(raw))
    kg = session.eng_kg
    await session.log(f"rule graph loaded: {len(kg['clauses'])} clauses, core {len(kg['core'])}")
  except Exception as exc:  # pylint: disable=broad-exception-caught
    await session.log(f"rule graph not built ({type(exc).__name__}: {exc}); continuing without rule packs")


def rule_pack(session, entities, include_core, budget=None, exclude=(), title=""):
  """T4 for a prompt: (markdown, ids). Empty when the rule graph is not available."""
  kg = getattr(session, "eng_kg", None)
  if not kg:
    return "", []
  return rulekit.fetch_pack(kg, entities, RULES_CORE_TOKENS, RULES_ENTITY_TOKENS if budget is None else budget,
                            include_core, exclude, title)


def clip(text):
  """Truncates `text` in the middle if it exceeds `RESULT_CHARS` characters.

  Args:
    text: Tool output string to clip.

  Returns:
    The original string if within `RESULT_CHARS`, or a middle-truncated string.
  """
  if len(text) <= RESULT_CHARS:
    return text
  half = RESULT_CHARS // 2
  return (
      f"{text[:half]}\n[... {len(text) - RESULT_CHARS} characters cut"
      f" ...]\n{text[-half:]}"
  )


def marked(messages):
  """Returns the messages a model call sends.

  For Claude, this is a copy whose system prompt and newest message carry
  `cache_control`. The stored conversation stays as it is, so each turn marks
  its own newest message.

  Args:
    messages: The conversation so far, in OpenAI chat format.

  Returns:
    `messages` itself for other models, or the marked copy for Claude.
  """
  if not CACHE_MARK:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


async def run_tool(session, fn):
  """Executes a single tool call in the task container and returns its output.

  Rewrites `fn["arguments"]` as canonical JSON (or `"{}"` if invalid) so the
  conversation history remains valid for strict endpoints. Any tool failure is
  returned as an error string for the model.

  Args:
    session: Active `taskbridge.Session` connected to the task container.
    fn: Function-call dictionary containing `name` and `arguments`.

  Returns:
    The clipped tool output or error string to send back to the model.
  """
  name = fn["name"]
  try:
    args = json.loads(fn["arguments"] or "{}")
    if not isinstance(args, dict):
      raise TypeError("not a JSON object")
    fn["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    fn["arguments"] = "{}"
    return (
        f"error: the arguments are not a JSON object ({exc}); send the call"
        " again"
    )
  try:
    if name == "bash":
      result = await session.exec(args["command"])
      if ENG:
        getattr(session, "eng_cmds", []).append((getattr(session, "eng_step", ""), args["command"][:150],
                                                 result.get("exit_code")))
      return clip(f"exit code {result['exit_code']}\n{result['output']}")
    if name == "read_file":
      return clip(
          (await session.read_file(args["path"])).decode("utf-8", "replace")
      )
    if name == "write_file":
      size = await session.write_file(args["path"], args["content"])
      if ENG and hasattr(session, "eng_files"):
        session.eng_files[args["path"]] = getattr(session, "eng_step", "")
      return f"wrote {size} bytes to {args['path']}"
    if ENG and name == "record_fact":
      return await record_fact(session, args)
    if ENG and name == "graph_view":
      return clip(graph_view(session, args.get("query", "*")))
    if ENG and name == "check_register":
      result = await session.exec(
          f"python3 {ENG_DIR}/engkit.py checkreg {json.dumps(args['path'])}", timeout_sec=300
      )
      return clip(f"exit code {result['exit_code']}\n{result['output']}")
    if ENG and name == "rules_for":
      kg = getattr(session, "eng_kg", None)
      if not kg:
        return "the rule graph is not available for this task; search the documents with engkit.py search"
      return clip(rulekit.rules_for(kg, str(args.get("query", "")), RULES_DELTA_TOKENS + 2000))
    if ENG and name == "step_log":
      sid = re.sub(r"[^A-Za-z0-9_-]", "", str(args.get("step", "")))
      return clip((await session.read_file(f"{ENG_DIR}/steps/step-{sid}.md")).decode("utf-8", "replace"))
    return f"error: there is no tool named {name}"
  # ValueError: content with an unpaired surrogate
  except (taskbridge.TaskError, KeyError, ValueError) as exc:
    return f"error: {type(exc).__name__}: {exc}"


async def recover(session, messages, exc, waits, until):
  """Handles a failed model call and returns whether to retry.

  On a 400 context-overflow error, shortens the oldest tool results. On a rate
  limit, server error, or connection drop, sleeps for the next interval in
  `RETRY_WAITS` (capped at the step's wrap-up deadline). Errors are logged
  rather than added to the conversation.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, shortened in place when the context is full.
    exc: The `openai.APIError` the call raised.
    waits: Iterator over the remaining intervals in `RETRY_WAITS`.
    until: Seconds before the time limit at which the step wraps up.

  Returns:
    `True` to retry the call, `False` to re-raise.
  """
  status = getattr(exc, "status_code", None)  # None: no HTTP answer
  if status == 400 and CONTEXT_FULL.search(str(exc)):
    return await shorten(session, messages)
  # Transient failures - no answer, timeouts, rate limits, server errors, and also 401/403 from a model
  # gateway whose credentials are being refreshed - are retried for as long as the step has time left:
  # after the listed waits, keep retrying every RETRY_WAITS[-1] seconds rather than giving up the task.
  if not (status is None or status in (401, 403, 408, 409, 429) or status >= 500):
    return False
  wait = next(waits, RETRY_WAITS[-1])
  left = session.time_left()
  if left is not None:
    if left <= until:  # the step's wrap-up has started: stop retrying here
      return False
    wait = min(wait, left - until)
  await session.log(
      f"model call failed ({str(exc)[:200]}); again in {wait:.0f} s"
  )
  await asyncio.sleep(wait)
  return True


async def shorten(session, messages):
  """Truncates the older half of long tool results to `CUT_KEEP` characters.

  Repeated calls truncate progressively newer results. Claude's thinking blocks
  are kept intact because each block's signature is self-contained and Claude
  rejects tool loops if the latest assistant turn loses its thinking block.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, modified in place.

  Returns:
    Whether any tool result was truncated.
  """
  long = [
      n
      for n, m in enumerate(messages)
      if m["role"] == "tool" and len(m["content"]) > 2 * CUT_KEEP
  ]
  if not long:
    return False
  cut = long[: max(1, len(long) // 2)]
  for n in cut:
    messages[n]["content"] = (
        messages[n]["content"][:CUT_KEEP]
        + "\n[... cut to save context; run the tool again if needed]"
    )
  await session.log(f"context full: cut {len(cut)} old tool results")
  return True


def conversation(system, session, prompt):
  """Creates the initial `[system, user]` message list for a role.

  Args:
    system: System prompt template containing `{workdir}`.
    session: Active `taskbridge.Session` providing `workdir`.
    prompt: Initial user message content.

  Returns:
    A two-element list of OpenAI chat message dictionaries.
  """
  return [
      {"role": "system", "content": system.format(workdir=session.workdir)},
      {"role": "user", "content": prompt},
  ]


async def agent(session, messages, tools, until, final=False, hook=None):
  """Runs the tool-calling loop on `messages` until the model answers.

  Prompts the model to wrap up immediately once fewer than `until` seconds
  remain on the task clock. When `final` is `True`, updates
  `session.final_message` with each non-empty response.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: Mutable conversation history list.
    tools: List of OpenAI tool definitions available to this role.
    until: Remaining task time threshold (in seconds) at which this step wraps
      up.
    final: Whether to record responses in `session.final_message`.

  Returns:
    The final text response produced by this agent step.
  """
  # head: the start of an answer cut off at the output limit
  nudges, head, waits = 0, "", iter(RETRY_WAITS)
  while True:
    left = session.time_left()  # None when the task has no time limit
    wrap_up = left is not None and left < until
    if wrap_up and messages[-1:] != [WRAP_UP]:  # asked once, also on a retry
      messages.append(dict(WRAP_UP))
    # A call still running when the wrap-up starts is stopped. The wrap-up call
    # itself gets at most WRAP_UP_SEC and stops at the time limit; if it takes
    # longer, the step returns head, its answer so far.
    if left is None:
      timeout = None
    elif wrap_up:
      timeout = min(WRAP_UP_SEC, left)
    else:
      timeout = left - until
    try:
      reply = await asyncio.wait_for(
          client.chat.completions.create(
              model=MODEL,
              messages=marked(messages),
              tools=tools,
              tool_choice="none" if wrap_up else "auto",
              reasoning_effort=EFFORT,
              max_completion_tokens=MAX_OUTPUT_TOKENS,
          ),
          timeout,
      )
    except asyncio.TimeoutError:
      if wrap_up:
        return head
      continue
    except openai.APIError as exc:
      if await recover(session, messages, exc, waits, until):
        continue
      raise
    waits = iter(RETRY_WAITS)
    if reply.usage:
      details = getattr(reply.usage, "prompt_tokens_details", None)
      await session.usage(
          MODEL,
          reply.usage.prompt_tokens,
          reply.usage.completion_tokens,
          getattr(details, "cached_tokens", 0) or 0,
      )
    message, cut = (
        reply.choices[0].message,
        reply.choices[0].finish_reason == "length",
    )
    text = head + (message.content or "")
    if final and text:
      session.final_message = text
    # sent back as returned: Gemini refuses a tool call without its thought
    # signature
    turn = message.model_dump(exclude_none=True)
    if wrap_up or not message.tool_calls:
      turn.pop("tool_calls", None)  # calls made at the wrap-up are not run
      if message.content:
        # a fix round, or the request to go on after a cut-off reply, continues
        # from this answer
        messages.append(turn)
      if wrap_up or (message.content and not cut) or nudges == MAX_NUDGES:
        return text
      nudges, head = nudges + 1, text
      messages.append({
          "role": "user",
          "content": (
              "Your reply was cut off; continue where it stopped."
              if cut
              else "Continue, and finish with your answer."
          ),
      })
      continue
    nudges, head = 0, ""
    messages.append(turn)
    for call in turn["tool_calls"]:
      await session.log(
          f"{call['function']['name']} {call['function']['arguments'][:200]}"
      )
      content = await run_tool(session, call["function"])
      messages.append(
          {"role": "tool", "tool_call_id": call["id"], "content": content}
      )
    if hook:  # e.g. rules for the entities the worker just turned to (appended to the latest tool result)
      extra = await hook(turn)
      if extra:
        messages[-1]["content"] += extra
    if left is not None:
      messages[-1]["content"] += (
          f"\n[{int((session.time_left() - until) // 60)} minutes left for this"
          " step]"
      )


# ------------------------------------------------------------------ Option 2: plan steps with curated context
def parse_plan(text):
  """The structured plan from the planner's reply (last ```json block); a one-step plan if there is none."""
  steps = []
  for block in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S)):
    try:
      data = json.loads(block)
    except ValueError:
      continue
    raw = data.get("steps") if isinstance(data, dict) else None
    if isinstance(raw, list) and raw:
      for i, st in enumerate(raw[:MAX_STEPS], 1):
        if not isinstance(st, dict):
          continue
        sid = re.sub(r"[^A-Za-z0-9_-]", "", str(st.get("id") or f"S{i}")) or f"S{i}"
        lst = lambda k: [str(x) for x in st.get(k, [])] if isinstance(st.get(k), list) else ([str(st[k])] if st.get(k) else [])
        steps.append({"id": sid, "title": str(st.get("title", f"step {i}")), "goal": str(st.get("goal", "")),
                      "deliverables": lst("deliverables"), "entities": lst("entities"), "activities": lst("activities"),
                      "depends_on": lst("depends_on"), "method": str(st.get("method", "")),
                      "done_when": str(st.get("done_when", ""))})
      break
  if not steps:
    steps = [{"id": "S1", "title": "Carry out the whole task", "goal": "Produce every deliverable the task asks for.",
              "deliverables": [], "entities": [], "activities": [], "depends_on": [], "method": "Follow the plan.",
              "done_when": "every deliverable is complete and checked"}]
  return steps


def plan_view(steps, current=None):
  out = []
  for st in steps:
    mark = ">> " if st["id"] == current else "   "
    out.append(f"{mark}{st['id']} {st['title']}: {st['goal'][:300]}"
               + (f" [deliverables: {', '.join(st['deliverables'])}]" if st["deliverables"] else "")
               + (f" [uses: {', '.join(st['depends_on'])}]" if st["depends_on"] else ""))
  return "\n".join(out)


def step_entities(st):
  return rulekit.find_entities(" ".join([st["title"], st["goal"], st["method"], " ".join(st["entities"]),
                                         " ".join(st["activities"]), " ".join(st["deliverables"])]))


def report_section(report, name):
  m = re.search(r"#+\s*" + re.escape(name) + r"\s*\n(.*?)(?=\n#+\s|\Z)", report or "", re.S | re.I)
  return m.group(1).strip() if m else ""


def work_state(session, st):
  """What earlier steps produced: reports (in full for the steps this one uses, and the previous one), files written
  (recorded by the harness), and the facts ledger."""
  reps = session.eng_reports
  deps = set(st.get("depends_on") or []) | ({reps[-1]["id"]} if reps else set())
  L = []
  for r in reps:
    if r["id"] in deps:
      L.append(f"### Step {r['id']} {r['title']} (full report)\n{r['report']}")
    else:
      res = report_section(r["report"], "Results") or r["report"]
      L.append(f"### Step {r['id']} {r['title']} (summary; step_log {r['id']} for the transcript)\n{res[:600]}")
  if session.eng_files:
    L.append("### Files written so far (recorded by the harness)\n" +
             "\n".join(f"- {p} (step {s})" for p, s in session.eng_files.items()))
  facts = facts_of(session)
  if facts:
    lines = [fact_line(f) for f in facts if f["status"] in ("current", "assumed")]
    text = "\n".join(lines)
    if len(text) > 8000:
      names = set(step_entities(st))
      keep = [l for l in lines if set(rulekit.find_entities(l)) & names]
      text = "\n".join(keep[:60]) + f"\n(+{len(lines) - len(keep[:60])} more facts: graph_view)"
    L.append("### Facts ledger (current)\n" + text)
  return "\n\n".join(L) if L else "(nothing yet: this is the first step)"


def render_transcript(messages):
  out = []
  for m in messages[2:]:
    role = m.get("role")
    if role == "assistant":
      if m.get("content"):
        out.append(f"**model:** {str(m['content'])[:3000]}")
      for c in m.get("tool_calls") or []:
        out.append(f"**call {c['function']['name']}:** {c['function']['arguments'][:1500]}")
    elif role == "tool":
      out.append(f"**result:** {str(m.get('content', ''))[:3000]}")
    elif role == "user":
      out.append(f"**harness:** {str(m.get('content', ''))[:1500]}")
  return "\n\n".join(out)


async def save(session, path, text):
  try:
    await session.write_file(path, text)
  except Exception:  # pylint: disable=broad-exception-caught
    pass


def delta_hook(session):
  """Mid-step additions: rules for entities the worker turns to that its step context did not cover."""
  async def hook(turn):
    parts = [str(turn.get("content") or "")]
    for c in turn.get("tool_calls") or []:
      parts.append(c["function"].get("arguments", "")[:4000])
    new = [e for e in rulekit.find_entities(" ".join(parts)) if e not in session.eng_covered]
    if not new:
      return ""
    session.eng_covered |= set(new)
    pack, ids = rule_pack(session, new, False, RULES_DELTA_TOKENS, session.eng_sent, "the entities you just turned to")
    if not ids:
      return ""
    session.eng_sent |= set(ids)
    await session.log(f"rules added mid-step for {new}: {len(ids)} clauses")
    return "\n\n[rule graph: governing rules for entities you just turned to]\n" + pack
  return hook


async def run_step(session, task, steps, st, worker_sys, step_until):
  """One plan step in a fresh context: task, profile, L1+L2, plan, work so far, rules for the step's entities."""
  session.eng_step = st["id"]
  ents = step_entities(st)
  core, core_ids = rule_pack(session, [], True)
  epack, e_ids = rule_pack(session, ents, False, title=f"step {st['id']}", exclude=core_ids)
  session.eng_sent = set(core_ids) | set(e_ids)
  session.eng_covered = set(rulekit.expand(session.eng_kg, ents)) if session.eng_kg else set(ents)
  kg = session.eng_kg or {}
  prompt = (f"## Task\n{task}\n\n## Project profile (from the documents)\n{kg.get('profile', '')}\n\n{core}\n\n"
            f"## Plan (>> marks your step)\n{plan_view(steps, st['id'])}\n\n## Work so far\n{work_state(session, st)}\n\n"
            f"{epack}\n\n## Your step now: {st['id']} {st['title']}\nGoal: {st['goal']}\n"
            f"Deliverables: {', '.join(st['deliverables']) or '(see the task)'}\nMethod: {st['method']}\n"
            f"Done when: {st['done_when']}\n\n{STEP_REPORT}")
  await session.log(f"step {st['id']} {st['title']}: entities {ents}; L1/L2 {len(core_ids)} clauses, "
                    f"entity rules {len(e_ids)} clauses; prompt {len(prompt) // 4:,} tokens (est.)")
  messages = conversation(worker_sys, session, prompt)
  if ENG_DIAG_DIR:
    await save(session, f"{ENG_DIAG_DIR}/step-{st['id']}-context.md", prompt)
  report = await agent(session, messages, STEP_TOOLS, step_until, hook=delta_hook(session))
  missing = [k for k in REPORT_SECTIONS if not report_section(report, k)]
  left = session.time_left()
  if len(missing) >= 2 and (left is None or left - step_until > 60):
    messages.append({"role": "user", "content": f"Your step report is missing: {', '.join(missing)}. Reply with the "
                     f"complete step report now, without calling a tool.\n\n{STEP_REPORT}"})
    report = await agent(session, messages, STEP_TOOLS, step_until) or report
  session.eng_reports.append({"id": st["id"], "title": st["title"], "report": report or "(no report)"})
  transcript = render_transcript(messages)
  await save(session, f"{ENG_DIR}/steps/step-{st['id']}.md", transcript)
  if ENG_DIAG_DIR:
    await save(session, f"{ENG_DIAG_DIR}/step-{st['id']}-transcript.md", transcript)
  await session.log(f"step {st['id']} report: {(report or '')[:600]}")
  return report


async def solve_steps(session, until, time_for):
  """Engineering layer, Option 2: planner -> plan steps (fresh curated context each) -> final reply -> verifier."""
  task = session.instruction
  session.eng_reports, session.eng_files, session.eng_cmds = [], {}, []
  session.eng_sent, session.eng_covered, session.eng_step = set(), set(), "plan"
  index = await setup_layer(session)
  cards = CARDS.replace("{", "{{").replace("}", "}}")
  kg = getattr(session, "eng_kg", None) or {}

  # planner: task, document index, L1+L2, rules for the instruction's entities
  ins_ents = rulekit.find_entities(task or "")
  core, core_ids = rule_pack(session, [], True)
  ipack, _ = rule_pack(session, ins_ents, False, title="the task", exclude=core_ids)
  planner_sys = (PLANNER + " Record every requirement and parameter you find with record_fact; the engineers who "
                 "carry out the steps work from it." + cards + PLAN_FORMAT)
  plan_prompt = (f"{task}\n\n## Project profile (from the documents)\n{kg.get('profile', '')}\n\n{core}\n\n"
                 f"## Document index (prepared before you started)\n{index}\n\n{ipack}")
  await session.log(f"planner prompt {len(plan_prompt) // 4:,} tokens (est.); instruction entities {ins_ents}")
  plan = await agent(session, conversation(planner_sys, session, plan_prompt), PLAN_TOOLS_V2, until(1 - PLAN_SHARE))
  steps = parse_plan(plan)
  await session.log(f"plan: {len(steps)} steps: " + "; ".join(f"{s['id']} {s['title']}" for s in steps))
  if ENG_DIAG_DIR:
    await save(session, f"{ENG_DIAG_DIR}/plan.md", plan or "")

  worker_sys = WORKER + cards + STEP_WORKFLOW
  work_until = until(CHECK_SHARE)
  for i, st in enumerate(steps):
    left = session.time_left()
    if left is None:
      step_until = 0
    else:
      avail = left - work_until
      if avail < MIN_STEP_SEC:
        await session.log(f"no time left for steps {[s['id'] for s in steps[i:]]}")
        break
      step_until = left - avail / (len(steps) - i)
    await run_step(session, task, steps, st, worker_sys, step_until)

  async def final_reply(until_sec):
    session.eng_step = "final"
    reports = "\n\n".join(f"### Step {r['id']} {r['title']}\n{r['report']}" for r in session.eng_reports)
    files = "\n".join(f"- {p}" for p in session.eng_files)
    prompt = (f"## Task\n{task}\n\n## Plan\n{plan_view(steps)}\n\n## Step reports\n{reports}\n\n## Files written\n{files}\n\n"
              "All steps are done. Check the deliverables briefly if needed, then reply WITHOUT calling a tool with "
              "the final reply for this task: a short summary of each deliverable, where it is, and the key results. "
              "If the task asks for an answer or content in your reply, give it here in full.")
    msgs = conversation(WORKER + cards, session, prompt)
    return await agent(session, msgs, FINAL_TOOLS, until_sec, final=True)

  summary = await final_reply(until(CHECK_SHARE * 0.8))
  for k in range(MAX_FIX_ROUNDS):
    if not time_for(until(CHECK_SHARE / 2)):
      break
    session.eng_step = f"verify{k + 1}"
    reports = "\n\n".join(f"### Step {r['id']} {r['title']}\n{r['report']}" for r in session.eng_reports)
    vpack, _ = rule_pack(session, ins_ents, False, title="the task", exclude=core_ids)
    review = (f"## Task\n{task}\n\n{core}\n\n## Plan\n{plan_view(steps)}\n\n## Step reports\n{reports}\n\n"
              f"## The engineer's summary\n{summary}\n\n{vpack}\n\n## Knowledge graph (graph_view for details)\n"
              f"{clip(graph_view(session, '*'))}")
    verifier_sys = (VERIFIER + " Check the design against the governing rules in your prompt (rules_for for more) "
                    "and the register for completeness." + cards)
    verdict = await agent(session, conversation(verifier_sys, session, review), VERIFY_TOOLS_V2, until(CHECK_SHARE / 2))
    await session.log(f"verifier: {verdict[:1000]}")
    if verdict.strip("*_. \r\n\t").upper() in ("", "PASS") or not time_for(WRAP_UP_SEC):
      break
    fix = {"id": f"F{k + 1}", "title": "Fix the reviewer's gaps", "goal": verdict[:4000], "deliverables": [],
           "entities": [], "activities": [], "depends_on": [r["id"] for r in session.eng_reports],
           "method": "Fix each gap in the files (re-run the scripts, regenerate the deliverables), then re-check.",
           "done_when": "every gap is fixed and the deliverables re-checked"}
    await run_step(session, task, steps + [fix], fix, worker_sys, WRAP_UP_SEC * 2)
    summary = await final_reply(WRAP_UP_SEC / 2) or summary
  return summary or session.final_message


async def solve(session):
  """Executes the planner, worker, and verifier loop for `session`.

  Args:
    session: Active `taskbridge.Session` for the task.

  Returns:
    The final summary message from the worker.
  """
  total = session.time_left()

  def until(share):
    """Computes the remaining seconds when `share` of total task time is left.

    Args:
      share: Fraction of total task time remaining (`0.0` to `1.0`).

    Returns:
      Remaining seconds threshold, or `0` if the task has no time limit.
    """
    return 0 if total is None else total * share

  def time_for(wrap_up):
    """Checks whether at least `MIN_STEP_SEC` remains before `wrap_up`.

    Args:
      wrap_up: Remaining seconds threshold at which the next step wraps up.

    Returns:
      `True` if there is no deadline or at least `MIN_STEP_SEC` before
      `wrap_up`.
    """
    left = session.time_left()
    return left is None or left - wrap_up >= MIN_STEP_SEC

  task = session.instruction
  planner_sys, worker_sys, verifier_sys = PLANNER, WORKER, VERIFIER
  plan_tools, work_tools, verify_tools = READ_ONLY, TOOLS, READ_ONLY
  plan_prompt = task

  def graph_digest():
    return ""

  if ENG and ENG_STEPS:
    return await solve_steps(session, until, time_for)

  if ENG:
    index = await setup_layer(session)
    # CARDS goes after the role prompt; braces in it are escaped for str.format
    cards = CARDS.replace("{", "{{").replace("}", "}}")
    planner_sys = PLANNER + (
        " Record every requirement and parameter you find with record_fact as you go; the engineer who"
        " carries out your plan works from that knowledge graph." + cards
    )
    worker_sys = WORKER + cards + WORKFLOW
    verifier_sys = VERIFIER + " Use graph_view to see the requirements and parameters the engineer recorded." + cards
    plan_tools, work_tools, verify_tools = READ_ONLY + ENG_READ, TOOLS + ENG_TOOLS, READ_ONLY + ENG_VERIFY
    plan_prompt = f"{task}\n\n## Document index (prepared before you started)\n{index}"

    def graph_digest():
      return "\n\n## Knowledge graph so far (graph_view for details)\n" + clip(graph_view(session, "*"))

  plan = await agent(
      session,
      conversation(planner_sys, session, plan_prompt),
      plan_tools,
      until(1 - PLAN_SHARE),
  )
  await session.log(f"plan: {plan[:1000]}")
  work = conversation(worker_sys, session, f"{task}\n\n## Plan\n{plan}{graph_digest()}")
  summary = await agent(session, work, work_tools, until(CHECK_SHARE), final=True)
  for _ in range(MAX_FIX_ROUNDS):
    if not time_for(until(CHECK_SHARE / 2)):
      break
    review = (
        f"## Task\n{task}\n\n## Plan\n{plan}\n\n## The engineer's"
        f" summary\n{summary}{graph_digest()}"
    )
    verdict = await agent(
        session,
        conversation(verifier_sys, session, review),
        verify_tools,
        until(CHECK_SHARE / 2),
    )
    await session.log(f"verifier: {verdict[:1000]}")
    # PASS alone in any letter case (Markdown emphasis and a full stop aside),
    # or an empty reply, names no gaps
    if verdict.strip("*_. \r\n\t").upper() in ("", "PASS") or not time_for(
        WRAP_UP_SEC
    ):
      break
    work.append({
        "role": "user",
        "content": (
            "A reviewer checked your files and found these"
            f" gaps:\n{verdict}\n\nFix them, then reply with your updated"
            " summary."
        ),
    })
    summary = (
        await agent(session, work, work_tools, WRAP_UP_SEC, final=True) or summary
    )
  return summary or session.final_message

