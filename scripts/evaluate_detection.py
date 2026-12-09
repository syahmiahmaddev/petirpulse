"""Score detection against the scenario files' ground truth, by offline replay.

Complements ``evaluate_verdicts.py`` (which scores the trials already stored
by a live run): this one replays each scenario from scratch, so it
needs no running services and measures the edge's detection too.

Replays each scenario offline (see ``_replay.py``) and reports, per scenario and
in total:

- detection: did the edge raise an issue on each asset that really had a fault,
  and how many days after the fault began (sim time);
- false alarms: issues raised on assets the scenario left healthy;
- with ``--trial``: whether SIDANG MESIN's verdict names the true cause, and the
  disposition it led to. The trial uses the configured provider; with
  ``LLM_PROVIDER=mock`` the accuracy is the mock's and the report says so.

Ground truth is read from the scenario files for scoring only, never by the
core (TR-ARC-05).

    python scripts/evaluate_detection.py                       # detection only
    python scripts/evaluate_detection.py --trial               # plus SIDANG MESIN
    python scripts/evaluate_detection.py --scenarios drift_after_storm wide_time_left
    python scripts/evaluate_detection.py --out docs/EVALUATION.md
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _replay import REPO_ROOT, replay, scenario_names

CLOSED = {"RESOLVED", "REJECTED"}


def _parse(ts: Any) -> datetime | None:
    if not isinstance(ts, str):
        return None
    try:
        value = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _time_left(issue: dict[str, Any] | None) -> str | None:
    span = (issue or {}).get("time_left_days") or {}
    low, high = span.get("low"), span.get("high")
    if low is None or high is None:
        return None
    return f"{low:.0f}-{high:.0f}"


def evaluate(
    scenario: str, run_trial: bool, wear_days: float | None = None
) -> dict[str, Any]:
    with replay(scenario, wear_days=wear_days) as state:
        client = state.client
        issues = [
            row
            for row in client.get("/api/issues").json()["issues"]
            if row["status"] not in CLOSED
        ]
        rows: list[dict[str, Any]] = []
        for asset_id, true_cause in state.ground_truth.items():
            mine = [issue for issue in issues if issue["asset_id"] == asset_id]
            issue = max(mine, key=lambda row: row["score"]) if mine else None
            delay = None
            if issue is not None:
                detail = client.get(f"/api/issues/{issue['id']}").json()
                end = _parse((detail.get("evidence") or {}).get("window_end"))
                start = state.fault_start.get(asset_id)
                if end is not None and start is not None:
                    start = start if start.tzinfo else start.replace(tzinfo=UTC)
                    delay = round((end - start).total_seconds() / 86400.0, 1)
            # A sensor fault is caught by SensorDoctor (the sensor goes untrusted
            # and a ticket opens), not by an anomaly issue on the machine.
            sensor_caught = (
                true_cause == "SENSOR_FAULT" and asset_id in state.untrusted_assets
            )
            row: dict[str, Any] = {
                "asset": asset_id,
                "true_cause": true_cause,
                "detected": issue is not None or sensor_caught,
                "kind": issue["kind"]
                if issue
                else ("SENSOR" if sensor_caught else None),
                "delay_days": delay,
                "time_left": _time_left(issue),
                "verdict": None,
                "correct": None,
                "disposition": None,
                "mock": None,
            }
            if run_trial and issue is not None:
                response = client.post(f"/api/issues/{issue['id']}/trial")
                if response.status_code == 200:
                    body = response.json()
                    verdict = body.get("verdict") or {}
                    row["verdict"] = verdict.get("cause")
                    row["correct"] = (
                        verdict.get("cause") == true_cause if verdict else False
                    )
                    row["disposition"] = body.get("disposition")
                    row["mock"] = body.get("mock")
                else:
                    row["verdict"] = f"error {response.status_code}"
                    row["correct"] = False
            rows.append(row)
        false_alarms = sorted(
            {
                issue["asset_id"]
                for issue in issues
                if issue["asset_id"] not in state.ground_truth
            }
        )
        return {"scenario": scenario, "rows": rows, "false_alarms": false_alarms}


def report(results: list[dict[str, Any]], run_trial: bool) -> str:
    lines = [
        "# PetirPulse evaluation against simulator ground truth",
        "",
        f"Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} by `scripts/evaluate_detection.py`"
        + (" with SIDANG MESIN" if run_trial else " (detection only)")
        + ". Every number is from simulated data.",
        "",
        "| Scenario | Asset | True cause | Detected | Days after fault | Time left | Verdict | Correct | Disposition |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    detected = total = correct = judged = 0
    delays: list[float] = []
    false_alarm_count = 0
    mock = False
    for result in results:
        false_alarm_count += len(result["false_alarms"])
        for row in result["rows"]:
            total += 1
            detected += int(row["detected"])
            if row["delay_days"] is not None:
                delays.append(row["delay_days"])
            if row["correct"] is not None:
                judged += 1
                correct += int(row["correct"])
            mock = mock or bool(row["mock"])
            lines.append(
                "| {s} | {a} | {c} | {d} | {dl} | {tl} | {v} | {ok} | {dp} |".format(
                    s=result["scenario"],
                    a=row["asset"],
                    c=row["true_cause"],
                    d="yes" if row["detected"] else "no",
                    dl=row["delay_days"] if row["delay_days"] is not None else "—",
                    tl=row["time_left"] or "—",
                    v=row["verdict"] or "—",
                    ok="—"
                    if row["correct"] is None
                    else ("yes" if row["correct"] else "no"),
                    dp=row["disposition"] or "—",
                )
            )
        if result["false_alarms"]:
            lines.append(
                f"| {result['scenario']} | {', '.join(result['false_alarms'])} | healthy | false alarm | — | — | — | — | — |"
            )
    lines += [
        "",
        "## Summary",
        "",
        f"- Faults detected: {detected} of {total}"
        + (f" ({detected / total:.0%})" if total else ""),
        f"- Mean days from fault start to detection: {sum(delays) / len(delays):.1f}"
        if delays
        else "- Mean days to detection: —",
        f"- False alarms (issues on healthy assets): {false_alarm_count}",
    ]
    if run_trial:
        lines.append(
            f"- Verdict names the true cause: {correct} of {judged}"
            + (f" ({correct / judged:.0%})" if judged else "")
            + (" — MOCK provider, not a real model" if mock else "")
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--scenarios", nargs="*", default=None, help="default: every scenario"
    )
    parser.add_argument(
        "--trial", action="store_true", help="also run SIDANG MESIN on each issue"
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="write the Markdown report here"
    )
    parser.add_argument(
        "--wear-days",
        type=float,
        default=None,
        help="days to run after the fault starts (default: the scenario's own length)",
    )
    args = parser.parse_args()

    names = args.scenarios or scenario_names()
    if args.trial:
        os.environ.setdefault("TRIAL_ENABLED", "true")
    results = []
    for name in names:
        print(f"replaying {name} …", file=sys.stderr)
        results.append(evaluate(name, args.trial, args.wear_days))
    text = report(results, args.trial)
    if args.out:
        path = args.out if args.out.is_absolute() else REPO_ROOT / args.out
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}", file=sys.stderr)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
