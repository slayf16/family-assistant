"""Record one pipeline run per JSON file and regenerate the local dashboard."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stats import summarize
from storage import MetricsError, checkout_root, opened_store, read_run, staged_write
from versions import snapshot

PROJECT = Path(__file__).resolve().parents[1]
MODES = ("light", "standard", "full")
ROLES = ("analyst", "unit_test_writer", "manual_case_writer", "test_reviewer", "coder",
         "coder_astra", "code_reviewer", "manual_tester", "orchestrator", "checks", "wait")
OUTCOMES = ("completed", "failed", "cancelled", "blocked")
STEP_OUTCOMES = ("ok", "failed", "blocked")
MODE_EVENTS = {f"to_{mode}": mode for mode in MODES}
EVENTS = ("intervention", "defect", "review_finding", "review_confirmed", "accept_fail",
          "accept_pass", "mr", "loop", "misroute", "context_loss", "regression",
          "review_defect", *MODE_EVENTS)
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
REQUIRED_FILES = {"AGENTS.md", "pipeline/AGENTS.md", "pipeline/VERSION", "pipeline/stats.py",
                  "pipeline/metrics.py", "pipeline/versions.py", "pipeline/storage.py",
                  "pipeline/report.template.html", ".codex/config.toml"}
OPTIONAL_FILES = {"backend/AGENTS.md", "frontend/AGENTS.md"}
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}")
MODEL = re.compile(r"[A-Za-z0-9._-]{1,80}")
ROLE_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")
SHA256 = re.compile(r"[a-fA-F0-9]{64}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
MAX_COUNT = 2**53 - 1  # Integers up to this limit are exact in the dashboard's JavaScript.
RUN_FIELDS = set("schema run_id task_id initial_mode mode status partial experiment pair variant "
                 "started_at finished_at pipeline steps events orchestrator_tokens ac_total ac_passed "
                 "human_seconds summary".split())
STEP_FIELDS = set("id role started_at ended_at status attempt rework model effort tokens".split())
FINISH_FIELDS = ("orchestrator_tokens", "ac_total", "ac_passed", "human_seconds")
DURATIONS = {"elapsed_s", "wait_s", "active_s", "stage_s", "rework_s", "acceptance_s", "mr_s"}
COUNTS = {"tokens", "tokens_known", "tokens_expected", "interventions", "defects", "review_findings",
          "review_confirmed", "review_defects", "regressions", "retry_steps", "loops", "misroutes",
          "context_losses", "review_rounds"}
FLAGS = {"first_pass", "clean", "escalated"}
UNKNOWN = {"acceptance_s", "mr_s", "tokens", "defects", "first_pass", "clean"}
MARKER = "__REPORT_DATA__"


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def identifier(value):
    if not matches(IDENTIFIER, value):
        raise argparse.ArgumentTypeError("expected 1–128 ASCII letters, digits, underscores or hyphens")
    return value


def model_id(value):
    if not matches(MODEL, value):
        raise argparse.ArgumentTypeError("expected a model identifier")
    return value


def nonnegative(value):
    return type(value) is int and 0 <= value <= MAX_COUNT


def count(value):
    if not re.fullmatch(r"[0-9]{1,16}", value) or not nonnegative(int(value)):
        raise argparse.ArgumentTypeError(f"expected an integer between 0 and {MAX_COUNT}")
    return int(value)


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest="command", required=True)

    def command(name, *, run=True):
        action = commands.add_parser(name, allow_abbrev=False)
        if run:
            action.add_argument("run", type=identifier)
        return action

    start = command("start")
    start.add_argument("mode", choices=MODES)
    start.add_argument("--task", type=identifier)
    start.add_argument("--experiment", type=identifier)
    start.add_argument("--pair", type=identifier)
    start.add_argument("--variant", choices=("A", "B"))
    start.add_argument("--partial", action="store_true")

    begin = command("begin")
    begin.add_argument("step", type=identifier)
    begin.add_argument("role", choices=ROLES)
    begin.add_argument("--model", type=model_id)
    begin.add_argument("--effort", choices=EFFORTS)
    begin.add_argument("--rework", action="store_true")

    end = command("end")
    end.add_argument("step", type=identifier)
    end.add_argument("status", choices=STEP_OUTCOMES)
    end.add_argument("--tokens", type=count)

    event = command("event")
    event.add_argument("id", type=identifier)
    event.add_argument("kind", choices=EVENTS)

    finish = command("finish")
    finish.add_argument("status", choices=OUTCOMES)
    finish.add_argument("--tokens", type=count, dest="orchestrator_tokens")
    finish.add_argument("--ac-total", type=count)
    finish.add_argument("--ac-passed", type=count)
    finish.add_argument("--human-seconds", type=count)

    command("show")
    command("report", run=False)
    command("version", run=False)
    return root


def require(condition, message="Invalid run data"):
    if not condition:
        raise MetricsError(message)


def fields(data, keys):
    return isinstance(data, dict) and data.keys() == set(keys)


def timestamp(value):
    require(matches(STAMP, value), "Invalid UTC timestamp")
    return datetime.fromisoformat(value)


def experiment_triplet(experiment, pair, variant):
    return (experiment is None and pair is None and variant is None
            or matches(IDENTIFIER, experiment) and matches(IDENTIFIER, pair) and variant in ("A", "B"))


def criteria_counts(total, passed):
    return (total is None or nonnegative(total)) and (passed is None or (
        nonnegative(passed) and total is not None and passed <= total))


def validate_snapshot(data):
    require(fields(data, ("version", "sha256", "git_sha", "files", "profiles", "dirty")),
            "Invalid pipeline snapshot")
    require(matches(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", data["version"]))
    require(matches(SHA256, data["sha256"]))
    require(data["git_sha"] is None or matches(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", data["git_sha"]))
    require(data["dirty"] is None or type(data["dirty"]) is bool)
    profiles, files = data["profiles"], data["files"]
    require(isinstance(profiles, dict) and set(ROLES) - {"checks", "wait"} <= profiles.keys()
            and isinstance(files, dict))
    for role, configured in profiles.items():
        require(matches(ROLE_NAME, role) and fields(configured, ("model", "effort")))
        require(matches(MODEL, configured["model"]) and configured["effort"] in EFFORTS)
    required = REQUIRED_FILES | {f".codex/agents/{role}.toml" for role in profiles if role != "orchestrator"}
    require(required <= files.keys() <= required | OPTIONAL_FILES and all(matches(SHA256, digest) for digest in files.values()))
    manifest = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    require(data["sha256"] == hashlib.sha256(manifest).hexdigest(), "Invalid pipeline manifest checksum")
    return data


def validate_summary(data):
    require(fields(data, DURATIONS | COUNTS | FLAGS), "Invalid summary fields")
    for key, value in data.items():
        if value is None and key in UNKNOWN:
            continue
        if key in DURATIONS:
            valid = type(value) in (int, float) and 0 <= value <= MAX_COUNT
        elif key in COUNTS:
            valid = nonnegative(value)
        else:
            valid = type(value) is bool
        require(valid, "Invalid summary value")


def validate_run(data, run_id, *, pending=False):
    require(fields(data, RUN_FIELDS) and type(data["schema"]) is int and data["schema"] == 1)
    require(matches(IDENTIFIER, run_id) and data["run_id"] == run_id and matches(IDENTIFIER, data["task_id"]))
    require(data["initial_mode"] in MODES and data["mode"] in MODES and type(data["partial"]) is bool)
    require(experiment_triplet(data["experiment"], data["pair"], data["variant"]))
    start = timestamp(data["started_at"])
    finished = data["status"] in OUTCOMES
    if finished:
        finish = timestamp(data["finished_at"])
        require(start <= finish)
    else:
        require(data["status"] == "running" and data["finished_at"] is None)
        require(all(data[key] is None for key in FINISH_FIELDS))
        finish = None
    require(criteria_counts(data["ac_total"], data["ac_passed"]))
    for key in ("orchestrator_tokens", "human_seconds"):
        require(data[key] is None or nonnegative(data[key]))
    validate_snapshot(data["pipeline"])

    steps, events = data["steps"], data["events"]
    require(isinstance(steps, list) and isinstance(events, list) and isinstance(data["summary"], dict))
    step_ids = set()
    attempts = Counter()
    for step in steps:
        require(fields(step, STEP_FIELDS) and matches(IDENTIFIER, step["id"]) and step["id"] not in step_ids)
        require(step["role"] in ROLES and type(step["rework"]) is bool)
        require(step["model"] is None or matches(MODEL, step["model"]))
        require(step["effort"] is None or step["effort"] in EFFORTS)
        step_ids.add(step["id"])
        attempts[step["role"]] += 1
        require(type(step["attempt"]) is int and step["attempt"] == attempts[step["role"]])
        begin = timestamp(step["started_at"])
        require(start <= begin and (finish is None or begin <= finish))
        if step["status"] == "running":
            require(not finished and step["ended_at"] is None and step["tokens"] is None)
        else:
            require(step["status"] in STEP_OUTCOMES and (step["tokens"] is None or nonnegative(step["tokens"])))
            end = timestamp(step["ended_at"])
            require(begin <= end and (finish is None or end <= finish))

    event_ids = set()
    mode, previous = data["initial_mode"], start
    for event in events:
        require(fields(event, ("id", "kind", "at")) and matches(IDENTIFIER, event["id"]) and event["id"] not in event_ids)
        require(event["kind"] in EVENTS)
        event_ids.add(event["id"])
        at = timestamp(event["at"])
        require(previous <= at and (finish is None or at <= finish))
        previous = at
        mode = MODE_EVENTS.get(event["kind"], mode)
    require(mode == data["mode"])
    if not pending:
        validate_summary(data["summary"])
        if finished:
            require(data["summary"] == summarize(data, data["finished_at"]), "Invalid final summary")
    return data


def replay(existing, expected):
    require(all(existing[key] == value for key, value in expected.items()), "Conflicting replay")
    return False


def new_run(args, now, pipeline):
    return dict(schema=1, run_id=args.run, task_id=args.task or args.run, initial_mode=args.mode,
                mode=args.mode, status="running", partial=args.partial, experiment=args.experiment,
                pair=args.pair, variant=args.variant, started_at=now, finished_at=None, pipeline=pipeline,
                steps=[], events=[], orchestrator_tokens=None, ac_total=None, ac_passed=None,
                human_seconds=None, summary={})


def apply_change(run, args, now):
    running = run["status"] == "running"
    if args.command == "start":
        return replay(run, dict(task_id=args.task or args.run, initial_mode=args.mode, partial=args.partial,
                                experiment=args.experiment, pair=args.pair, variant=args.variant))
    if args.command in ("begin", "end"):
        step = next((step for step in run["steps"] if step["id"] == args.step), None)
        if args.command == "begin":
            params = dict(role=args.role, model=args.model, effort=args.effort, rework=args.rework)
            if step is not None:
                return replay(step, params)
            require(running, "Run already finished")
            attempt = 1 + sum(step["role"] == args.role for step in run["steps"])
            run["steps"].append(dict(params, id=args.step, started_at=now, ended_at=None,
                                     status="running", attempt=attempt, tokens=None))
        else:
            require(step is not None, "Unknown step")
            params = dict(status=args.status, tokens=args.tokens)
            if step["status"] != "running":
                return replay(step, params)
            require(running, "Run already finished")
            step.update(params, ended_at=now)
    elif args.command == "event":
        event = next((event for event in run["events"] if event["id"] == args.id), None)
        if event is not None:
            return replay(event, dict(kind=args.kind))
        require(running, "Run already finished")
        run["events"].append(dict(id=args.id, kind=args.kind, at=now))
        run["mode"] = MODE_EVENTS.get(args.kind, run["mode"])
    else:
        params = dict(status=args.status, **{key: getattr(args, key) for key in FINISH_FIELDS})
        if not running:
            return replay(run, params)
        require(all(step["status"] != "running" for step in run["steps"]), "Close open steps before finishing")
        run.update(params, finished_at=now)
    return True


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def dashboard(runs, pipeline, now, changed=None):
    all_runs = []
    skipped = 0
    for name in sorted(name for name in os.listdir(runs) if name.endswith(".json")):
        if changed is not None and name == f"{changed['run_id']}.json":
            continue
        try:
            _, data = read_run(runs, name)
            validate_run(data, name.removesuffix(".json"))
            if data["status"] == "running":
                data["summary"] = summarize(data, now)
        except (OSError, ValueError, OverflowError, RecursionError):
            skipped += 1
        else:
            all_runs.append(data)
    if changed is not None:
        all_runs.append(changed)
    all_runs.sort(key=lambda run: (timestamp(run["started_at"]), run["run_id"]), reverse=True)
    template = (PROJECT / "pipeline/report.template.html").read_bytes()
    marker = MARKER.encode("ascii")
    require(template.count(marker) == 1, "Expected one report data placeholder")
    payload = json_bytes(dict(runs=all_runs, skipped=skipped, generated_at=now, pipeline=pipeline))
    return template.replace(marker, payload.replace(b"<", b"\\u003c"))


def updated_run(runs, args, now, pipeline):
    try:
        _, run = read_run(runs, f"{args.run}.json")
    except FileNotFoundError:
        require(args.command == "start", "Unknown run")
        run = new_run(args, now, pipeline)
    else:
        validate_run(run, args.run)
        if not apply_change(run, args, now):
            return None
    validate_run(run, args.run, pending=True)
    run["summary"] = summarize(run, now)
    validate_summary(run["summary"])
    return run


def main(args):
    if args.command == "version":
        sys.stdout.buffer.write(json_bytes(validate_snapshot(snapshot(PROJECT))))
        return
    root = checkout_root(PROJECT)
    if args.command == "show":
        with opened_store(root) as (_, runs):
            raw, data = read_run(runs, f"{args.run}.json")
            validate_run(data, args.run)
            sys.stdout.buffer.write(raw)
        return
    if args.command == "start":
        require(experiment_triplet(args.experiment, args.pair, args.variant),
                "Experiment, pair, and variant must be specified together")
    if args.command == "finish":
        require(criteria_counts(args.ac_total, args.ac_passed), "Invalid acceptance criteria counts")

    with opened_store(root, write=True) as (base, runs):
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        pipeline = validate_snapshot(snapshot(PROJECT))
        run = updated_run(runs, args, now, pipeline) if args.command != "report" else None
        html = dashboard(runs, pipeline, now, changed=run)
        with staged_write(base, "dashboard.html", html) as commit_dashboard:
            if run is not None:
                with staged_write(runs, f"{args.run}.json", json_bytes(run)) as commit_run:
                    commit_run()
            commit_dashboard()


if __name__ == "__main__":
    try:
        main(parser().parse_args())
    except (OSError, ValueError, subprocess.SubprocessError, OverflowError, RecursionError) as error:
        sys.exit(f"metrics: {error}")
