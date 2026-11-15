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

"""Rule graph builder (C8 v2, stages S0-S3 and S5-S6), deterministic, no model calls.

Runs after `engkit.py build` and reads its output (documents.json and text/):

  python3 rulekit.py ruleset [--instruction FILE] [--diag]  T1 form the clause ruleset (all levels)
  python3 rulekit.py entities <text> | --file F             T2 extract entity types from a text
  python3 rulekit.py graph                                  T3 form the knowledge-graph index (kg.json.gz)
  python3 rulekit.py fetch --entities a,b | --file F [--core-budget N] [--entity-budget M] [--no-core]
                                                            T4 fetch a budgeted rule pack for a prompt
  python3 rulekit.py build [--instruction FILE] [--diag]    T1 + T3
  python3 rulekit.py query <key> [--depth 1|2]              inspect one node, its neighbours and context

Stages:
  S0 project profile        agencies, voltage classes, title (with sources)
  S1 documents + hierarchy  tier of each document, status, older revisions, the precedence tiers
  S2 sections and clauses   numbered sections; a clause = one layout paragraph in its section (D3)
  S3 requirements           binding sentences inside each clause (over-inclusive); entity lookup order D2
  S5 graph                  documents, tiers, sections, rules, entity types, activities, drawing layers,
                            external references, profile facts, linked by typed edges
  S6 query                  `query manhole` -> the node, depth-1 and depth-2 neighbours, profile and
                            hierarchy context, in a fixed order

Output: <ENGKIT_OUT>/rules/graph.json (always). Diagnostics (--diag or RULEKIT_DIAG=1): numbered,
human-readable files in <ENGKIT_OUT>/rules/: profile.md, documents.md, hierarchy.md, sections.md,
ruleclauses.md (kept clauses with their requirements, by level), ruleclauses-excluded.md,
ruleclauses-advisory.md, ruleclauses.csv (one row per requirement), entities.md, activities.md, graph.md.

Everything here is general (vocabularies, lexicons, tiers); nothing is specific to one task. All
instances (documents, clauses, values) come from the task's own files.
"""

import csv
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

OUT = os.environ.get("ENGKIT_OUT", "/tmp/eng")
RULES = os.path.join(OUT, "rules")
DIAG = os.environ.get("RULEKIT_DIAG", "0") == "1"

# ---------------------------------------------------------------- general vocabularies (prepared in advance)
# Entity types: name -> (parent type or None, discipline, aliases). Aliases of <= 3 characters must
# match in upper case (MH, OH, UG); longer ones match case-insensitively, singular or plural.
ENTITIES = {
  # general
  "structure": (None, "general", []),
  "equipment": (None, "general", []),
  "building": ("structure", "general", []),
  "room": ("building", "general", ["electrical room", "mechanical room"]),
  "site": (None, "general", ["project site"]),
  "pavement": ("site", "civil", ["paving", "paved area", "apron", "roadway", "road", "street", "parking", "sidewalk",
                                  "runway", "taxiway"]),
  "railroad": ("site", "civil", ["rail", "railway", "rail spur", "railroad track"]),
  "channel": ("site", "civil", ["drainage channel", "ditch", "swale", "culvert", "creek", "stream"]),
  "tree": ("site", "civil", ["trees", "tree protection zone", "TPZ", "dripline", "root zone"]),
  "existing utility": ("site", "civil", ["utilities", "utility", "water main", "gas main", "sewer", "storm drain",
                                         "hydrant", "fuel line", "fueling point", "telecom duct"]),
  # electrical
  "electrical system": (None, "electrical", ["distribution system", "power system"]),
  "circuit": ("electrical system", "electrical", ["feeder", "branch circuit", "primary circuit", "secondary circuit"]),
  "conductor": ("electrical system", "electrical", ["cable", "wire", "wiring", "conductors", "MV cable"]),
  "raceway": ("electrical system", "electrical", ["conduit", "duct", "RGS", "RMC", "IMC", "EMT", "PVC conduit",
                                                  "HDPE conduit", "innerduct", "cable tray", "tray", "wireway"]),
  "ductbank": ("raceway", "electrical", ["duct bank", "duct line", "concrete-encased duct", "encased duct"]),
  "underground structure": ("structure", "electrical", ["handhole", "pull box", "pullbox", "vault", "splice box"]),
  "manhole": ("underground structure", "electrical", ["MH", "maintenance hole", "manholes"]),
  "overhead line": ("electrical system", "electrical", ["pole line", "overhead distribution", "OH", "aerial"]),
  "pole": ("structure", "electrical", ["poles", "riser pole", "guy", "anchor", "crossarm"]),
  "transformer": ("equipment", "electrical", ["pad-mounted transformer", "padmount", "xfmr"]),
  "switchgear": ("equipment", "electrical", ["switchboard", "sectionalizing", "recloser", "switch bus"]),
  "panelboard": ("equipment", "electrical", ["panelboards", "load center"]),
  "motor": ("equipment", "electrical", ["motors", "fire pump", "VFD"]),
  "generator": ("equipment", "electrical", ["genset", "emergency generator", "standby generator"]),
  "protective device": ("equipment", "electrical", ["breaker", "circuit breaker", "fuse", "relay", "OCPD",
                                                     "overcurrent", "pickup setting", "phase pickup"]),
  "grounding": ("electrical system", "electrical", ["grounding electrode", "bonding", "EGC",
                                                     "ground rod", "ground conductor"]),
  "termination": ("electrical system", "electrical", ["terminal", "lug", "splice", "termination temperature"]),
  "pv system": ("electrical system", "electrical", ["photovoltaic", "solar", "PV", "inverter", "PV module", "PV array"]),
  "battery": ("equipment", "electrical", ["BESS", "energy storage", "UPS"]),
  # civil / geotechnical
  "excavation": ("site", "civil", ["trench", "trenching", "shoring", "sloping", "benching", "dewatering",
                                    "backfill", "bedding"]),
  "soil": ("site", "civil", ["boring", "soil type", "groundwater", "water table", "subgrade", "fill",
                             "compaction", "bearing capacity"]),
  "foundation": ("structure", "structural", ["footing", "footings", "pile", "piles", "pier", "mat", "caisson"]),
  "spillway": ("structure", "civil", ["dam", "embankment", "weir", "outlet works"]),
  "drainage": ("site", "civil", ["stormwater", "detention", "inlet", "pipe", "catch basin"]),
  # structural
  "structural member": ("structure", "structural", ["beam", "girder", "column", "brace", "joist", "truss",
                                                     "structural member", "chord", "collector", "strut"]),
  "diaphragm": ("structure", "structural", ["roof deck", "floor deck", "metal deck", "sheathing", "shear wall"]),
  "connection": ("structure", "structural", ["connections", "bolt", "bolts", "anchor bolt", "fastener",
                                              "screw", "nail", "connection plate"]),
  "weld": ("connection", "structural", ["welding", "welds", "welder", "weld procedure", "WPS", "fillet weld"]),
  "concrete": ("structure", "structural", ["reinforcing", "rebar", "reinforcement", "concrete encasement",
                                            "slab", "concrete wall"]),
  "load": (None, "structural", ["dead load", "live load", "wind load", "seismic load", "snow load", "wheel load",
                                "load combination"]),
  # mechanical
  "mechanical system": (None, "mechanical", ["HVAC", "plumbing", "piping system"]),
  "cooling tower": ("equipment", "mechanical", ["cooling towers", "heat rejection", "fluid cooler", "dry cooler"]),
  "chiller": ("equipment", "mechanical", ["chillers", "chilled water"]),
  "pump": ("equipment", "mechanical", ["pumps", "pumping"]),
  "fan": ("equipment", "mechanical", ["fans", "air handler", "AHU", "CRAH", "CRAC"]),
  "piping": ("mechanical system", "mechanical", ["pipe", "pipes", "valve", "valves"]),
  "fire protection": ("mechanical system", "mechanical", ["sprinkler", "fire alarm", "fire rated", "fire partition",
                                                           "fire wall", "firestop", "fire barrier"]),
  "water": (None, "mechanical", ["makeup water", "blowdown", "water treatment", "flush"]),
  # cost / contract
  "cost item": (None, "cost", ["estimate", "cost", "price", "unit price", "bid item"]),
  "labor": ("cost item", "cost", ["labor rate", "wage", "wage determination", "craft", "crew", "labor hours",
                                  "productivity", "burden", "fringe"]),
  "equipment rate": ("cost item", "cost", ["equipment rates", "ownership and operating", "fuel", "rental"]),
  "material": ("cost item", "cost", ["materials", "material cost", "quote", "waste"]),
  "markup": ("cost item", "cost", ["overhead", "profit", "bond", "contingency", "escalation", "SIOH",
                                   "area cost factor", "ACF", "markups", "home office", "job office"]),
  "deliverable": (None, "general", ["submittal", "report", "register", "schedule", "drawing", "calculation",
                                    "memo", "study", "workbook"]),
}

# Activities: name -> (trigger terms (regex fragments), entity types it acts on)
ACTIVITIES = {
  "sizing and rating": (r"\bsiz(e|ed|ing)\b|ampacit|\brating\b|\brated\b|capacity|withstand|short[- ]circuit|fault current|"
                        r"voltage drop|load factor|derat|correction factor",
                        ["conductor", "circuit", "raceway", "transformer", "protective device", "equipment"]),
  "placement and routing": (r"\blocat(e|ed|ion)|\bplace(d|ment)?\b|\broute|routing|\bspacing\b|\bdistance\b|separat|"
                            r"clearance|\bcover\b|\bdepth\b|\bcross(ing)?\b|\bspan\b|\balign",
                            ["manhole", "underground structure", "ductbank", "raceway", "pole", "existing utility",
                             "pavement", "tree", "equipment"]),
  "method selection": (r"\bpermitted\b|\bprohibited\b|not (be )?(permitted|allowed|authorized)|\bonly\b.*\b(used|installed|permitted)|"
                       r"direct[- ]buried|encase|directional bor|\bHDD\b|jack(ed|-and)|open[- ]cut|overhead|underground",
                       ["raceway", "ductbank", "conductor", "overhead line", "excavation"]),
  "installation": (r"\binstall|pull(ing)?\b|tension|sidewall|bending radius|\bbend\b|jam ratio|\bfill\b|splic|terminat|"
                   r"support|anchor|erect", ["conductor", "raceway", "equipment", "connection"]),
  "excavation and earthwork": (r"excavat|trench|shoring|slop(e|ing)|bench|protective system|soil (type|class)|"
                               r"dewater|backfill|compact", ["excavation", "soil"]),
  "structural design": (r"\bload\b|\bshear\b|\bmoment\b|deflection|stress|capacity|diaphragm|seismic|\bwind\b|"
                        r"reinforc|concrete|steel|\bweld", ["structural member", "diaphragm", "connection",
                                                             "foundation", "concrete", "manhole"]),
  "welding": (r"\bweld|welder|\bWPS\b|\bAWS\b|preheat|\bNDT\b", ["weld", "connection"]),
  "protection and environment": (r"protect|tree|root|\bTPZ\b|erosion|environment|wetland|habitat",
                                 ["tree", "site", "existing utility"]),
  "redundancy and reliability": (r"redundan|reliab|\bbus [AB]\b|alternate|backup|n\+1|separate (source|path)",
                                 ["circuit", "ductbank", "equipment"]),
  "testing and inspection": (r"\btest|inspect|commission|witness|verif|acceptance", ["equipment", "deliverable"]),
  "cost estimating": (r"\bcost|\bprice|estimat|labor|wage|markup|overhead|profit|\bbond\b|escalat|contingen|"
                      r"\brate\b|productivity|crew|\bfuel\b|quote|area cost factor|\bSIOH\b",
                      ["cost item", "labor", "equipment rate", "material", "markup"]),
  "documentation and reporting": (r"\bsubmit|\breport|\bregister|\bschedule\b|\bdocument|record|\bcite|\blist\b|"
                                  r"workbook|template|deliverable", ["deliverable"]),
  "energy and water performance": (r"energy|efficien|\bkW\b|\bCOP\b|\bEER\b|water use|blowdown|makeup|cycles of concentration|"
                                   r"life[- ]cycle", ["cooling tower", "chiller", "pump", "fan", "water"]),
}

