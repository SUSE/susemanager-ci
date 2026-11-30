#!/usr/bin/env python3
"""bv-prepare: Jira release ticket(s) -> merged Repository set per version + gate.json.

Wraps hub_release_repositories.py (Jira read, generator runs, sles+micro merge) and adds the package gate.
Output in --outdir: hub-<release>-custom_repositories.json (the Repository set) and gate.json.

Exit status (the Jenkins job maps it to the build result):
  0  green    SUCCESS
  10 blocked  UNSTABLE: an MI has no repository (missing) or a shared key differs between sles and micro
  1  broken   FAILURE: Jira or IBS unreachable, bad ticket

Same environment as hub_release_repositories.py: JIRA_API_TOKEN, JIRA_URL (and IBS_URL_PREFIX for a fake IBS).
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import hub_release_repositories as hub
from merge_hub_repositories import merge_with_conflicts

EXIT_GREEN, EXIT_BLOCKED, EXIT_BROKEN = 0, 10, 1
DIGITS = {"5.1": "51", "5.2": "52"}


def build_repository_set(release: str, mi_ids: list[str], slfo_prs: list[str]) -> tuple[dict, list[str]]:
    outputs = {}
    for variant in ("sles", "micro"):
        with tempfile.TemporaryDirectory(prefix="bv-prepare-") as tmp:
            outputs[variant], _ = hub.run_generator(f"{DIGITS[release]}-{variant}", mi_ids, slfo_prs, Path(tmp))
    return merge_with_conflicts(outputs["sles"], outputs["micro"])


def missing_mis(repository_set: dict, mi_ids: list[str]) -> list[str]:
    """Presence only: an MI is missing when no key of the Repository set carries its id."""
    keys = {key for repos in repository_set.values() for key in repos}
    return [mi for mi in mi_ids if not any(k == mi or k.startswith(f"{mi}_") for k in keys)]


def prepare(args, outdir: Path) -> dict:
    tickets = []
    for value in args.jira:
        key, override = hub.ticket_key(value)
        tickets.append(hub.parse_ticket(hub.fetch_issue(key, hub.jira_url(), hub.jira_token()), override))
    plan = hub.plan_releases(tickets)
    if not any(plan.values()):
        raise SystemExit("no MI ids found in the ticket(s)")
    gate = {
        "status": "green", "recency_days": args.recency_days,
        "due_date": next((t["due_date"] for t in tickets if t["due_date"]), None),
        "tickets": [{k: t[k] for k in ("key", "release", "mi_ids", "slfo_prs", "not_ready")} for t in tickets],
        "missing": {}, "merge_warnings": {},
    }
    for release, mis in plan.items():
        slfo = [pr for t in tickets if t["release"] == release for pr in t["slfo_prs"]]
        repository_set, conflicts = build_repository_set(release, mis, slfo)
        (outdir / f"hub-{release}-custom_repositories.json").write_text(
            json.dumps(repository_set, indent=2, sort_keys=True), encoding="utf-8")
        gate["missing"][release] = missing_mis(repository_set, mis)
        gate["merge_warnings"][release] = conflicts
    if any(gate["missing"].values()) or any(gate["merge_warnings"].values()):
        gate["status"] = "blocked"
    return gate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jira", nargs="+", required=True, metavar="KEY[=REL]", help="one or two release tickets")
    parser.add_argument("--recency-days", type=int, default=21, help="recorded in gate.json (default %(default)s)")
    parser.add_argument("--outdir", default="bv-prepare")
    args = parser.parse_args(argv)
    if len(args.jira) > 2:
        parser.error("at most two tickets (a 5.1 and a 5.2 one)")
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        gate = prepare(args, outdir)
    except SystemExit as e:
        gate = {"status": "broken", "error": str(e.code)}
    (outdir / "gate.json").write_text(json.dumps(gate, indent=2, sort_keys=True), encoding="utf-8")
    print(f"bv-prepare: gate {gate['status']}" + (f": {gate['error']}" if "error" in gate else ""))
    return {"green": EXIT_GREEN, "blocked": EXIT_BLOCKED}.get(gate["status"], EXIT_BROKEN)


if __name__ == "__main__":
    sys.exit(main())
