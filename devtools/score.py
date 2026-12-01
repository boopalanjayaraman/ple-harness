#!/usr/bin/env python3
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

"""Local scoring on dev tasks (PRD-3), for any harness version. Runs on this machine only; never part of the submission.

The shared copy of v5/devtools/score.py (the version copies stay in place): --harness names the version folder
(v5, v6, ...) whose settings are set, whose dev log is read, and under which the results are saved.

  python3 devtools/score.py --harness v5                      # 3 starting tasks, test model (no model cost)
  python3 devtools/score.py --harness v6 --model real --spend-limit 20 --prices input=1.25,cached=0.125,output=10
  python3 devtools/score.py --compare v5/runs/score/<A> v5/runs/score/<B>

Decisions:
  - Each task runs and is graded by the kit's own eval/run.py, one task at a time, so the scores mean what the
    competition's mean. The entry is copied the way the kit builds it, with only HARNESS=<version>, the dev log
    (<VERSION>_LOG_DIR), the dev-run call trace switch (<version>/dev_trace.json, for a version that has
    runlog/ or call_trace.py), and the test model or the dollar limit changed.
  - The spend limit is in dollars and is checked between tasks; each task also gets what is left of it as its own
    limit (<VERSION>_USD_LIMIT, with <VERSION>_PRICES), which the harness checks after every call.
  - A task whose folder differs from the dataset's release.json is refused: the harness would see other files
    (for example, something left in an output folder), and its score would mean nothing.
  - The entry copy is made in a temporary folder outside every git repository: the kit lists an entry's files with
    git, and inside this repository the copy would sit in a git-ignored folder and list as empty.
  - A summary is saved after every task (<version>/runs/score/<time>-<label>/), so a stopped run keeps what finished.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent   # the entry (what the kit builds): the repo's top folder
# The test model's prepared answers, per version (relative to the version's folder); --replay overrides.
REPLAY = {"v5": "tests/replay_minimal.json", "v6": "replay_loop.json"}
TASKS = ["mv-conveyance-study", "data-center-site-model", "landscape-sheet-revision"]   # one of each kind
PARTS = {"mean_p": "p", "hard_pass_rate": "h", "mean_objective": "O'", "register_recall_hard": "register"}


def make_entry(dst: pathlib.Path, env: dict[str, str]) -> None:
  """A copy of what the kit builds (tracked files and untracked ones git does not ignore), with `env` set."""
  listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=HERE, capture_output=True,
                          check=True).stdout.decode().split("\0")
  for name in filter(None, listed):
    if (HERE / name).is_file():
      (dst / name).parent.mkdir(parents=True, exist_ok=True)
      shutil.copy2(HERE / name, dst / name)
  # Set each setting in submission.yaml's env block: replace its line, or add one.
  yaml = (dst / "submission.yaml").read_text()
  for key, value in env.items():
    yaml, found = re.subn(rf"(?m)^  {key}:.*$", f'  {key}: "{value}"', yaml)
    if not found:
      yaml = yaml.rstrip("\n") + f'\n  {key}: "{value}"\n'
  (dst / "submission.yaml").write_text(yaml)


def task_changed(tasks_dir: pathlib.Path, task: str) -> str:
  """Why a task folder differs from the dataset's release ("" when it matches), by the release's own hash."""
  release = json.loads((tasks_dir.parent / "release.json").read_text())["tasks"]
  want = next(t for t in release if t["task_id"] == task)
  root = tasks_dir / task
  files = sorted((str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != ".DS_Store"),
                 key=str.encode)
  lines = "".join(f"{hashlib.sha256((root / f).read_bytes()).hexdigest()}  {f}\n" for f in files)
  if hashlib.sha256(lines.encode()).hexdigest() == want["sha256"]:
    return ""
  recent = sorted(files, key=lambda f: (root / f).stat().st_mtime)[-6:]
  return f"{len(files)} files, the release has {want['files']}; most recently changed: {', '.join(recent)}"


def dollars(input_tokens: float, cached: float, output: float, prices: dict[str, float]) -> float | None:
  if not prices:
    return None
  return ((input_tokens - cached) * prices.get("input", 0) + cached * prices.get("cached", 0)
          + output * prices.get("output", 0)) / 1e6


def read_task(out: pathlib.Path, task: str, prices: dict[str, float], version: str = "v5") -> dict:
  """The task's score and its parts, tokens, cost and time, and cost per phase, from the kit's run folder."""
  try:
    result = next(t for t in json.loads((out / "results.json").read_text())["tasks"] if t["id"] == task)
  except (OSError, StopIteration, ValueError):
    return {"task": task, "score": None}
  tokens, trial = result.get("tokens") or {}, out / (result.get("trial") or "-")
  row = {"task": task, "score": result.get("score"), "minutes": round((result.get("seconds") or 0) / 60),
         "tokens": tokens, "parts": {}, "phases": {},
         "usd": dollars(tokens.get("input", 0), tokens.get("cache", 0), tokens.get("output", 0), prices)}

  # The score's parts, from the grader's files (checks tasks: p, h, O', register).
  for f in (trial / "verifier").glob("*.json"):
    for key, value in re.findall(r'"(' + "|".join(PARTS) + r')":\s*([0-9.]+)', f.read_text(errors="replace")):
      row["parts"].setdefault(PARTS[key], float(value))

  # Cost per phase, from the harness's own log of counts.
  log = trial / "agent" / version / "models.jsonl"
  for line in log.read_text().splitlines() if log.exists() else []:
    call = json.loads(line)
    phase = row["phases"].setdefault(call["phase"], {"calls": 0, "input": 0, "cached": 0, "output": 0, "minutes": 0})
    phase["calls"] += 1
    phase["input"] += call["input_tokens"]
    phase["cached"] += call["cached_tokens"]
    phase["output"] += call["output_tokens"]
    phase["minutes"] += call["seconds"] / 60
  for phase in row["phases"].values():
    phase["usd"] = dollars(phase["input"], phase["cached"], phase["output"], prices)
  return row


def money(value: float | None) -> str:
  return "-" if value is None else f"${value:.2f}"


def table(summary: dict, before: dict | None) -> str:
  """The run's results table, beside the previous run's scores."""
  previous = {r["task"]: r.get("score") for r in (before or {}).get("tasks", [])}
  lines = [f"# {summary['label']}: harness {summary['commit']}, model {summary['model']}", "",
           "| task | score | before | change | parts | tokens in / out | cost | time |", "|---|---|---|---|---|---|---|---|"]
  for r in summary["tasks"]:
    score, was = r.get("score"), previous.get(r["task"])
    change = "" if score is None or was is None else f"{score - was:+.3f}" + (" **WORSE**" if score < was - 0.01 else "")
    parts = ", ".join(f"{k} {v:.2f}" for k, v in r.get("parts", {}).items()) or "-"
    tokens = r.get("tokens") or {}
    lines.append(f"| {r['task']} | {score if score is not None else '-'} | {was if was is not None else '-'} | {change} "
                 f"| {parts} | {tokens.get('input', 0):,} / {tokens.get('output', 0):,} | {money(r.get('usd'))} "
                 f"| {r.get('minutes', '-')} min |")
  for r in summary["tasks"]:
    if r.get("phases"):
      lines += ["", f"{r['task']}, per phase: " + "; ".join(
          f"{name} {p['calls']} calls, {p['input']:,} in, {p['output']:,} out, {p['minutes']:.0f} min, "
          f"{money(p['usd'])}" for name, p in r["phases"].items())]
  if summary.get("stopped"):
    lines += ["", f"Stopped: {summary['stopped']}"]
  return "\n".join(lines) + "\n"


def main() -> int:
  ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                               formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("--harness", default="v5", help="the harness version folder to run: v5, v6, ...")
  ap.add_argument("--replay", default="", help="the test model's script, relative to the version folder")
  ap.add_argument("--tasks", default=",".join(TASKS), help="comma-separated dev task ids")
  ap.add_argument("--model", choices=["test", "real"], default="test")
  ap.add_argument("--spend-limit", type=float, help="US dollars for the whole run (needs --prices)")
  ap.add_argument("--prices", default="", help="US dollars per million tokens: input=..,cached=..,output=..")
  ap.add_argument("--label", default="")
  ap.add_argument("--compare", nargs=2, type=pathlib.Path, metavar=("RUN_A", "RUN_B"))
  ap.add_argument("--kit", type=pathlib.Path, default=HERE.parent / "ple")
  ap.add_argument("--tasks-dir", type=pathlib.Path, default=HERE.parent / "dataset" / "tasks")
  args = ap.parse_args()

  # Comparing two saved runs needs no run.
  if args.compare:
    run_a, run_b = (json.loads((p / "summary.json").read_text()) for p in args.compare)
    print(table(run_b, run_a), end="")
    return 0

  # Check the settings and the task folders before anything runs.
  prices = {k: float(v) for k, _, v in (p.partition("=") for p in args.prices.split(",") if "=" in p)}
  if args.spend_limit and not prices:
    ap.error("--spend-limit needs --prices")
  tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
  changed = {t: why for t in tasks if (why := task_changed(args.tasks_dir, t))}
  if changed:
    print("\n".join(f"refused {t}: {why}" for t, why in changed.items()), file=sys.stderr)
    return 2

  version, prefix = args.harness, args.harness.upper() + "_"
  if not (HERE / version).is_dir():
    ap.error(f"no harness folder {version}")
  replay = args.replay or REPLAY.get(version, "")
  if args.model == "test" and not replay:
    ap.error(f"--replay: no test model script is known for {version}")
  RUNS = HERE / version / "runs" / "score"   # git-ignored
  previous = sorted(RUNS.glob("*/summary.json"))
  before = json.loads(previous[-1].read_text()) if previous else None
  label = args.label or args.model
  run_dir = RUNS / f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{label}"
  run_dir.mkdir(parents=True)
  commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=HERE, capture_output=True, text=True)
  summary = {"label": label, "model": args.model, "commit": commit.stdout.strip(), "tasks": [], "spent_usd": 0.0}
  env_file = args.kit / "local.env"

  for task in tasks:
    # Stop at the spend limit.
    left = (args.spend_limit or 0) - summary["spent_usd"]
    if args.spend_limit and left <= 0:
      summary["stopped"] = f"the spend limit was reached before {task}"
      break

    # The entry for this task: the version, its dev log, and the test model or the dollar limit.
    env = {"HARNESS": version, prefix + "LOG_DIR": f"/logs/agent/{version}"}
    if args.model == "test":
      env.update({prefix + "MODEL": "replay", prefix + "REPLAY_FILE": replay})
    if args.spend_limit:   # the harness stops this task once it has spent what is left
      env[prefix + "USD_LIMIT"] = f"{left:.4f}"
      env[prefix + "PRICES"] = args.prices
    entry = pathlib.Path(tempfile.mkdtemp(prefix=f"{version}-entry-"))
    make_entry(entry, env)
    # Dev-run content in the run log, for a version that has one: on only with this file, which git ignores.
    if (entry / version / "runlog" / "writer.py").exists() or (entry / version / "call_trace.py").exists():
      (entry / version / "dev_trace.json").write_text(json.dumps({"dir": f"/logs/agent/{version}"}))

    # Run and grade it with the kit.
    command = ["uv", "run", "python", "eval/run.py", str(entry), "--tasks", task,
               "--out", str(run_dir / task), "--no-export", "--trials", "1", "--tasks-dir", str(args.tasks_dir)]
    if env_file.exists():
      command += ["--env-file", str(env_file)]
    print(f"== {task}", flush=True)
    with open(run_dir / f"{task}.log", "w") as log:
      subprocess.run(command, cwd=args.kit, stdout=log, stderr=subprocess.STDOUT, check=False)
    shutil.rmtree(entry, ignore_errors=True)

    # Keep its results.
    row = read_task(run_dir / task, task, prices, version)
    summary["tasks"].append(row)
    summary["spent_usd"] += row.get("usd") or 0
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1))

  (run_dir / "summary.json").write_text(json.dumps(summary, indent=1))
  (run_dir / "table.md").write_text(table(summary, before))
  print(table(summary, before), end="")
  return 0


if __name__ == "__main__":
  sys.exit(main())