# Binding-language lexicon (S3). Over-inclusive on purpose.
MANDATORY = (r"\bshall\b|\bmust\b|\b(is|are) required\b|\brequired to\b|\brequires?\b|\bdo not\b|\bdoes not\b(?= (apply|govern))|"
             r"\bnot (be )?(permitted|allowed|authorized|acceptable)\b|\bprohibit\w*|\bnot to exceed\b|\bshall not\b|"
             r"\bnot less than\b|\bnot more than\b|\bno (less|more|greater|fewer) than\b|\bat (least|most)\b|"
             r"\bminimum\b|\bmaximum\b|\blimit(ed)? to\b|\bexceed\w*\b|\bin accordance with\b|\bcomply\b|\bcompliance\b|"
             r"\bpermitted only\b|\bonly\b(?=[^.]{0,60}\b(permitted|allowed|used|installed|acceptable)\b)|\bgoverns?\b|"
             r"\btakes? precedence\b|\bapplies\b|\bapply\b|\b(?:is|are) not (?:to be )?[a-z]+ed\b")
PASSIVE_NEG = r"\b(?:is|are) not (?:to be )?(?:placed|installed|used|located|routed|allowed|permitted|run|buried|applied|accepted)\b"

IMPERATIVE = (r"^(?:note:\s*|\(?[a-z0-9]{1,3}[.)]\s*)?(maintain|provide|install|use|locate|design|size|apply|include|"
              r"ensure|verify|submit|classify|calculate|compute|base|treat|report|record|list|select|price|"
              r"evaluate|assume|exclude|place|route|encase|protect|limit|keep)\b")
ADVISORY = r"\bshould\b|\bmay\b|\brecommend\w*|\bpreferred\b|\bconsider\b|\bencouraged\b"
UNIT = (r"(?:ft|feet|foot|in\.?|inch(?:es)?|mm|cm|m|km|mi|%|percent|A|kA|V|kV|kVA|MVA|kW|MW|W|HP|hp|kcmil|AWG|"
        r"lb/ft|lbf|lbs?|kips?|psi|psf|ksi|kPa|MPa|Pa|°\s?[CF]|deg(?:rees)? ?[CF]?|[CF]\b|s|sec(?:onds)?|min(?:utes)?|"
        r"h|hr|hours?|days?|years?|gpm|cfm|fpm|mph|m/s|K·m/W|°C·cm/W|Ω|ohms?|%/yr|USD|\$)")
NUM_UNIT = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(" + UNIT + r")(?![A-Za-z])")
SEC_TOKEN = re.compile(r"(?:appendix\s+([A-H])\b)|(?<![\w.])([A-Z]-\d{1,2}(?:\.\d{1,3}){0,4}|\d{1,2}(?:[-.]\d{1,3}){1,4})(?![\w.])"
                       r"(?!\s?" + UNIT + r"(?![A-Za-z]))")
COMPARATOR = (r"\bnot (less|more) than\b|\bno (less|more|greater) than\b|\bat (least|most)\b|\bminimum\b|\bmaximum\b|"
              r"\bmin\.|\bmax\.|≤|≥|<=|>=|\bor (less|more|greater)\b|\bwithin\b|\bexceed|\bup to\b|\bbeyond\b|\bbelow\b|\babove\b")

# Agencies for qualifier matching: canonical group -> patterns. A clause qualified "For the Air Force"
# applies when the project profile names the Department of the Air Force (Air Force or Space Force).
AGENCIES = {
  "Department of the Air Force": r"\bair force\b|\bspace force\b|\bUSAF\b|\bUSSF\b|\bAFCEC\b|\bAFCEE\b",
  "Department of the Army": r"\barmy\b|\bUSACE\b|corps of engineers",
  "Department of the Navy": r"\bnavy\b|\bNAVFAC\b|\bmarine corps\b|\bUSMC\b",
  "Department of Defense": r"\bDoD\b|department of defense|\bDLA\b|\bDHA\b",
  "GSA": r"\bGSA\b|general services administration",
  "Department of Energy": r"\bDOE\b|department of energy",
  "Veterans Affairs": r"\bVA\b|veterans affairs",
}
QUAL_AGENCY = re.compile(r"\b(?:for|at|on|in)\s+(?:the\s+)?(air force|space force|army|navy|marine corps|USACE|NAVFAC|"
                         r"DoD|GSA|USAF|USSF)\b(?:\s+(?:projects?|installations?|facilities|bases?))?", re.I)
QUAL_COND = re.compile(r"\b(where|when|unless|except|if|for (?:circuits?|cables?|feeders?|equipment|structures?|"
                       r"buildings?|projects?|systems?|items?|installations?)\b)[^.;:]{3,120}", re.I)

# Cross-reference patterns (document identifiers cited inside clauses).
XREF = re.compile(r"\b((?:FAA\s?)?AC[\s-]?\d{2,3}/\d{4}-\d{1,2}[A-Z]?|FAA Order \d{4}\.\d+[A-Z]?|UFC\s?\d-\d{3}-\d{2}|UFGS[\s-]?\d{2}\s?\d{2}\s?\d{2}(?:\.\d+)?|UFS\s?\d-\d{3}-\d{2}|"
                  r"NFPA\s?\d{1,4}[A-Z]?|NEC|IEEE\s?(?:Std\.?\s?)?C?\d{2,4}(?:\.\d+)*|ASTM\s?[A-Z]\s?\d{1,4}|"
                  r"\d{1,2}\s?CFR\s?\d{1,4}(?:\.\d+)*|ACI\s?\d{3}(?:\.\d)?|AISC\s?\d{3}|ASCE\s?\d{1,2}(?:-\d{2})?|"
                  r"AWS\s?D\d\.\d|ASHRAE\s?\d{1,3}(?:\.\d)?|EP\s?\d{4}-\d-\d{1,2}|EM\s?\d{3,4}-\d-\d{1,4}|"
                  r"IBC|IECC|ANSI\s?[A-Z]?\d{1,4}(?:\.\d+)*|NESC|UL\s?\d{2,4}|Section\s\d{2}\s\d{2}\s\d{2}|"
                  r"\b\d{2}\s\d{2}\s\d{2}\b)", re.I)

# Document tiers (S1): checked in this order on the file name and title. The precedence among
# governing tiers is resolved by the governance rules (G1-G14): codes are the floor; the stricter
# requirement governs where both bind; a project addendum overrides the owner standard; a project's
# own stated order of precedence (a governance clause) overrides this generic order.
TIERS = [
  ("H11", "template", "form only; never a source of requirements", r"template|\bblank\b|\bform\b"),
  ("H03", "addendum / amendment / modification", "changes earlier documents for this project",
   r"addend|amendment|\bamd\s?\d*|\bbulletin\b|change order|modification|\bmod\s?\d"),
  ("H04", "RFI response / clarification", "answers a question; binding where it says so", r"\brfi\b|request for information|clarification"),
  ("H05", "approved submittal", "approved product data; binding for that product", r"submittal|shop drawing|\bapproved\b"),
  ("H01", "code / regulation / public standard", "floor: non-negotiable for compliance",
   r"\bufc\b|\bufgs\b|\bufs\b|\bnfpa\b|\bnec\b|\bieee\b|\bansi\b|\bastm\b|\basce\b|\baci\b|\baisc\b|\baws\b|\bashrae\b|"
   r"\bibc\b|\biecc\b|\bosha\b|\bcfr\b|\biso\b|\biec\b|\bnesc\b|\bul\s?\d|\bnema\b|\baashto\b|\bfhwa\b|\bep\s?\d{4}|"
   r"\bem\s?\d{3,4}|\betl\b|\bufm\b|\bmil std|\bnfpa|engineer (pamphlet|manual)|unified facilities|\bfaa\b|\bac 150|"
   r"advisory circular|\becfr\b|\d\s?cfr\s?\d|code of federal regulations"),
  ("H06", "scope / solicitation / contract", "what is asked; binding on deliverables and method",
   r"\brfp\b|\bsow\b|statement of work|\bscope\b|solicitation|\bcontract\b|task order|instruction|section 01|^task\b"),
  ("H02", "project design criteria / owner standard", "project/owner requirements; stricter than code where they say so",
   r"design standard|design criteria|basis of design|\bbod\b|criteria|standard|guideline|policy|directive|"
   r"specification|\bspec\b|\beds\b|\bieds\b|manual"),
  ("H07", "drawing", "shows the design or existing conditions", r"drawing|\bsheet\b|\bplan\b|\b[a-z]{1,2}-\d{3}\b|\.dxf$|\.dwg$"),
  ("H08", "report / survey / data", "facts and existing conditions",
   r"report|study|survey|geotech|boring|\blog\b|test|calc|analysis|inventory|\bdata\b|schedule|settings"),
  ("H09", "vendor / cost data", "prices, rates, product data",
   r"quote|quotation|price|catalog|datasheet|data sheet|cut sheet|\brates?\b|wage|payroll|burden|ppi|index"),
  ("H10", "correspondence / administrative", "context; binding only if it says so",
   r"transmittal|letter|email|\.eml$|minutes|memo|cover|readme"),
]
TIER_OTHER = ("H12", "other / unclassified", "read in context")
TIER_INACTIVE = ("H00", "superseded / cancelled / not basis of design", "never applied; recorded as set aside")
GOVERNING = {"H01", "H02", "H03", "H04", "H05", "H06"}
CORE = {"H02", "H03", "H04", "H05", "H06"}           # the project's own governing documents
RULE_EXT = {".pdf", ".docx", ".doc", ".txt", ".md", ".eml", ".xlsx", ".xlsm", ".csv", ".tsv", ".dxf", ".html", ".htm",
            ".xml", ".rtf", ""}                     # document formats; source code and model inputs are not rule sources
