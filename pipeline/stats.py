"""Durations are wall-clock intervals, never sums of agent times."""
from collections import Counter
from datetime import datetime


def _time(stamp):
    result = datetime.fromisoformat(stamp)
    if result.tzinfo is None:
        raise ValueError("Не задан часовой пояс")
    return result.timestamp()


def _union(intervals):
    merged = []
    for a, b in sorted(intervals):
        if b <= a:
            continue
        if not merged or a > merged[-1][1]:
            merged.append((a, b))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
    return merged


def _duration(periods, exclude=()):
    # Both lists are sorted and merged before subtraction.
    duration = 0.0
    j = 0
    for a, b in _union(periods):
        duration += b - a
        while j < len(exclude) and exclude[j][1] <= a:
            j += 1
        for k in range(j, len(exclude)):
            x, y = exclude[k]
            if x >= b:
                break
            duration -= max(0, min(b, y) - max(a, x))
    return round(max(0, duration), 6)


def summarize(run, now):
    start = _time(run["started_at"])
    last = _time(run["finished_at"] or now)
    if last < start:
        raise ValueError("Конец раньше начала прогона")
    steps, events = run["steps"], run["events"]
    work, waits, rework = [], [], []
    usage = [run["orchestrator_tokens"]]
    for step in steps:
        a, b = _time(step["started_at"]), _time(step["ended_at"]) if step["ended_at"] else last
        if not start <= a <= b <= last:
            raise ValueError("Некорректный интервал этапа")
        if step["role"] == "wait":
            waits.append((a, b))
        else:
            usage.append(step["tokens"])
            work.append((a, b))
            if step["rework"]:
                rework.append((a, b))
    waits = _union(waits)
    if any(not start <= _time(e["at"]) <= last for e in events):
        raise ValueError("Событие за границами прогона")
    counts = Counter(e["kind"] for e in events)
    checks = [e for e in events if e["kind"] in ("accept_pass", "accept_fail")]
    partial = run["partial"]
    first = clean = None
    if checks and not partial:
        first = checks[0]["kind"] == "accept_pass" and not counts["defect"]
        if run["status"] == "completed":
            clean = bool(first and not counts["intervention"] and checks[-1]["kind"] == "accept_pass"
                         and run["ac_total"] == run["ac_passed"])

    def until(kind, exclude):
        match = next((e for e in events if e["kind"] == kind), None)
        if not match or partial:
            return None
        return _duration([(start, _time(match["at"]))], exclude)

    total = None if partial or None in usage else sum(usage)
    return {
        "elapsed_s": round(last - start, 6), "wait_s": _duration(waits),
        "active_s": _duration([(start, last)], waits),
        "stage_s": _duration(work, waits), "rework_s": _duration(rework, waits),
        "acceptance_s": until("accept_pass", waits), "mr_s": until("mr", []),
        "tokens": total, "tokens_known": sum(v is not None for v in usage),
        "tokens_expected": len(usage), "first_pass": first, "clean": clean,
        "interventions": counts["intervention"], "defects": counts["defect"] if counts["defect"] or checks else None,
        "review_findings": counts["review_finding"], "review_confirmed": counts["review_confirmed"],
        "review_defects": counts["review_defect"], "regressions": counts["regression"],
        "escalated": any(s["role"] == "coder_astra" for s in steps),
        "retry_steps": sum(s["attempt"] > 1 and s["role"] not in ("wait", "checks") for s in steps),
        "loops": counts["loop"], "misroutes": counts["misroute"], "context_losses": counts["context_loss"],
        "review_rounds": sum(s["role"] in ("test_reviewer", "code_reviewer") for s in steps)
    }