GENERIC_TYPES = {"structure", "equipment", "site", "electrical system", "mechanical system", "deliverable", "load"}
SECREF = re.compile(r"[\s,]*(?:\([^)]{0,40}\)\s*,?\s*)?(?:§\s*|sec(?:tion)?\.?\s*|para(?:graph)?\.?\s*|table\s+|"
                    r"appendix\s+|chapter\s+|part\s+)?([A-Z]-\d{1,2}(?:\.\d{1,3}){0,4}|\d{1,2}(?:[-.]\d{1,3}){0,4}|[A-H](?![A-Za-z]))",
                    re.I)
LEVELS = {
  "L1": "core: the project's own governing documents (criteria, addenda, RFI responses, approved submittals, scope)",
  "L2": "adopted section: a code section cited by the project's documents",
  "L3": "cited document, in-scope entity: a code the project cites, the clause mentions an in-scope entity",
  "L3b": "cited indirectly, in-scope entity: a document cited by a code the project adopts (project -> code -> this)",
  "L4": "uncited code, in-scope entity: a public code not cited by the project, the clause mentions an in-scope entity",
  "L5": "project data / drawings / reports (non-governing; facts and conditions)",
  "X1": "excluded: cited document (directly or indirectly), but the clause mentions no in-scope entity",
  "X2": "excluded: uncited code, the clause mentions no in-scope entity",
  "X4": "excluded: inactive document (superseded / cancelled / not basis of design); recorded as set aside",
  "X5": "excluded: owner / project standard, but the clause mentions no in-scope entity",
}
INACTIVE_FLAGS = {"SUPERSEDED", "CANCELLED", "WITHDRAWN", "NOT-BASIS-OF-DESIGN", "VOID", "OBSOLETE", "ARCHIVE"}

ABBREV = {"ft", "in", "no", "fig", "sec", "para", "e.g", "i.e", "etc", "approx", "min", "max", "vol", "ch", "art",
          "rev", "inc", "u.s", "st", "dia", "nos", "pp", "ref", "eq", "eqs", "std", "amd", "mod", "dept", "co", "corp",
          "vs", "a.m", "p.m", "lb", "lbs", "sq", "cu", "yd", "hr", "sect", "tbl", "approx", "nom", "typ"}
CLAUSE_RE = re.compile(r"^\s*((?:[A-Z]-)?\d{1,2}(?:[-.]\d{1,3}){1,5}(?:\.[a-z])?|[A-Z]\.\d{1,2}(?:\.\d{1,2})*|"
                       r"(?:SECTION|Section|PART|Part|CHAPTER|Chapter|APPENDIX|Appendix|ARTICLE|Article)\s+[A-Z0-9][\w.-]*|"
                       r"(?:Table|TABLE|Figure|FIGURE)\s+[A-Z]?\d{1,2}(?:[-.]\d{1,2})*[A-Za-z]?)\.?\s+(\S.{0,160})$")
NUM_ONLY_RE = re.compile(r"^\s*((?:[A-Z]-)?\d{1,2}(?:[-.]\d{1,3}){1,5}(?:\.[a-z])?)\.?\s*$")
TOC_RE = re.compile(r"\.{5,}|(?:\. ){4,}")
INT_HEAD_RE = re.compile(r"^\s*(\d{1,2})\.?\s+([A-Z][A-Z0-9 ,/&()'-]{3,80})$")   # "4 SITE DISTRIBUTION"


def norm_key(s):
  return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def alias_regex(alias):
  if len(alias) <= 3 and alias.isupper():
    return re.compile(r"(?<![A-Za-z])" + re.escape(alias) + r"s?(?![A-Za-z])")
  a = re.escape(alias).replace(r"\ ", r"[\s-]+")
  return re.compile(r"\b" + a + r"(?:s|es)?\b", re.I)


# ---------------------------------------------------------------- S1 documents
def load_engkit():
  with open(os.path.join(OUT, "documents.json")) as f:
    return json.load(f)


def classify(doc):
  flags = set(doc.get("flags") or [])
  if flags & INACTIVE_FLAGS:
    return TIER_INACTIVE
  spaced = lambda x: re.sub(r"[_\-]+", " ", x.lower())
  base = spaced(os.path.basename(doc["path"]))
  name = base + " " + spaced(doc.get("title") or "")
  folders = [spaced(x) for x in doc["path"].split("/")[:-1]]
  for tid, label, role, pat in TIERS[:1]:
    if re.search(pat, base, re.I):
      return (tid, label, role)
  for tid, label, role, pat in TIERS[1:]:
    if re.search(pat, base if tid == "H07" else name, re.I):
      return (tid, label, role)
  folder_text = " ".join(folders)
  for tid, label, role, pat in TIERS[1:]:
    if tid != "H02" and re.search(pat, folder_text, re.I):
      return (tid, label, role)
  return TIER_OTHER


def rev_rank(rev):
  r = (rev or "").lower()
  r = re.sub(r"^(rev(ision)?|r|change|c)[ ._-]?", "", r)
  if r.isdigit():
    return (1, int(r))
  if r.isalpha():
    return (0, r)
  return (0, r)


def read_pages(doc):
  tf = doc.get("text_file")
  if not tf or not os.path.exists(tf):
    return []
  with open(tf, encoding="utf8", errors="replace") as f:
    raw = f.read()
  parts = re.split(r"^=== page (\d+) ===\n", raw, flags=re.M)
  pages = []
  for i in range(1, len(parts) - 1, 2):
    pages.append((int(parts[i]), parts[i + 1]))
  return pages


# ---------------------------------------------------------------- S2 sections and S3 candidates
def strip_running(pages):
  """Removes lines that repeat on more than 30% of pages (running headers and footers)."""
  if len(pages) < 4:
    return pages
  cnt = Counter()
  for _, t in pages:
    for l in set(x.strip() for x in t.splitlines() if x.strip()):
      cnt[l] += 1
  limit = max(3, int(0.3 * len(pages)))
  rep = {l for l, c in cnt.items() if c >= limit and len(l) < 120}
  return [(n, "\n".join(x for x in t.splitlines() if x.strip() not in rep)) for n, t in pages]


def split_sentences(text):
  text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
  text = re.sub(r"\s*\n\s*", " ", text).strip()
  out, start = [], 0
  for m in re.finditer(r"[.;!?](?=\s+(?:\(?[A-Z0-9\"“]))", text):
    end = m.end()
    prev = re.search(r"([A-Za-z.]+)\.$", text[start:end])
    if m.group(0) == "." and prev and prev.group(1).lower().rstrip(".") in ABBREV:
      continue
    if m.group(0) == "." and re.search(r"\b\d+\.$", text[start:end]) and end - start < 12:
      continue
    s = text[start:end].strip()
    if s:
      out.append(s)
    start = end
  tail = text[start:].strip()
  if tail:
    out.append(tail)
  return out


def sections_of(doc, pages):
  """Yields sections: dict(number, title, page, body lines). Line-based for prose; one per row for sheets."""
  secs = []
  cur = {"number": "", "title": "(start of document)", "page": pages[0][0] if pages else 1, "lines": []}
  sheet = doc["ext"] in (".xlsx", ".xlsm", ".csv", ".tsv")
  dxf = doc["ext"] == ".dxf"
  pending = None
  for pno, text in pages:
    for line in text.splitlines():
      s = line.strip()
      if not s:
        cur["lines"].append("")
        continue
      if TOC_RE.search(s):            # table of contents line: not content
        pending = None
        continue
      if not sheet and not dxf:
        m0 = NUM_ONLY_RE.match(s)
        if m0:                         # number alone on its line: the title follows on the next line
          pending = m0.group(1)
          continue
        if pending:
          secs.append(cur)
          cur = {"number": pending, "title": s[:120], "page": pno, "lines": [s]}
          pending = None
          continue
      if sheet:
        m = re.match(r"=== sheet (.+) ===", s)
        if m:
          secs.append(cur)
          cur = {"number": f"sheet {m.group(1)}", "title": m.group(1), "page": pno, "lines": []}
        else:
          cur["lines"].append(s.replace("\t", " | ") + ".")
          cur["lines"].append("")      # one row = one paragraph
        continue
      if dxf:
        m = re.match(r"\[(.+?)\] \(([-\d.]+), ([-\d.]+)\) (.*)", s)
        if m:
          cur["lines"].append(f"{m.group(4)} [drawing text, layer {m.group(1)}].")
          cur["lines"].append("")
        continue
      m = CLAUSE_RE.match(s) or INT_HEAD_RE.match(s)
      if m and not re.match(r"^\d{1,2}[-.]\d{1,3}[-.]\d{2,4}\b.*\d{4}", s):
        secs.append(cur)
        cur = {"number": m.group(1).strip(), "title": m.group(2).strip()[:120], "page": pno, "lines": [m.group(2)]}
      else:
        if re.match(r"^(note|notes|exception|exceptions)\s*[:.-]", s, re.I):
          cur["lines"].append("")
        cur["lines"].append(s)
  secs.append(cur)
  return [x for x in secs if any(l.strip() for l in x["lines"])]


def paragraphs(lines):
  buf = []
  for l in lines + [""]:
    if l.strip():
      buf.append(l)
    elif buf:
      yield "\n".join(buf)
      buf = []


def classify_sentence(s):
  low = s.lower()
  mand = sorted({m.group(0).lower() for m in re.finditer(MANDATORY, s, re.I)})
  imp = re.match(IMPERATIVE, low)
  adv = sorted({m.group(0).lower() for m in re.finditer(ADVISORY, s, re.I)})
  nums = [f"{a} {b}".strip() for a, b in NUM_UNIT.findall(s)]
  comp = bool(re.search(COMPARATOR, s, re.I))
  kind = None
  if re.search(r"\bshall not\b|\bmust not\b|\bdo not\b|\bnot (be )?(permitted|allowed|authorized)|\bprohibit|" + PASSIVE_NEG, low):
    kind = "prohibition"
  elif mand or imp:
    kind = "limit" if (nums and comp) else "mandatory"
  elif nums and comp:
    kind = "limit"
  elif adv:
    kind = "advisory"
  terms = mand + ([imp.group(1)] if imp else [])
  return kind, terms, adv, nums


# ---------------------------------------------------------------- build
class Graph:
  def __init__(self):
    self.nodes, self.edges, self.index = {}, [], defaultdict(set)
    self.counters = Counter()

  def add(self, prefix, width, obj, keys=()):
    self.counters[prefix] += 1
    nid = f"{prefix}{self.counters[prefix]:0{width}d}"
    obj["id"] = nid
    self.nodes[nid] = obj
    for k in keys:
      if k:
        self.index[norm_key(k)].add(nid)
    return nid

  def link(self, a, rel, b, **attr):
    self.edges.append([a, rel, b, attr] if attr else [a, rel, b])


def build(instruction=None):
  t0 = time.time()
  os.makedirs(RULES, exist_ok=True)
  ek = load_engkit()
  docs = ek["documents"]
  g = Graph()

  # hierarchy tiers
  tier_id = {}
  for tid, label, role, _ in sorted(TIERS + [TIER_OTHER + ("",), TIER_INACTIVE + ("",)], key=lambda t: t[0]):
    tier_id[tid] = g.add("H", 2, {"type": "tier", "tier": tid, "label": label, "role": role,
                                  "governing": tid in GOVERNING}, keys=[label, tid])
  g.link(tier_id["H03"], "overrides_for_project", tier_id["H02"])
  g.link(tier_id["H01"], "is_floor_for", tier_id["H02"])
  g.link(tier_id["H01"], "is_floor_for", tier_id["H03"])
  g.link(tier_id["H04"], "clarifies", tier_id["H02"])
  g.link(tier_id["H05"], "binding_for_product_under", tier_id["H02"])

  # entity types and activities
  ent_id, ent_rx = {}, {}
  for name, (parent, disc, aliases) in ENTITIES.items():
    ent_id[name] = g.add("E", 3, {"type": "entity_type", "name": name, "discipline": disc, "aliases": aliases,
                                   "source": "vocabulary"}, keys=[name] + aliases)
    ent_rx[name] = [alias_regex(a) for a in [name] + aliases]
  for name, (parent, _, _) in ENTITIES.items():
    if parent:
      g.link(ent_id[name], "is_a", ent_id[parent])
  act_id, act_rx = {}, {}
  for name, (trig, acts_on) in ACTIVITIES.items():
    act_id[name] = g.add("A", 2, {"type": "activity", "name": name, "triggers": trig}, keys=[name])
    act_rx[name] = re.compile(trig, re.I)
    for e in acts_on:
      g.link(act_id[name], "acts_on", ent_id[e])

  # S0 profile
  profile_text = []
  if instruction and os.path.exists(instruction):
    profile_text.append(("instruction", open(instruction, encoding="utf8", errors="replace").read()[:40000]))
  doc_pages = {}
  for d in docs:
    pages = read_pages(d)
    doc_pages[d["path"]] = pages
    tier = classify(d)[0]
    if tier in ("H06", "H03", "H10", "H02") and pages:
      profile_text.append((d["path"], "\n".join(t for _, t in pages[:3])[:12000]))
  agency_hits = Counter()
  agency_src = defaultdict(set)
  volts = Counter()
  for src, txt in profile_text:
    for ag, pat in AGENCIES.items():
      n = len(re.findall(pat, txt, re.I if ag not in ("Department of Defense", "GSA", "Veterans Affairs", "Department of Energy") else 0))
      if n:
        agency_hits[ag] += n
        agency_src[ag].add(src)
    for v in re.findall(r"\b(\d{1,3}(?:\.\d{1,2})?)\s?kV\b", txt):
      volts[v + " kV"] += 1
  prof = {}
  for ag, n in agency_hits.most_common():
    prof[ag] = g.add("P", 2, {"type": "profile", "field": "agency", "value": ag, "mentions": n,
                              "sources": sorted(agency_src[ag])[:6]}, keys=[ag])
  for v, n in volts.most_common(4):
    g.add("P", 2, {"type": "profile", "field": "voltage class", "value": v, "mentions": n}, keys=[v])

  # S1 documents
  doc_id = {}
  for d in docs:
    tid, label, role = classify(d)
    nid = g.add("D", 3, {"type": "document", "path": d["path"], "ext": d["ext"], "title": d.get("title", ""),
                         "revision": d.get("revision", ""), "flags": d.get("flags", []), "tier": tid, "tier_label": label,
                         "status": "inactive" if tid == "H00" else "current", "relations": d.get("relations", []),
                         "pages": d.get("pages") or d.get("sheets") or "",
                         # a reference folder is recorded, never a reason to exclude (decision D1, 2026-11-15)
                         "in_reference_folder": any(re.fullmatch(r"(\d+[ _-]?)?(reference|references|background|informational|info)",
                                                                 x.lower()) for x in d["path"].split("/")[:-1])},
                keys=[os.path.basename(d["path"]), os.path.splitext(os.path.basename(d["path"]))[0]])
    doc_id[d["path"]] = nid
    g.link(nid, "in_tier", tier_id[tid])
  for key, paths in (ek.get("revision_groups") or {}).items():
    ranked = sorted(paths, key=lambda p: rev_rank(g.nodes[doc_id[p]]["revision"]))
    newest = ranked[-1]
    for p in ranked[:-1]:
      if g.nodes[doc_id[p]]["revision"] and g.nodes[doc_id[p]]["revision"] != g.nodes[doc_id[newest]]["revision"]:
        g.link(doc_id[p], "older_revision_of", doc_id[newest])
        if g.nodes[doc_id[p]]["status"] == "current":
          g.nodes[doc_id[p]]["status"] = "older revision (check)"
      else:
        g.link(doc_id[p], "same_document_as", doc_id[newest])

  # identifier lookup for cross-references
  doc_ident = {nid: ident(g.nodes[nid]["path"] + " " + g.nodes[nid]["title"]) for nid in doc_id.values()}
  ext_ref = {}

  # drawing layers -> entity types (for later geometry checks)
  for d in docs:
    if d["ext"] != ".dxf":
      continue
    pages = doc_pages.get(d["path"]) or []
    txt = "\n".join(t for _, t in pages)
    for m in re.finditer(r"^\s{2}([^:\n]+): \{(.+?)\}\s+drawn length ([\d.]+)", txt, re.M):
      lay = m.group(1).strip()
      words = re.sub(r"[_\-]+", " ", lay)
      ents = sorted(e for e, rxs in ent_rx.items() if any(r.search(words) for r in rxs))
      lid = g.add("L", 3, {"type": "drawing_layer", "doc": doc_id[d["path"]], "layer": lay, "entities": m.group(2)[:120],
                           "drawn_length": float(m.group(3)), "maps_to": ents}, keys=[lay])
      g.link(lid, "in_doc", doc_id[d["path"]])
      for e in ents:
        g.link(lid, "depicts", ent_id[e])


  # in-scope entity set (R3): entity types named in the instruction, scope/addendum documents, templates,
  # and drawing layers. Generic roots never count; ancestors of in-scope types are in scope too.
  scope_hits = defaultdict(Counter)
  srcs = []
  if instruction and os.path.exists(instruction):
    srcs.append(("instruction", open(instruction, encoding="utf8", errors="replace").read(), 1))
  for d in docs:
    tid = classify(d)[0]
    scope_doc = tid in ("H06", "H11") or (tid == "H03" and re.search(TIERS[5][3], re.sub(r"[_\-]+", " ", d["path"].lower())))
    if scope_doc and doc_pages.get(d["path"]):
      srcs.append((os.path.basename(d["path"]), "\n".join(t for _, t in doc_pages[d["path"]][:15]), 1 if tid == "H11" else 2))
  for src, txt, need in srcs:
    for e, rxs in ent_rx.items():
      c = sum(len(r.findall(txt)) for r in rxs)
      if c >= need:
        scope_hits[e][src] += c
  for x in g.nodes.values():
    if x["type"] == "drawing_layer":
      for e in x["maps_to"]:
        scope_hits[e]["drawing layer " + x["layer"]] += 1
  in_scope = {e for e in scope_hits if e not in GENERIC_TYPES}
  parent_of = {k: v[0] for k, v in ENTITIES.items()}
  for e in list(in_scope):
    p = parent_of.get(e)
    while p and p not in GENERIC_TYPES:
      in_scope.add(p)
      p = parent_of.get(p)
  for e in sorted(in_scope):
    hits = scope_hits.get(e) or Counter({"parent of an in-scope type": 1})
    pid = g.add("P", 2, {"type": "profile", "field": "in-scope entity", "value": e, "mentions": sum(hits.values()),
                         "sources": [f"{k} ({v})" for k, v in hits.most_common(5)]}, keys=[])
    g.link(pid, "scopes", ent_id[e])

  # S2/S3 sections, clauses (layout paragraphs) and requirements (binding sentences), decisions D2/D3
  stats = Counter()
  for d in docs:
    pages = doc_pages.get(d["path"]) or []
    if not pages:
      continue
    did = doc_id[d["path"]]
    dn = g.nodes[did]
    if dn["tier"] == "H11" or d["ext"] not in RULE_EXT:
      continue
    pages = strip_running(pages)
    titles = {}                                       # section number -> title, for the parent-section step
    for sec in sections_of(d, pages):
      sid = g.add("S", 4, {"type": "section", "doc": did, "number": sec["number"], "title": sec["title"],
                           "page": sec["page"]}, keys=[f"{os.path.basename(d['path'])} {sec['number']}"] if sec["number"] else [])
      g.link(sid, "in_doc", did)
      if sec["number"]:
        titles.setdefault(sec["number"], sec["title"])
      sec_ents = ents_in(ent_rx, sec["title"])
      par_ents, par_src = set(), ""
      for pn in parent_numbers(sec["number"]):
        pe = ents_in(ent_rx, titles.get(pn, ""))
        if pe:
          par_ents, par_src = pe, f"parent section §{pn}"
          break
      ncl = nreq = 0
      for ctext in clause_blocks(sec["lines"]):
        sents = [s for s in split_sentences(ctext) if len(s) >= 12 and len(re.findall(r"[A-Za-z]", s)) >= 8]
        sents = [s for s in sents if not is_heading(s)]
        if not sents:
          continue
        own = [ents_in(ent_rx, s) for s in sents]
        info = []
        for i, s in enumerate(sents):
          kind, terms, adv, nums = classify_sentence(s)
          if dn["tier"] in CORE and XREF.search(s) and kind in (None, "advisory"):
            kind = "adoption"          # the project's own document points to another document
          info.append((kind, terms, adv, nums))
        if not any(k for k, _, _, _ in info):
          continue
        # clause entities: all sentences, else section title, else parent section titles
        cl_ents = set().union(*own)
        if cl_ents:
          cl_src = {e: "clause" for e in cl_ents}
        elif sec_ents:
          cl_src = {e: "section" for e in sec_ents}
        elif par_ents:
          cl_src = {e: par_src for e in par_ents}
        else:
          cl_src = {}
        q = QUAL_AGENCY.search(ctext)
        quals = []
        if q:
          ag = next((a for a, p in AGENCIES.items() if re.search(p, q.group(0), re.I)), None)
          quals.append({"kind": "agency", "text": q.group(0), "agency": ag,
                        "match": "matches profile" if ag in prof else "not in profile"})
        binding = any(k and k != "advisory" for k, _, _, _ in info)
        cid = g.add("C", 5, {"type": "clause", "doc": did, "section": sid, "clause": sec["number"],
                             "section_title": sec["title"], "page": sec["page"], "tier": dn["tier"],
                             "doc_status": dn["status"], "kind": "binding" if binding else "advisory",
                             "text": ctext[:2500], "entities": sorted(cl_src), "entity_source": cl_src,
                             "qualifiers": quals, "requirements": [], "cites": []})
        g.link(cid, "in_section", sid)
        for e, src in sorted(cl_src.items()):
          g.link(cid, "constrains", ent_id[e], source=src)
        for qd in quals:
          if qd["agency"] in prof:
            g.link(cid, "qualified_by", prof[qd["agency"]])
        ncl += 1
        stats["clause " + g.nodes[cid]["kind"]] += 1
        for i, s in enumerate(sents):
          kind, terms, adv, nums = info[i]
          if not kind:
            continue
          # D2 lookup order: sentence -> clause (pronoun: nearest earlier sentence) -> section -> parent sections
          if own[i]:
            ents, src = own[i], "sentence"
          else:
            ents, src = set(), ""
            if PRONOUN_START.match(s):
              for j in range(i - 1, -1, -1):
                if own[j]:
                  ents, src = own[j], "clause (previous sentence)"
                  break
            if not ents:
              rest = set().union(*(own[:i] + own[i + 1:])) if len(own) > 1 else set()
              if rest:
                ents, src = rest, "clause"
            if not ents and sec_ents:
              ents, src = sec_ents, "section"
            if not ents and par_ents:
              ents, src = par_ents, par_src
            if not ents:
              src = "unresolved"
          rquals = [dict(x) for x in quals]
          for c in QUAL_COND.finditer(s):
            rquals.append({"kind": "condition", "text": c.group(0)[:140], "match": "unresolved (S4)"})
          cites, cite_secs = parse_cites(s)
          acts = sorted(a for a, rx in act_rx.items() if rx.search(s))
          rid = g.add("R", 5, {"type": "requirement", "kind": kind, "text": s[:900], "clause_id": cid, "doc": did,
                               "section": sid, "clause": sec["number"], "section_title": sec["title"], "page": sec["page"],
                               "tier": dn["tier"], "doc_status": dn["status"], "terms": terms[:8], "advisory_terms": adv,
                               "values": nums[:8], "entities": sorted(ents), "entity_source": src, "activities": acts,
                               "qualifiers": rquals, "cites": cites, "cite_sections": [list(x) for x in cite_secs if x[1]]})
          g.nodes[cid]["requirements"].append(rid)
          g.nodes[cid]["cites"] = sorted(set(g.nodes[cid]["cites"]) | set(cites))
          nreq += 1
          stats["requirement " + kind] += 1
          g.link(rid, "part_of", cid)
          for e in sorted(ents):
            g.link(rid, "constrains", ent_id[e], source=src)
          for a in acts:
            g.link(rid, "governs", act_id[a])
          for c in cites:
            ci = ident(c)
            hit = [nid for nid, x in doc_ident.items() if ci and ci in x and nid != did]
            if hit:
              for h in hit[:3]:
                g.link(rid, "cites", h)
                for ref, sr in cite_secs:
                  if sr and ident(ref) == ci:
                    g.link(rid, "cites_section", h, section=sr)
            else:
              if ci not in ext_ref:
                ext_ref[ci] = g.add("X", 3, {"type": "external_reference", "name": c, "in_corpus": False}, keys=[c])
              g.link(rid, "cites", ext_ref[ci])
          if GOVERNANCE_RE.search(s):
            g.nodes[rid]["governance"] = True
            g.link(rid, "states_precedence", tier_id[dn["tier"]])
      g.nodes[sid]["clauses"] = ncl
      g.nodes[sid]["requirements"] = nreq

  # relevance levels per clause (R1, R3, R9; decision D1), copied to its requirements
  adopted_docs, adopted_secs = set(), defaultdict(set)
  for e in g.edges:
    src = g.nodes[e[0]]
    if e[1] in ("cites", "cites_section") and src["type"] == "requirement" and src["tier"] in CORE \
       and src["doc_status"] == "current" and src["kind"] != "advisory":
      adopted_docs.add(e[2])
      if e[1] == "cites_section":
        adopted_secs[e[2]].add(e[3]["section"])
  chain_docs = set()                                  # cited by a document the project adopts (one more step)
  for e in g.edges:
    if e[1] == "cites" and g.nodes[e[0]]["type"] == "requirement" and g.nodes[e[0]]["doc"] in adopted_docs \
       and g.nodes[e[2]]["type"] == "document" and e[2] not in adopted_docs and g.nodes[e[2]]["tier"] not in CORE:
      chain_docs.add(e[2])

  def sec_adopted(doc, num):
    nl = (num or "").lower()
    if not nl:
      return None
    for p in adopted_secs.get(doc, ()):
      pl = p.lower()
      if nl == pl or nl.startswith(pl + ".") or nl.startswith(pl + "-") or nl == f"appendix {pl}":
        return p
    return None

  for x in g.nodes.values():
    if x["type"] != "clause":
      continue
    hit = bool(set(x["entities"]) & in_scope)
    t, doc = x["tier"], x["doc"]
    if t == "H00" or x["doc_status"].startswith("inactive"):
      lv = "X4"
    elif t in CORE:
      lv = "L1" if (t != "H02" or hit) else "X5"
    elif sec_adopted(doc, x["clause"]):
      lv = "L2"
      x["adopted_as"] = sec_adopted(doc, x["clause"])
    elif doc in adopted_docs:
      lv = "L3" if hit else "X1"
    elif doc in chain_docs:
      lv = "L3b" if hit else "X1"
    elif t in ("H07", "H08", "H09", "H10", "H12"):
      lv = "L5"
    else:
      lv = "L4" if hit else "X2"
    x["relevance"] = lv
    for r in x["requirements"]:
      g.nodes[r]["relevance"] = lv
  for d, secs in adopted_secs.items():
    g.nodes[d]["adopted_sections"] = sorted(secs)
  for d in adopted_docs:
    g.nodes[d]["adopted_by_project"] = True
  for d in chain_docs:
    g.nodes[d]["cited_indirectly"] = True

  data = {"built": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t0, 1),
          "nodes": g.nodes, "edges": g.edges, "index": {k: sorted(v) for k, v in g.index.items()},
          "stats": dict(stats)}
  with open(os.path.join(RULES, "graph.json"), "w") as f:
    json.dump(data, f)
  counts = Counter(n["type"] for n in g.nodes.values())
  print(f"rule graph: {dict(counts)}, {len(g.edges)} edges, {data['seconds']} s -> {RULES}/graph.json")
  print(level_table(data))
  if DIAG:
    write_diagnostics(data)
    print(f"diagnostics written to {RULES}/")


# ---------------------------------------------------------------- helpers for S2/S3
PRONOUN_START = re.compile(r"^(?:note:\s*|\(?[a-z0-9]{1,3}[.)]\s*)?(it|its|they|their|them|this|these|those|that|such|"
                           r"the same|each|either|both|which|said)\b", re.I)
GOVERNANCE_RE = re.compile(r"order of precedence|takes? precedence|shall govern|\bgoverns?\b|in case of conflict|"
                           r"in the event of (a )?conflict|more stringent|most stringent|stricter", re.I)
def is_heading(t):
  """A short title-case line with no binding words ("Design Loading.", "Pole Types"): context, not a rule."""
  t = t.strip()
  w = re.findall(r"[A-Za-z][\w'/-]*", t)
  if not w or len(t) > 70 or len(w) > 7 or re.search(MANDATORY, t, re.I) or re.search(r"\d\s?" + UNIT, t):
    return False
  return all(x[0].isupper() for x in w if len(x) > 3)


LIST_ITEM = re.compile(r"^(?:[•▪◦●\-–*]|\(?[a-z]{1,2}[.)]|\(?\d{1,2}[.)])\s")


def ents_in(ent_rx, text):
  return {e for e, rxs in ent_rx.items() if text and any(r.search(text) for r in rxs)}


def ident(s):
  return re.sub(r"[^a-z0-9]", "", s.lower())


def parent_numbers(num):
  """§3-11.5.5 -> 3-11.5, 3-11, 3; 3.7.9 -> 3.7, 3; B-2.1 -> B-2, B."""
  out, x = [], num or ""
  if not re.match(r"^(?:[A-Z]-)?\d", x):
    return out
  while True:
    m = re.match(r"^(.*\w)[.-][^.-]+$", x)
    if not m:
      break
    x = m.group(1)
    out.append(x)
  return out


def clause_blocks(lines):
  """Layout paragraphs of a section, cleaned up (decision D3). Returns clause texts."""
  out, kinds = [], []                      # kinds: "text", "list", "table"
  head = ""
  for b in paragraphs(lines):
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", b)
    t = re.sub(r"\s*\n\s*", " ", t).strip()
    if not t:
      continue
    if is_heading(t):                      # heading block: carried into the next clause as context
      head = (head + " " + t).strip()
      continue
    if head:
      t = head.rstrip(".:") + ": " + t
      head = ""
    if out:
      prev, pk = out[-1], kinds[-1]
      short = len(t) < 40 and not re.search(r"[.!?]$", t)
      if prev.endswith(":") or (pk == "list" and LIST_ITEM.match(t)):
        out[-1] = prev + " " + t; kinds[-1] = "list"          # lead-in ':' + its list items
        continue
      if not re.search(r"[.:;!?)\]\"”]$", prev) and re.match(r"^[a-z(,;]", t):
        out[-1] = prev + " " + t                               # broken across a page or column
        continue
      if short and (pk == "table" or (len(prev) < 40 and not re.search(r"[.!?]$", prev))) and len(prev) < 1200:
        out[-1] = prev + " | " + t; kinds[-1] = "table"        # run of short cells
        continue
    out.append(t)
    kinds.append("text")
  res = []
  for t in out:                                                # split very long blocks at sentence boundaries
    if len(t) <= 2000:
      res.append(t)
      continue
    buf = ""
    for s in split_sentences(t):
      if buf and len(buf) + len(s) > 1500:
        res.append(buf)
        buf = ""
      buf = (buf + " " + s).strip()
    if buf:
      res.append(buf)
  return res


def parse_cites(s):
  """Document identifiers in a sentence, each with every section number listed after it."""
  cites, cite_secs = [], []
  ms = list(XREF.finditer(s))
  for i, m in enumerate(ms):
    ref = re.sub(r"\s+", " ", m.group(0)).strip()
    cites.append(ref)
    seg = s[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(s)]
    seg = re.sub(r"^\s*\([^)]{0,40}\)", "", seg)              # "(2016, Change 3)"
    here = []
    sm = re.match(r"[\s,]*(?:§\s*|sec(?:tion)?\.?\s*|para(?:graph)?\.?\s*|part\s+)?(\d{1,2})(?![\w.-])", seg, re.I)
    if sm and (ref.upper().startswith("UFGS") or re.match(r"\d{2} \d{2}", ref) or "section" in ref.lower()):
      here.append(sm.group(1))                                 # "UFGS 33 71 02 3" = part 3
    for t in SEC_TOKEN.finditer(seg):
      here.append(t.group(1) or t.group(2))
    cite_secs += [(ref, x) for x in here] or [(ref, "")]
  return sorted(set(cites)), cite_secs


def level_table(g):
  cl = Counter(x["relevance"] for x in g["nodes"].values() if x["type"] == "clause" and x["kind"] == "binding")
  rq = Counter(x["relevance"] for x in g["nodes"].values() if x["type"] == "requirement" and x["kind"] != "advisory")
  L = ["| level | meaning | clauses | requirements |", "|---|---|---|---|"]
  for k in LEVELS:
    L.append(f"| {k} | {LEVELS[k]} | {cl.get(k, 0)} | {rq.get(k, 0)} |")
  L.append(f"| total | | {sum(cl.values())} | {sum(rq.values())} |")
  return "\n".join(L)


# ---------------------------------------------------------------- graph access
def load_graph():
  with open(os.path.join(RULES, "graph.json")) as f:
    d = json.load(f)
  out_e, in_e = defaultdict(list), defaultdict(list)
  for e in d["edges"]:
    out_e[e[0]].append(e)
    in_e[e[2]].append(e)
  return d, out_e, in_e


def label(n):
  t = n["type"]
  if t == "document":
    return f"{n['id']} {os.path.basename(n['path'])} [{n['tier']}, {n['status']}]"
  if t == "requirement":
    return f"{n['id']} ({n['kind']}) {n['text'][:160]}"
  if t == "clause":
    return f"{n['id']} §{n['clause'] or '-'} {n['text'][:120]}"
  if t == "section":
    return f"{n['id']} §{n['number']} {n['title'][:60]}"
  if t in ("entity_type", "activity"):
    return f"{n['id']} {n['name']}"
  if t == "tier":
    return f"{n['id']} {n['tier']} {n['label']}"
  if t == "profile":
    return f"{n['id']} {n['field']}: {n['value']}"
  if t == "drawing_layer":
    return f"{n['id']} layer {n['layer']}"
  if t == "external_reference":
    return f"{n['id']} {n['name']} (not in corpus)"
  return n["id"]


def req_line(r, indent="  "):
  q = "; ".join(f"{x['text']} -> {x['match']}" for x in r.get("qualifiers", []) if x["kind"] == "condition")
  return (f"{indent}- **{r['id']}** ({r['kind']}) {r['text'][:400]}"
          + (f"  _values: {', '.join(r['values'])}_" if r["values"] else "")
          + (f"  _entity: {', '.join(r['entities'])} ({r['entity_source']})_" if r["entities"] else "  _entity: unresolved_")
          + (f"  _condition: {q}_" if q else "")
          + (f"  _cites: {', '.join(r['cites'])}_" if r["cites"] else ""))


def clause_block(g, c, full=True, req_filter=None):
  n = g["nodes"]
  d = n[c["doc"]]
  ents = ", ".join(f"{e} ({s})" for e, s in sorted(c["entity_source"].items())) or "none"
  qual = "; ".join(f"{q['text']} -> {q['match']}" for q in c["qualifiers"])
  L = [f"### {c['id']} [{c.get('relevance', '?')}] {os.path.basename(d['path'])} §{c['clause'] or '-'} "
       f"p.{c['page']} [{c['tier']}, {c['doc_status']}]" + (f" (adopted as §{c['adopted_as']})" if c.get("adopted_as") else ""),
       "> " + (c["text"] if full else c["text"][:500]),
       f"- clause entities: {ents}" + (f" | qualifier: {qual}" if qual else "")]
  for rid in c["requirements"]:
    r = n[rid]
    if req_filter is None or req_filter(r):
      L.append(req_line(r))
  return L


def resolve(g, key):
  k = norm_key(key)
  if key in g["nodes"]:
    return [key]
  if k in g["index"]:
    return g["index"][k]
  hits = [nid for kk, ids in g["index"].items() if k and k in kk for nid in ids]
  return sorted(set(hits))[:10]


def query(key, depth=2, max_clauses=60):
  g, out_e, in_e = load_graph()
  n = g["nodes"]
  ids = resolve(g, key)
  if not ids:
    print(f"no node for '{key}'. Try an entity, activity, document name, clause, or node id.")
    return
  L = []
  for nid in ids[:3]:
    node = n[nid]
    L.append(f"# {label(node)}")
    L.append("```\n" + json.dumps({k: v for k, v in node.items() if k not in ("triggers",)}, indent=1)[:1500] + "\n```")
    targets = [nid]
    if node["type"] == "entity_type":      # inherit from ancestor types (not generic roots)
      cur = nid
      while True:
        up = [e[2] for e in out_e[cur] if e[1] == "is_a"]
        if not up or n[up[0]]["name"] in GENERIC_TYPES:
          break
        cur = up[0]
        targets.append(cur)
      kids = [e[0] for e in in_e[nid] if e[1] == "is_a"]
      L.append(f"Type chain: {' -> '.join(n[t]['name'] for t in targets)}"
               + (f"; subtypes: {', '.join(n[k]['name'] for k in kids)}" if kids else ""))
    tnames = {n[t]["name"] for t in targets if "name" in n[t]}
    clauses, seen, groups = [], set(), defaultdict(list)
    for t in targets:
      for e in in_e[t]:
        src = n[e[0]]
        if src["type"] == "clause" and src["id"] not in seen:
          seen.add(src["id"])
          clauses.append(src)
        elif src["type"] not in ("clause", "requirement") and e[1] != "is_a":
          groups[f"{e[1]} (in)"].append(src)
      for e in out_e[t]:
        if e[1] != "is_a":
          groups[f"{e[1]} (out)"].append(n[e[2]])
    kept = sorted([c for c in clauses if c.get("relevance", "X")[0] == "L" and c["kind"] == "binding"],
                  key=lambda c: (c["relevance"], c["doc"], c["page"]))
    inactive = [c for c in clauses if c.get("relevance") == "X4" and c["kind"] == "binding"]
    excl = Counter(c["relevance"] for c in clauses if c.get("relevance", "")[:1] == "X" and c["kind"] == "binding")
    adv = sum(1 for c in clauses if c["kind"] == "advisory" and c["doc_status"] == "current")
    L.append(f"\n## Depth 1: binding clauses ({len(kept)} kept, by level: "
             f"{dict(sorted(Counter(c['relevance'] for c in kept).items()))}; excluded {dict(sorted(excl.items()))}; "
             f"{adv} advisory)")
    for c in kept[:max_clauses]:
      L += clause_block(g, c, full=False, req_filter=lambda r: r["kind"] != "advisory")
    if len(kept) > max_clauses:
      L.append(f"- ... {len(kept) - max_clauses} more clauses (see ruleclauses.md)")
    if inactive:
      L.append("\n### Clauses in inactive or older-revision documents (record as set aside; never apply)")
      for c in inactive[:15]:
        L.append(f"- {c['id']} {os.path.basename(n[c['doc']]['path'])} §{c['clause']}: {c['text'][:200]}")
    for rel, items in sorted(groups.items()):
      L.append(f"\n## Depth 1: {rel}")
      for it in items[:40]:
        L.append(f"- {label(it)}")
    if depth >= 2:
      L.append("\n## Depth 2")
      docs = Counter(c["doc"] for c in kept)
      L.append("Source documents of these clauses (tier, status):")
      for d, k in docs.most_common():
        L.append(f"- {label(n[d])}: {k} clauses")
      cited, co, acts = Counter(), Counter(), Counter()
      for c in kept:
        for e in c["entities"]:
          if e not in tnames:
            co[e] += 1
        for rid in c["requirements"]:
          for e in out_e[rid]:
            if e[1] == "cites":
              cited[e[2]] += 1
          for a in n[rid]["activities"]:
            acts[a] += 1
      if cited:
        L.append("Documents these clauses cite:")
        for c, k in cited.most_common(15):
          L.append(f"- {label(n[c])}: cited {k}x")
      if co:
        L.append("Related entity types (in the same clauses): " + ", ".join(f"{x} ({k})" for x, k in co.most_common(15)))
      if acts:
        L.append("Activities of these requirements: " + ", ".join(f"{a} ({k})" for a, k in acts.most_common()))
  L.append("\n## Context (always attached)")
  prof = [x for x in n.values() if x["type"] == "profile"]
  L.append("Project profile: " + "; ".join(f"{p['field']} = {p['value']} ({p['mentions']} mentions)" for p in prof
                                            if p["field"] != "in-scope entity"))
  L.append("In-scope entity types: " + ", ".join(p["value"] for p in prof if p["field"] == "in-scope entity"))
  gov = [x for x in n.values() if x["type"] == "requirement" and x.get("governance") and x["doc_status"] == "current"
         and x["tier"] in GOVERNING]
  L.append(f"Governance statements (stated precedence) in governing documents: {len(gov)}")
  for r in gov[:8]:
    L.append(f"- {r['id']} {os.path.basename(n[r['doc']]['path'])} §{r['clause']}: {r['text'][:300]}")
  L.append("Generic hierarchy: H01 codes = floor; H02 project criteria / owner standards; H03 addenda override H02 "
           "for this project; H04 RFI responses; H05 approved submittals; stricter governs where both bind; the "
           "project's own stated order of precedence overrides this generic order.")
  print("\n".join(L))


# ---------------------------------------------------------------- diagnostics files
def write_diagnostics(g):
  n = g["nodes"]
  out_e, in_e = defaultdict(list), defaultdict(list)
  for e in g["edges"]:
    out_e[e[0]].append(e)
    in_e[e[2]].append(e)
  by = defaultdict(list)
  for x in n.values():
    by[x["type"]].append(x)
  W = lambda name, lines: open(os.path.join(RULES, name), "w", encoding="utf8").write("\n".join(lines) + "\n")
  clauses, reqs = by["clause"], by["requirement"]
  cl_by_doc = Counter(c["doc"] for c in clauses if c["kind"] == "binding")
  rq_by_doc = Counter(r["doc"] for r in reqs if r["kind"] != "advisory")

  L = ["# Project profile (S0)", "", "Extracted deterministically from the instruction (if given) and the first pages "
       "of scope, addendum, criteria and correspondence documents. Agency values resolve clause qualifiers; in-scope "
       "entity types drive the relevance levels.", "",
       "| id | field | value | mentions | sources |", "|---|---|---|---|---|"]
  for p in by["profile"]:
    L.append(f"| {p['id']} | {p['field']} | {p['value']} | {p['mentions']} | {', '.join(p.get('sources', []))[:200]} |")
  W("profile.md", L)

  L = ["# Documents (S1)", "", f"{len(by['document'])} documents. Tier from file name/title (general patterns); status "
       "from engkit flags and revision groups. A reference folder is a flag, never a reason to exclude (D1).", "",
       "| id | document | tier | status | rev | flags | binding clauses | requirements | adopted by project | relations |",
       "|---|---|---|---|---|---|---|---|---|---|"]
  for d in by["document"]:
    rel = [f"{e[1]} {e[2]}" for e in out_e[d["id"]] if e[1] in ("older_revision_of", "same_document_as")]
    adopted = ("yes" + (": " + ", ".join(d.get("adopted_sections", []))[:120] if d.get("adopted_sections") else "")) \
        if d.get("adopted_by_project") else ("indirectly (cited by an adopted code)" if d.get("cited_indirectly") else "")
    L.append(f"| {d['id']} | {d['path']} | {d['tier']} {d['tier_label']} | {d['status']} | {d['revision']} | "
             f"{','.join(d['flags'] + (['in reference folder'] if d.get('in_reference_folder') else []))} | "
             f"{cl_by_doc.get(d['id'], 0)} | {rq_by_doc.get(d['id'], 0)} | {adopted} | {'; '.join(rel + d.get('relations', []))[:200]} |")
  W("documents.md", L)

  L = ["# Hierarchy (S1)", "", "## Tiers", "", "| id | tier | label | governing | role | documents |", "|---|---|---|---|---|---|"]
  for h in by["tier"]:
    docs_in = [e[0] for e in in_e[h["id"]] if e[1] == "in_tier"]
    L.append(f"| {h['id']} | {h['tier']} | {h['label']} | {'yes' if h['governing'] else 'no'} | {h['role']} | {len(docs_in)} |")
  L += ["", "## Tier relations (general governance rules)"]
  for e in g["edges"]:
    if n[e[0]]["type"] == "tier" and n[e[2]]["type"] == "tier":
      L.append(f"- {label(n[e[0]])} **{e[1]}** {label(n[e[2]])}")
  L += ["", "## Documents per tier"]
  for h in by["tier"]:
    docs_in = [e[0] for e in in_e[h["id"]] if e[1] == "in_tier"]
    if docs_in:
      L.append(f"\n### {h['id']} {h['tier']} {h['label']}")
      for d in docs_in:
        L.append(f"- {d} {n[d]['path']} ({n[d]['status']})")
  L += ["", "## Document relations (revisions)"]
  for e in g["edges"]:
    if e[1] in ("older_revision_of", "same_document_as"):
      L.append(f"- {label(n[e[0]])} **{e[1]}** {label(n[e[2]])}")
  L += ["", "## Governance statements (the documents' own statements of precedence)"]
  for r in reqs:
    if r.get("governance"):
      L.append(f"- {r['id']} [{r.get('relevance')}] {os.path.basename(n[r['doc']]['path'])} §{r['clause']} "
               f"[{r['tier']}, {r['doc_status']}]: {r['text'][:400]}")
  W("hierarchy.md", L)

  L = ["# Sections (S2)", "", "| id | document | number | title | page | clauses | requirements |", "|---|---|---|---|---|---|---|"]
  for s in by["section"]:
    if s.get("clauses"):
      L.append(f"| {s['id']} | {os.path.basename(n[s['doc']]['path'])} | {s['number']} | {s['title'][:70]} | {s['page']} | "
               f"{s['clauses']} | {s['requirements']} |")
  W("sections.md", L)

  table = level_table(g)
  src = Counter(r["entity_source"].split(" §")[0] for r in reqs if r["kind"] != "advisory")
  intro = ("A **clause** (C) is one layout paragraph in its numbered section; a **requirement** (R) is one binding "
           "sentence inside it (decision D3). Relevance is decided per clause by deterministic criteria (document "
           "tier, adoption by the project's own documents, in-scope entity types; D1) and copied to its "
           "requirements. Each requirement's entity comes from the D2 lookup order, and its source is shown. Kept: "
           "L1-L5 (this file). Excluded: X1-X5 with their reason (ruleclauses-excluded.md); nothing is dropped "
           "silently.\n\n" + table + "\n\nRequirement entity sources: " +
           ", ".join(f"{k}: {v}" for k, v in src.most_common()))

  def by_level(sel, title):
    L = [f"# {title}", "", intro, ""]
    for k in LEVELS:
      part = sorted([c for c in sel if c.get("relevance") == k], key=lambda c: (c["doc"], c["id"]))
      if not part:
        continue
      L.append(f"\n# {k}: {LEVELS[k]} ({len(part)} clauses)")
      cur = None
      for c in part:
        if c["doc"] != cur:
          cur = c["doc"]
          L.append(f"\n## {label(n[cur])}\n")
        L += clause_block(g, c, req_filter=lambda r: r["kind"] != "advisory") + [""]
    return L
  binding = [c for c in clauses if c["kind"] == "binding"]
  W("ruleclauses.md", by_level([c for c in binding if c["relevance"].startswith("L")], "Rule clauses: kept"))
  W("ruleclauses-excluded.md", by_level([c for c in binding if c["relevance"].startswith("X")],
                                        "Rule clauses: excluded, with reason"))
  adv = sorted([c for c in clauses if c["kind"] == "advisory"], key=lambda c: (c["doc"], c["id"]))
  L = ["# Advisory clauses (should / may / recommended only)", "", f"{len(adv)} clauses. Not binding unless a governing "
       "document adopts them.", ""]
  for c in adv:
    L += clause_block(g, c) + [""]
  W("ruleclauses-advisory.md", L)

  with open(os.path.join(RULES, "ruleclauses.csv"), "w", newline="", encoding="utf8") as f:
    w = csv.writer(f)
    w.writerow(["requirement_id", "clause_id", "relevance", "kind", "document", "tier", "doc_status", "clause", "section_title",
                "page", "requirement_text", "values", "entities", "entity_source", "activities", "conditions", "cites",
                "clause_entities", "clause_qualifiers", "clause_text"])
    for r in reqs:
      c = n[r["clause_id"]]
      w.writerow([r["id"], c["id"], r.get("relevance", ""), r["kind"], n[r["doc"]]["path"], r["tier"], r["doc_status"],
                  r["clause"], r["section_title"], r["page"], r["text"], "; ".join(r["values"]), "; ".join(r["entities"]),
                  r["entity_source"], "; ".join(r["activities"]),
                  "; ".join(q["text"] for q in r["qualifiers"] if q["kind"] == "condition"), "; ".join(r["cites"]),
                  "; ".join(f"{e} ({s})" for e, s in sorted(c["entity_source"].items())),
                  "; ".join(f"{q['text']} -> {q['match']}" for q in c["qualifiers"]), c["text"]])

  L = ["# Entity types (vocabulary + drawing layers)", "", "General vocabulary prepared in advance; counts are this "
       "task's binding clauses and requirements linked to each type (any entity source). Rules on parent types are "
       "not counted here; `query` includes them.", "",
       "| id | entity type | parent | discipline | in scope | binding clauses | requirements | of which inherited | drawing layers | aliases |",
       "|---|---|---|---|---|---|---|---|---|---|"]
  scope = {p["value"] for p in by["profile"] if p["field"] == "in-scope entity"}
  for e in by["entity_type"]:
    par = [n[x[2]]["name"] for x in out_e[e["id"]] if x[1] == "is_a"]
    ce = [x for x in in_e[e["id"]] if x[1] == "constrains" and n[x[0]]["type"] == "clause" and n[x[0]]["kind"] == "binding"]
    re_ = [x for x in in_e[e["id"]] if x[1] == "constrains" and n[x[0]]["type"] == "requirement" and n[x[0]]["kind"] != "advisory"]
    inh = sum(1 for x in re_ if len(x) > 3 and x[3].get("source") != "sentence")
    lay = [n[x[0]]["layer"] for x in in_e[e["id"]] if x[1] == "depicts"]
    L.append(f"| {e['id']} | {e['name']} | {', '.join(par)} | {e['discipline']} | {'yes' if e['name'] in scope else ''} | "
             f"{len(ce)} | {len(re_)} | {inh} | {', '.join(lay)[:80]} | {', '.join(e['aliases'])[:120]} |")
  L += ["", "## Drawing layers", "", "| id | document | layer | maps to | drawn length |", "|---|---|---|---|---|"]
  for l in by["drawing_layer"]:
    L.append(f"| {l['id']} | {os.path.basename(n[l['doc']]['path'])} | {l['layer']} | {', '.join(l['maps_to'])} | {l['drawn_length']:.1f} |")
  L += ["", "## External references (cited, not in the corpus)", ""]
  for x in by["external_reference"]:
    L.append(f"- {x['id']} {x['name']}: cited by {sum(1 for e in in_e[x['id']] if e[1] == 'cites')} requirements")
  W("entities.md", L)

  L = ["# Activities", "", "| id | activity | requirements (binding) | acts on |", "|---|---|---|---|"]
  for a in by["activity"]:
    cnt = sum(1 for x in in_e[a["id"]] if x[1] == "governs" and n[x[0]]["kind"] != "advisory")
    on = [n[x[2]]["name"] for x in out_e[a["id"]] if x[1] == "acts_on"]
    L.append(f"| {a['id']} | {a['name']} | {cnt} | {', '.join(on)} |")
  W("activities.md", L)

  ec = Counter(e[1] for e in g["edges"])
  tc = Counter(x["type"] for x in n.values())
  L = ["# Knowledge graph (S5)", "", f"Built {g['built']} in {g['seconds']} s.", "", "## Nodes", ""]
  L += [f"- {t}: {c}" for t, c in sorted(tc.items())]
  L += ["", "## Edges", ""] + [f"- {r}: {c}" for r, c in sorted(ec.items())]
  L += ["", "## Adjacency by entity type (kept binding clauses, L1-L5, by id)", ""]
  for e in by["entity_type"]:
    cs = [x[0] for x in in_e[e["id"]] if x[1] == "constrains" and n[x[0]]["type"] == "clause"
          and n[x[0]]["kind"] == "binding" and n[x[0]].get("relevance", "X")[0] == "L"]
    if not cs:
      continue
    lv = Counter(n[c]["relevance"] for c in cs)
    docs = Counter(n[c]["doc"] for c in cs)
    acts = Counter(a for c in cs for r in n[c]["requirements"] for a in n[r]["activities"])
    L.append(f"### {e['id']} {e['name']}: {len(cs)} clauses {dict(sorted(lv.items()))}")
    L.append("- activities: " + ", ".join(f"{a} ({k})" for a, k in acts.most_common()))
    L.append("- documents: " + ", ".join(f"{d} {os.path.basename(n[d]['path'])} ({k})" for d, k in docs.most_common(8)))
    L.append(f"- clauses: {', '.join(cs[:150])}{' ...' if len(cs) > 150 else ''}")
    L.append("")
  L += ["## Adjacency by activity", ""]
  for a in by["activity"]:
    rs = [x[0] for x in in_e[a["id"]] if x[1] == "governs" and n[x[0]]["kind"] != "advisory"
          and n[x[0]].get("relevance", "X")[0] == "L"]
    L.append(f"- {a['id']} {a['name']}: {len(rs)} kept requirements")
  L += ["", "## All edges (source, relation, target), except requirement part_of and clause in_section (shown in "
        "ruleclauses.md)", ""]
  for e in g["edges"]:
    if e[1] in ("part_of", "in_section"):
      continue
    L.append(f"- {e[0]} {e[1]} {e[2]}" + (f" ({e[3]})" if len(e) > 3 else ""))
  W("graph.md", L)


# ---------------------------------------------------------------- T2, T3, T4: entities, knowledge-graph index, fetch
_ENT_RX = None


def find_entities(text):
  """T2: entity types (vocabulary names) named in a text, generic roots excluded. Deterministic."""
  global _ENT_RX
  if _ENT_RX is None:
    _ENT_RX = {k: [alias_regex(a) for a in [k] + v[2]] for k, v in ENTITIES.items()}
  return sorted(e for e, rxs in _ENT_RX.items() if e not in GENERIC_TYPES and text and any(r.search(text) for r in rxs))


def build_kg(g):
  """T3: the entity-centred index the fetch step reads: entity -> clauses (all kept levels and inactive ones),
  each clause with its requirements, level, source and size. Excluded (X1, X2, X5) and advisory clauses are left out."""
  n = g["nodes"]
  ents = {}
  for x in n.values():
    if x["type"] == "entity_type":
      ents[x["name"]] = {"aliases": x["aliases"], "parent": ENTITIES[x["name"]][0], "children": []}
  for name, e in ents.items():
    if e["parent"] in ents:
      ents[e["parent"]]["children"].append(name)
  clauses, by_entity, core = {}, defaultdict(list), []
  for c in n.values():
    if c["type"] != "clause" or c["kind"] != "binding" or c.get("relevance") not in ("L1", "L2", "L3", "L3b", "L4", "L5", "X4"):
      continue
    reqs = [n[r] for r in c["requirements"] if n[r]["kind"] != "advisory"]
    d = n[c["doc"]]
    clauses[c["id"]] = {
        "level": c["relevance"], "doc": os.path.basename(d["path"]), "clause": c["clause"], "page": c["page"],
        "tier": c["tier"], "adopted_as": c.get("adopted_as", ""), "text": c["text"],
        "qual": "; ".join(f"{q['text']} -> {q['match']}" for q in c["qualifiers"]),
        "entities": c["entity_source"], "tokens": len(c["text"]) // 4 + 20,
        "limit": any(r["kind"] in ("limit", "prohibition") for r in reqs),
        "reqs": [{"id": r["id"], "kind": r["kind"], "values": r["values"], "entities": r["entities"],
                  "source": r["entity_source"]} for r in reqs]}
    for e in c["entity_source"]:
      by_entity[e].append(c["id"])
    if c["relevance"] in ("L1", "L2"):
      core.append(c["id"])
  prof = [x for x in n.values() if x["type"] == "profile"]
  return {"entities": ents, "clauses": clauses, "by_entity": dict(by_entity), "core": core,
          "profile": "; ".join(f"{p['field']} = {p['value']}" for p in prof if p["field"] != "in-scope entity"),
          "scope": [p["value"] for p in prof if p["field"] == "in-scope entity"]}


LEVEL_RANK = {"L1": 0, "L2": 1, "L3": 2, "L3b": 3, "L4": 4, "L5": 5}


def _src_rank(src):
  return 0 if src == "clause" else 1 if src == "section" else 2


def _clause_text(cid, c, limit=1500):
  head = (f"- **{cid}** [{c['level']}] {c['doc']} §{c['clause'] or '-'} p.{c['page']}"
          + (f" (adopted as §{c['adopted_as']})" if c["adopted_as"] else "")
          + (f" | qualifier: {c['qual']}" if c["qual"] else ""))
  t = c["text"] if len(c["text"]) <= limit else c["text"][:limit] + " [...]"
  return head + "\n  " + t


def expand(kg, names):
  """Requested entity types plus their parents (rules on a parent apply) and children (rules on a part apply to it)."""
  out = set()
  for e in names:
    if e not in kg["entities"]:
      continue
    out.add(e)
    p = kg["entities"][e]["parent"]
    while p and p in kg["entities"] and p not in GENERIC_TYPES:
      out.add(p)
      p = kg["entities"][p]["parent"]
    stack = list(kg["entities"][e]["children"])
    while stack:
      ch = stack.pop()
      out.add(ch)
      stack += kg["entities"][ch]["children"]
  return out


def fetch_pack(kg, entities, core_budget=28000, entity_budget=30000, include_core=True, exclude=(), title=""):
  """T4: a budgeted rule pack for a prompt. Returns (markdown, ids included).

  Core: L1+L2 as they are when they fit core_budget; otherwise L1 first, then L2 ranked by overlap with
  the entities. Entity part: L3, L3b, L4 clauses on the (expanded) entities, ranked by level, entity source,
  entities covered, limits/prohibitions first, document and page; the rest are listed by count and id."""
  C = kg["clauses"]
  exclude = set(exclude)
  want = expand(kg, entities)
  ids, L = [], []
  if include_core:
    core = [c for c in kg["core"] if c not in exclude]
    total = sum(C[c]["tokens"] for c in core)
    if total > core_budget:
      core.sort(key=lambda c: (LEVEL_RANK[C[c]["level"]], -len(set(C[c]["entities"]) & want), C[c]["doc"], C[c]["page"]))
    used, keep, left = 0, [], []
    for c in core:
      if used + C[c]["tokens"] <= core_budget:
        keep.append(c); used += C[c]["tokens"]
      else:
        left.append(c)
    keep.sort(key=lambda c: (LEVEL_RANK[C[c]["level"]], C[c]["doc"], C[c]["page"], c))
    L.append(f"## Governing rules: the project's own documents (L1) and the code sections they adopt (L2) "
             f"[{len(keep)} clauses, ~{used:,} tokens]")
    L += [_clause_text(c, C[c], 3000) for c in keep]
    if left:
      L.append(f"- (+{len(left)} more L1/L2 clauses over the budget: {', '.join(left[:40])}; use rules_for)")
    ids += keep
  cand = []
  for e in sorted(want):
    for c in kg["by_entity"].get(e, []):
      x = C[c]
      if x["level"] in ("L3", "L3b", "L4") and c not in exclude and c not in ids:
        cand.append(c)
  cand = sorted(set(cand), key=lambda c: (LEVEL_RANK[C[c]["level"]],
                                          min(_src_rank(C[c]["entities"][e]) for e in set(C[c]["entities"]) & want),
                                          -len(set(C[c]["entities"]) & want), 0 if C[c]["limit"] else 1,
                                          C[c]["doc"], C[c]["page"], c))
  used, keep, left = 0, [], []
  for c in cand:
    if used + C[c]["tokens"] <= entity_budget:
      keep.append(c); used += C[c]["tokens"]
    else:
      left.append(c)
  if want:
    L.append(f"\n## Rules for {title or 'these entities'}: {', '.join(sorted(want))} "
             f"(L3 cited codes, L3b cited indirectly, L4 uncited codes) [{len(keep)} clauses, ~{used:,} tokens]")
    L += [_clause_text(c, C[c]) for c in keep]
    if left:
      per = Counter(e for c in left for e in set(C[c]["entities"]) & want)
      L.append("- (not included, over the budget: " + "; ".join(f"{e} +{k}" for e, k in per.most_common())
               + f". Ids: {', '.join(left[:60])}{' ...' if len(left) > 60 else ''}. Use rules_for <entity or id>.)")
    old = [c for e in sorted(want) for c in kg["by_entity"].get(e, []) if C[c]["level"] == "X4"]
    if old:
      L.append("- Set aside (in superseded / cancelled / not-basis-of-design documents; record, never apply): "
               + "; ".join(f"{c} {C[c]['doc']} §{C[c]['clause']}" for c in sorted(set(old))[:15]))
    ids += keep
  return "\n".join(L), ids


def rules_for(kg, query, budget=8000, exclude=()):
  """The model-callable lookup: a clause id, an entity / alias, or free text."""
  C = kg["clauses"]
  ids = re.findall(r"\bC\d{5}\b", query)
  if ids:
    return "\n".join(_clause_text(c, C[c], 4000) if c in C else f"- {c}: not a kept clause" for c in ids)
  ents = find_entities(query)
  if ents:
    return fetch_pack(kg, ents, include_core=False, entity_budget=budget, exclude=exclude, title=query)[0]
  q = query.lower()
  hits = sorted((c for c, x in C.items() if q in x["text"].lower() or q in x["doc"].lower()),
                key=lambda c: (LEVEL_RANK.get(C[c]["level"], 9), C[c]["doc"], C[c]["page"]))
  if not hits:
    return f"no kept clause mentions '{query}'"
  out, used = [], 0
  for c in hits:
    if used + C[c]["tokens"] > budget:
      out.append(f"- (+{len(hits) - len(out)} more)")
      break
    out.append(_clause_text(c, C[c])); used += C[c]["tokens"]
  return "\n".join(out)


def write_kg():
  import gzip
  with open(os.path.join(RULES, "graph.json")) as f:
    g = json.load(f)
  kg = build_kg(g)
  raw = json.dumps(kg).encode()
  with gzip.open(os.path.join(RULES, "kg.json.gz"), "wb") as f:
    f.write(raw)
  print(f"knowledge-graph index: {len(kg['clauses'])} clauses, {len(kg['by_entity'])} entities, core {len(kg['core'])} "
        f"clauses (~{sum(kg['clauses'][c]['tokens'] for c in kg['core']):,} tokens); {len(raw):,} bytes -> kg.json.gz")


def load_kg(path=None):
  import gzip
  with gzip.open(path or os.path.join(RULES, "kg.json.gz"), "rb") as f:
    return json.loads(f.read())


def main():
  global DIAG
  a = sys.argv[1:]
  if not a:
    print(__doc__)
    return
  if "--diag" in a:
    DIAG = True
    a.remove("--diag")
  def opt(name, default=None):
    if name in a:
      i = a.index(name); v = a[i + 1]; del a[i:i + 2]
      return v
    return default
  ins = opt("--instruction")
  cmd = a[0]
  if cmd in ("ruleset", "build"):            # T1 (build = T1 + T3)
    build(ins)
    if cmd == "build":
      write_kg()
  elif cmd == "graph":                       # T3
    write_kg()
  elif cmd == "entities":                    # T2
    f = opt("--file")
    text = open(f, encoding="utf8", errors="replace").read() if f else " ".join(a[1:])
    print(json.dumps(find_entities(text)))
  elif cmd == "fetch":                       # T4
    kg = load_kg()
    ents = [e for e in (opt("--entities", "") or "").split(",") if e]
    f = opt("--file")
    if f:
      ents += find_entities(open(f, encoding="utf8", errors="replace").read())
    pack, ids = fetch_pack(kg, sorted(set(ents)), int(opt("--core-budget", "28000")), int(opt("--entity-budget", "30000")),
                           include_core="--no-core" not in a)
    print(pack)
    print(f"\nIDS: {','.join(ids)}")
  elif cmd == "query" and len(a) > 1:
    depth = int(opt("--depth", "2"))
    query(" ".join(a[1:]), depth)
  else:
    print(__doc__)


if __name__ == "__main__":
  main()
