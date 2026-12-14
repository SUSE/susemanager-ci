#!/usr/bin/env python3
"""bv-prepare: Jira release ticket(s) -> merged Repository set per version + gate.json.

Wraps hub_release_repositories.py (Jira read, generator runs, sles+micro merge) and adds the package gate.
Output in --outdir: hub-<release>-custom_repositories.json (the Repository set) and gate.json.

Exit status (the Jenkins job maps it to the build result):
  0  green    SUCCESS
  10 blocked  UNSTABLE: an MI has no repository, a shared key differs between sles and micro, an expected
              package is missing or older than --recency-days before the due date, or a NOT READY row is not
              on the non-blocking list (that one only warns, per release list)
  1  broken   FAILURE: Jira or IBS unreachable, bad ticket

Expected packages: <expected-dir>/<release>.json, hand-maintained (no file = blocked, listed in gate.json "blockers"):
  {"non_blocking": ["text of a NOT READY row that only warns"],
   "packages": {"<rpm base name>": {"tier": "required|watched",   # watched: only when some repo ships it
                                    "scope": "client|server|proxy",  # default client
                                    "only": ["family, glob or minion name"], "except": ["same"],  # families: FAMILIES below
                                    "deb": "<name on debian/ubuntu/raspios targets>"}}}
The gate checks the targets that have a custom repository (keys of the Repository set); client minions of the node tables without one are only named in a warning. Build time = <time build=> of the repo's primary.xml(.gz).

Same environment as hub_release_repositories.py: JIRA_API_TOKEN, JIRA_URL (and IBS_URL_PREFIX for a fake IBS).
"""
import argparse
import fnmatch
import gzip
import html
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import hub_release_repositories as hub
from repository_versions import nodes_by_version
from merge_hub_repositories import merge_with_conflicts

EXIT_GREEN, EXIT_BLOCKED, EXIT_BROKEN = 0, 10, 1
DIGITS = {"5.1": "51", "5.2": "52"}
TOKEN_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+(=5\.[12])?$")
MAX_RECENCY_DAYS = 365
PER_RELEASE = ("mis", "container_registry", "checks", "due_dates", "missing", "merge_warnings", "missing_packages", "stale_packages", "not_ready_rows")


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


def fetch(url: str) -> bytes | None:
    """Body of a URL, None on 404 (not published), SystemExit when the mirror cannot be reached."""
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise SystemExit(f"IBS answered HTTP {e.code} for {url}")
    except urllib.error.URLError as e:
        raise SystemExit(f"Cannot reach IBS at {url}: {e.reason}")


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def unzstd(body: bytes, url: str) -> bytes:
    """Decodes zstd primary metadata (ToTest repos) with the zstd command; the agent needs it installed."""
    try:
        return subprocess.run(["zstd", "-dc"], input=body, capture_output=True, check=True).stdout
    except FileNotFoundError:
        raise SystemExit(f"the zstd command is not installed on this agent, cannot read the zstd metadata of {url}")
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"zstd could not decode the metadata of {url}: {e.stderr.decode(errors='replace')[:200]}")


def arches_of(target: str) -> tuple[str, ...]:
    """RPM architectures a target installs: its own and noarch (servers, proxies and the other minions are x86_64)."""
    match = re.search(r"(arm|ppc|s390)_minion$", target)
    return ({"arm": "aarch64", "ppc": "ppc64le", "s390": "s390x"}.get(match.group(1), "x86_64") if match else "x86_64", "noarch")


def repo_builds(url: str, deb: bool, arches: tuple[str, ...] = ()) -> dict[str, int | None]:
    """Package name -> newest RPM build time (epoch) of one repository, only the RPMs of the given architectures.
    Debian repos carry no build time (None) and no architecture check."""
    url = url.rstrip("/") + "/"
    if deb:
        body = fetch(url + "Packages")
        names = [line[9:].strip() for line in (body or b"").decode().splitlines() if line.startswith("Package:")]
        return dict.fromkeys(names)
    repomd = fetch(url + "repodata/repomd.xml")
    if not repomd:
        return {}
    href = next((loc.get("href") for data in ET.fromstring(repomd) if data.get("type") == "primary"
                 for loc in data if local(loc.tag) == "location"), None)
    body = fetch(url + href) if href else None
    if not body:
        return {}
    if href.endswith(".gz"):
        body = gzip.decompress(body)
    elif href.endswith(".zst"):
        body = unzstd(body, url)
    elif not href.endswith(".xml"):
        raise SystemExit(f"unsupported primary metadata format {href} in {url}")
    builds: dict[str, int | None] = {}
    for pkg in ET.fromstring(body):
        name = next(c.text for c in pkg if local(c.tag) == "name")
        if next((c.text for c in pkg if local(c.tag) == "arch"), None) not in arches:  # e.g. an aarch64 RPM in an x86_64 target
            continue
        built = int(next(c.get("build") for c in pkg if local(c.tag) == "time"))
        builds[name] = max(built, builds.get(name, 0))
    return builds


def scope_of(target: str) -> str:
    return "server" if target.startswith("server") else "proxy" if target.startswith("proxy") else "client"


def is_deb(target: str) -> bool:
    # shortcut: deb vs rpm by target name prefix; a new deb family needs its prefix here (test_is_deb_over_every_target_key pins the list)
    return target.startswith(("debian", "ubuntu", "raspios"))


# family name -> globs of minion keys; only/except of the expected files take family names, globs or minion names
FAMILIES = {
    "sles12": ["sles12*_minion"],
    "sles15": ["sles15*_minion", "slesforsap15*_minion", "salt_migration_minion"],
    "sles16": ["sles16*_minion", "slesforsap16*_minion", "opensuse16*_minion"],
    "slemicro5": ["slemicro5*_minion"],
    "slmicro6": ["slmicro6*_minion"],
    "el7": ["centos7_minion", "rhel7_minion"],
    "el8": ["alma8_minion", "rhel8_minion", "rocky8_minion"],
    "el9": ["alma9_minion", "rhel9_minion", "rocky9_minion", "liberty9_minion", "oracle9_minion",
            "amazon2023_minion", "openeuler2403_minion"],
    "el10": ["alma10_minion", "rhel10_minion", "rocky10_minion", "liberty10_minion", "oracle10_minion"],
    "deb": ["debian*_minion", "ubuntu*_minion", "raspios*_minion"],
}


def matches(target: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(target, g) for p in patterns for g in FAMILIES.get(p, [p]))


def applies(spec: dict, target: str) -> bool:
    if scope_of(target) != spec.get("scope", "client"):
        return False
    if "only" in spec and not matches(target, spec["only"]):
        return False
    return not matches(target, spec.get("except", []))


def expected_targets(release: str, repository_set: dict) -> list[str]:
    """Targets the gate knows: keys of the Repository set plus the client minions of the node tables;
    those without a custom repository are only named in a warning."""
    nodes = {key for variant in ("sles", "micro") for part in nodes_by_version[f"{DIGITS[release]}-{variant}"].values()
             for key in part if key.endswith("_minion")}
    return sorted(nodes | set(repository_set))


def unchecked_targets(release: str, repository_set: dict) -> list[str]:
    return [t for t in expected_targets(release, repository_set) if t not in repository_set]


# campaign content (form "Content 5.x") -> target scopes the package gate checks; unset = everything
CONTENT_SCOPES = {"server": {"server", "proxy"}, "client_tools": {"client"}, "server+client_tools": {"server", "proxy", "client"}}


def package_gate(repository_set: dict, expected: dict, cutoff: int | None, cache: dict,
                 scopes: set[str] | None = None) -> tuple[dict, dict, dict]:
    """(missing, stale, checks) per target that receives a custom repository; checks = {target: {package: ok|missing|stale}}. Required packages must be on every such
    target they apply to; watched ones only when some repository of the set ships them.
    scopes: only targets of these scopes are checked (server-only content must not need client tools)."""
    builds: dict[str, dict] = {}
    for target, repos in repository_set.items():
        if scopes and scope_of(target) not in scopes:
            continue
        found: dict[str, int | None] = {}
        for url in repos.values():
            key = (url, is_deb(target), () if is_deb(target) else arches_of(target))
            if key not in cache:
                cache[key] = repo_builds(*key)
            for name, built in cache[key].items():
                found[name] = max(built, found.get(name) or 0) if built else found.get(name)
        builds[target] = found
    shipped = {name for found in builds.values() for name in found}
    missing: dict[str, list[str]] = {}
    stale: dict[str, list[dict]] = {}
    checks: dict[str, dict[str, str]] = {}
    for package, spec in expected.get("packages", {}).items():
        if spec.get("tier", "required") == "watched" and package not in shipped and spec.get("deb", package) not in shipped:
            continue
        for target, found in builds.items():
            if not applies(spec, target):
                continue
            name = spec["deb"] if is_deb(target) and "deb" in spec else package
            if name not in found:
                missing.setdefault(target, []).append(package)
                checks.setdefault(target, {})[package] = "missing"
            elif cutoff and found[name] and found[name] < cutoff:  # deb targets have no build time: never stale
                stale.setdefault(target, []).append({
                    "package": package,
                    "build_time": datetime.fromtimestamp(found[name], timezone.utc).strftime("%Y-%m-%d")})
                checks.setdefault(target, {})[package] = "stale"
            else:
                checks.setdefault(target, {})[package] = "ok"
    return missing, stale, checks


def load_expected(directory: Path, release: str) -> dict | None:
    path = directory / f"{release}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def validate(args) -> None:
    for value in args.jira:
        if not TOKEN_RE.match(value):
            raise SystemExit(f"bad --jira value {value!r}: expected KEY or KEY=5.1|5.2, like MSQA-1062")
    if not re.fullmatch(r"[0-9]{1,4}", args.recency_days) or not 1 <= int(args.recency_days) <= MAX_RECENCY_DAYS:
        raise SystemExit(f"bad recency_days {args.recency_days!r}: expected a whole number of days, 1 to {MAX_RECENCY_DAYS}")
    args.recency_days = int(args.recency_days)
    given = [a.partition("=")[0] for a in args.content.split()]
    twice = next((r for r in given if given.count(r) > 1), None)
    if twice:  # per_release() would keep both values and the first one would win silently
        raise SystemExit(f"bad --content: {twice} given more than once, use {twice}=server+client_tools for both")
    bad = [c for c in (a.partition("=")[2] for a in args.content.split()) if c not in CONTENT_SCOPES]
    if bad:
        raise SystemExit(f"bad --content value {bad[0]!r}: expected REL=server|client_tools|server+client_tools")


def prepare(args, outdir: Path, sets: dict) -> dict:
    validate(args)
    tickets = []
    for value in args.jira:
        key, override = hub.ticket_key(value)
        tickets.append(hub.parse_ticket(hub.fetch_issue(key, hub.jira_url(), hub.jira_token()), override))
    plan = hub.plan_releases(tickets)
    if not any(plan.values()) and not any(hub.plan_slfo_prs(tickets).values()):
        raise SystemExit("no MI ids found in the ticket(s)")
    selected = [r.strip() for r in args.releases.split(",") if r.strip()] or list(plan)
    if any(r not in plan for r in selected):
        raise SystemExit(f"--releases {args.releases!r}: the ticket(s) give a plan for {', '.join(plan)} only")
    plan = {release: mis for release, mis in plan.items() if release in selected}
    slfo_plan = hub.plan_slfo_prs(tickets)
    gate = {
        "status": "green", "recency_days": args.recency_days, "due_dates": {},
        "tickets": [{k: t[k] for k in ("key", "release", "mi_ids", "slfo_prs", "not_ready")} for t in tickets],
        "missing": {}, "merge_warnings": {}, "missing_packages": {}, "stale_packages": {}, "checks": {}, "warnings": [],
        "blockers": [], "not_ready_rows": {release: [] for release in plan},
    }
    cache: dict = {}
    content_scopes = {r: CONTENT_SCOPES[c[0]] for r, c in hub.per_release(args.content.split(), "--content").items() if c}
    proxy_from = {r: v[0] for r, v in hub.per_release(args.proxy_pr_from.split(), "--proxy-pr-from").items()}
    # the policy of a ticket's release is needed for its rows even when only the other version is built
    expected_by_release = {release: load_expected(Path(args.expected_dir), release) for release in {*plan, *(t["release"] for t in tickets)}}
    for ticket in tickets:
        non_blocking = [e.strip() for e in (expected_by_release.get(ticket["release"]) or {}).get("non_blocking", []) if e.strip()]
        for row in ticket["not_ready_rows"]:
            # a server/proxy row blocks the release of its ticket; client tools are shared by both versions
            blocks = [r for r in plan if r == ticket["release"] or row not in ticket["not_ready_server_rows"]]
            if not blocks:
                continue
            if any(entry in row for entry in non_blocking):
                gate["warnings"].append(f"NOT READY (non-blocking): {plain_row(row)}")
                continue
            for release in blocks:
                if row not in gate["not_ready_rows"][release]:
                    gate["not_ready_rows"][release].append(row)
    gate["mis"] = {release: [{"mi": mi, "ticket": next(t["key"] for t in tickets if mi in t["mi_ids"] or mi in t.get("shared_mi_ids", [])),
                              "shared": not any(t["release"] == release and mi in t["mi_ids"] for t in tickets)} for mi in mis]
                   for release, mis in plan.items()}
    # the containers MI of the ticket of each release: the pipelines must run its images, not their default registry (gate["container_registry"], read by the n8n start workflow)
    gate["container_registry"] = {}
    for release in plan:
        if release in content_scopes and "server" not in content_scopes[release]:
            continue  # client tools only: the server and proxy containers are not under test
        mi = next((t["container_mi"] for t in tickets if t["release"] == release and t.get("container_mi")), None)
        if mi:
            gate["container_registry"][release] = hub.container_registry(release, mi)
        else:
            gate["warnings"].append(f"{release}: no containers MI in the ticket(s), the pipelines keep their default container registry")
    for release, mis in plan.items():
        slfo = slfo_plan[release]
        try:
            repository_set, conflicts = build_repository_set(release, mis, slfo)
        except SystemExit as e:
            if "was not found on IBS" not in str(e.code):
                raise
            # a released ticket: its PullRequest repositories are deleted. Block this version, keep checking the other one
            gone = re.search(r"SLFO PullRequest id (\d+) was not found", str(e.code))
            gate["blockers"].append(f"{release}: the ticket(s) look released, SLFO PullRequest {gone.group(1) if gone else '?'} "
                                    "is gone from IBS (its repositories are deleted once released)")
            for section in ("missing", "merge_warnings", "missing_packages", "stale_packages", "checks"):
                gate[section][release] = [] if section in ("missing", "merge_warnings") else {}
            gate["due_dates"][release] = None
            continue
        key = proxy_from.get(release)
        if key and slfo and not hub.apply_proxy_pr(repository_set, key):
            gate["warnings"].append(f"{release}: no slfo_pr_* entry on {key}, the proxy keeps its old repositories")
        (outdir / f"hub-{release}-custom_repositories.json").write_text(
            json.dumps(repository_set, indent=2, sort_keys=True), encoding="utf-8")
        sets[release] = repository_set
        gate["missing"][release] = missing_mis(repository_set, mis)
        gate["merge_warnings"][release] = conflicts
        # due date of the tickets of this release; only a release without a ticket of its own (5.1 built from a 5.2 ticket) borrows one
        own = [t for t in tickets if t["release"] == release]
        due = next((t["due_date"] for t in (own or tickets) if t["due_date"]), None)
        gate["due_dates"][release] = due
        cutoff = None
        if due:
            cutoff = int(datetime.combine(date.fromisoformat(due) - timedelta(days=args.recency_days),
                                          datetime.min.time(), timezone.utc).timestamp())
        else:
            gate["warnings"].append(f"{release}: no due date on the ticket(s), staleness not checked")
        expected = expected_by_release[release]
        if expected is None:
            gate["blockers"].append(f"{release}: no expected-package file {Path(args.expected_dir) / (release + '.json')}, packages cannot be checked")
        gate["missing_packages"][release], gate["stale_packages"][release], gate["checks"][release] = (
            package_gate(repository_set, expected, cutoff, cache, content_scopes.get(release)) if expected else ({}, {}, {}))
        unchecked = unchecked_targets(release, repository_set)
        if unchecked:
            gate["warnings"].append(f"{release}: no custom repository for {', '.join(unchecked)}, packages not checked there")
    gate["warnings"].append("deb staleness not checked: debian/ubuntu/raspios repositories carry no build time (presence only)")
    gate["status"] = status_of(gate)
    return gate


def status_of(gate: dict) -> str:
    blocked = any(v for k in ("missing", "merge_warnings", "missing_packages", "stale_packages") for v in gate[k].values() if v)
    return "blocked" if blocked or any(gate["not_ready_rows"].values()) or gate["blockers"] else "green"


def split_gate(gate: dict, release: str) -> dict:
    """The gate of one version: per-release sections cut to it, its own blockers and status.
    Tickets, NOT READY rows and warnings are shared, they are not per version."""
    part = {k: ({r: v for r, v in value.items() if r == release} if k in PER_RELEASE else value) for k, value in gate.items()}
    part["blockers"] = [b for b in gate["blockers"] if b.startswith(f"{release}:")]
    part["status"] = status_of(part)
    part["can_start"] = part["status"] == "green"
    part["reasons"] = reasons_of(part)
    return part


def conflict_text(key: str) -> str:
    return f"{key}: repositories differ between the sles and micro runs"


def reasons_of(gate: dict) -> list[str]:
    """Why a version cannot start, one plain sentence each (read by people and by Fistron)."""
    return (gate["blockers"]
            + [f"MI {mi} has no repository" for mis in gate["missing"].values() for mi in mis]
            + [conflict_text(k) for ks in gate["merge_warnings"].values() for k in ks]
            + [f"{target}: {', '.join(pkgs)} missing" for per in gate["missing_packages"].values() for target, pkgs in per.items()]
            + [f"{target}: {i['package']} built {i['build_time']} (too old)"
               for per in gate["stale_packages"].values() for target, items in per.items() for i in items]
            + [plain_row(row) for rows in gate["not_ready_rows"].values() for row in rows])


def plain_row(row: str) -> str:
    """A Jira table row without the colour markup and the empty cells."""
    cells = (c.strip() for c in re.sub(r"\{color[^}]*\}", "", row).strip("|").split("|"))
    return " | ".join(c for c in cells if c)


def render_cards(gate: dict, e) -> str:
    """Three checks at a glance. A blocker (e.g. no expected-package file) stops the package check: those cards read NOT CHECKED."""
    def card(title: str, problems: list[str], stopped: bool = False, info: list[str] = ()) -> str:
        label = "BLOCK" if problems else "NOT CHECKED" if stopped else "PASS"
        rows = "".join(f"<li>{e(p)}</li>" for p in [*(problems or (gate["blockers"] if stopped else [])), *info]) or "<li>nothing to report</li>"
        return f"<div class='chk {label.split()[0].lower()}'><h3>{label} · {title}</h3><ul>{rows}</ul></div>"
    stopped = bool(gate["blockers"])
    return "<div class='checks'>" + (card("Repository", [f"MI {mi} ({rel}) has no repository" for rel, mis in gate["missing"].items() for mi in mis]
                 + [f"{rel}: {conflict_text(k)}" for rel, ks in gate["merge_warnings"].items() for k in ks]
                 + [b for b in gate["blockers"] if "look released" in b],
                 info=[f"{rel}: MI {m['mi']} from {m['ticket']}" + (" (shared with the other release)" if m["shared"] else "")
                       for rel, mis in gate.get("mis", {}).items() for m in mis])
            + card("Package list", [f"{rel}: {target} missing {', '.join(pkgs)}" for rel, per in gate["missing_packages"].items()
                                    for target, pkgs in per.items()], stopped)
            + card("Date", [f"{rel}: {target} {i['package']} built {i['build_time']}" for rel, per in gate["stale_packages"].items()
                            for target, items in per.items() for i in items], stopped)) + "</div>"


REPORT_CSS = """
body{font:14px/1.45 system-ui,sans-serif;color:#1d2733;margin:0;background:#f5f7fa}
.wrap{padding:8px 10px}h1{font-size:22px;margin:0 0 20px;display:flex;gap:12px;align-items:center}h2{font-size:16px;margin:0 0 8px}h3{font-size:14px;margin:0 0 4px}
.status{color:#fff;background:#c62828;padding:0 14px;border-radius:8px;text-transform:uppercase}.status.green{background:#2e7d32}
table{border-collapse:collapse}td,th{padding:4px 8px;border-bottom:1px solid #dde3ea;text-align:left}th{font-size:12px;color:#667;text-transform:uppercase}
.card{background:#fff;border:1px solid #dde3ea;border-radius:8px;padding:14px 16px;margin:8px 0}
.red{border-left:6px solid #c62828}.org{border-left:6px solid #e65100}.blue{border-left:6px solid #1565c0}.grn{border-left:6px solid #2e7d32}
.tiles{display:flex;gap:8px}.tile{flex:1;background:#fff;border:1px solid #dde3ea;border-radius:8px;padding:12px 16px}.tile b{display:block;font-size:24px}
.pill{margin-right:4px;display:inline-block;padding:1px 9px;border-radius:10px;font-size:12px;font-weight:600}.p-red{background:#fdecea;color:#c62828}.p-org{background:#fff3e0;color:#e65100}.p-grn{background:#e8f5e9;color:#2e7d32}
.checks{display:flex;gap:8px;margin:8px 0}.chk{flex:1;background:#fff;border:1px solid #dde3ea;border-radius:8px;padding:8px 14px;border-top:4px solid #2e7d32}
.chk.block{border-top-color:#c62828}.chk.not{border-top-color:#9aa5b1}.chk ul{margin:4px 0;padding-left:18px}
.hint{color:#667;font-size:12px}.chip{display:inline-block;padding:1px 8px;margin:2px;border-radius:10px;background:#eceff3;font-size:12px}
.scroll{overflow-x:auto;max-width:100%}.scroll table{width:100%}
th.rot{height:150px;white-space:nowrap;padding:2px;vertical-align:bottom}th.rot div{writing-mode:vertical-rl;transform:rotate(180deg);margin:0 auto;font-size:11px;font-weight:600}
.cell{text-align:center;min-width:22px}.c-ok{background:#c8e6c9;color:#2e7d32}.c-missing{background:#ffcdd2;color:#c62828;font-weight:700}.c-stale{background:#ffe0b2;color:#e65100;font-weight:700}.c-na{background:#f1f3f5}
td.stick,th.stick{position:sticky;left:0;background:#fff;z-index:1;white-space:nowrap}
"""
CELL = {"ok": ("c-ok", "✓"), "missing": ("c-missing", "✗"), "stale": ("c-stale", "⏱")}
UNCHECKED_RE = re.compile(r"^(\S+): no custom repository for (.*), packages not checked there$")


def release_window(gate: dict, release: str) -> str | None:
    """First day a package build still counts (due date minus recency_days)."""
    due = gate["due_dates"].get(release)
    return str(date.fromisoformat(due) - timedelta(days=int(gate["recency_days"]))) if due else None


def not_ready_cells(row: str) -> tuple[str, str, str | None]:
    """(product, component, filter URL or None) of a NOT READY Jira row."""
    cells = [c.strip() for c in re.sub(r"\{color[^}]*\}", "", row).strip().strip("|").split("|")]
    url = re.search(r"\[(https?://[^\]|\s]+)\]", row)
    return cells[0], cells[1] if len(cells) > 1 else "", url.group(1) if url else None


def render_report(gate: dict, sets: dict) -> str:
    """Self-contained HTML page of gate.json and the Repository sets. Every value is escaped (Jira text is untrusted)."""
    e = lambda v: html.escape(str(v))  # noqa: E731
    title = "Build Validation Pre-Flight Report"
    out = [f"<html><head><meta charset='utf-8'><title>{title}</title><style>{REPORT_CSS}</style></head><body><div class='wrap'>"
           f"<h1>{title} <span class='status {'green' if gate['status'] == 'green' else ''}'>{e(gate['status'])}</span></h1>"]
    if "error" in gate:
        out.append(f"<pre>{e(gate['error'])}</pre>")
        return "".join(out) + "</div></body></html>"
    releases = list(gate["due_dates"])
    rows = []  # (type, css, release, what html, how to unblock) per blocking problem
    for release in releases:
        window = release_window(gate, release)
        for target, items in gate["stale_packages"][release].items():
            for i in items:
                rows.append(("TOO OLD", release, f"<b>{e(i['package'])}</b> on {e(target)}<br><span class='hint'>built {e(i['build_time'])}"
                             + (f", window starts {e(window)}" if window else "") + "</span>",
                             "Add a newer MI or rebuild the package, or raise <code>recency_days</code> for this campaign."))
        for target, pkgs in gate["missing_packages"][release].items():
            for package in pkgs:
                rows.append(("MISSING", release, f"<b>{e(package)}</b> on {e(target)}",
                             f"Add the MI that ships it to the Jira ticket, or fix <code>expected_packages/{e(release)}.json</code>."))
        rows += [("NO REPOSITORY", release, f"MI {e(mi)}", "Check that the MI is published on IBS and belongs to this release.") for mi in gate["missing"][release]]
        rows += [("MERGE", release, e(conflict_text(k)), "The sles and micro runs gave different URLs for this key: fix the MI or the merge input.")
                 for k in gate["merge_warnings"][release]]
        rows += [("BLOCKER", release, e(b), "Fix what the message names, then run the job again.") for b in gate["blockers"] if b.startswith(f"{release}:")]
    not_ready = [(release, row) for release in releases for row in gate["not_ready_rows"][release]]
    unchecked = {m.group(1): m.group(2).split(", ") for m in (UNCHECKED_RE.match(w) for w in gate["warnings"]) if m}
    other_warnings = [w for w in gate["warnings"] if not UNCHECKED_RE.match(w)]
    all_checks = [v for per in gate.get("checks", {}).values() for row in per.values() for v in row.values()]
    tiles = [(len(rows), "blocks", "#c62828"), (len(not_ready), "not ready", "#c62828"), (len(gate["warnings"]), "warnings", "#e65100"),
             (all_checks.count("ok"), "packages ok", "#2e7d32"), (len(all_checks) - all_checks.count("ok"), "packages bad", "#c62828")]
    out.append("<div class='tiles'>" + "".join(f"<div class='tile' style='border-top:4px solid {c}'><b style='color:{c}'>{n}</b>{label}</div>" for n, label, c in tiles) + "</div>")
    out.append(render_cards(gate, e))
    due_text = ", ".join(f"{r}: {d or 'not available'}" for r, d in gate["due_dates"].items())
    out.append(f"<div class='card blue'><h2>Tickets</h2><p class='hint'>Due dates: {e(due_text)}, recency: {e(gate['recency_days'])} days</p><table>"
               "<tr><th>Ticket</th><th>Release</th><th>MIs</th><th>PR projects</th></tr>")
    out += [f"<tr><td>{e(t['key'])}</td><td>{e(t['release'])}</td><td>{e(', '.join(t['mi_ids']) or '-')}</td>"
            f"<td>{e(', '.join(t['slfo_prs']) or '-')}</td></tr>" for t in gate["tickets"]]
    out.append("</table></div>")
    if rows:
        out.append(f"<div class='card red'><h2>Blocks ({len(rows)})</h2><table style='width:100%'><tr><th>Type</th><th>Release</th><th>What</th><th>How to unblock</th></tr>"
                   + "".join(f"<tr><td><span class='pill p-red'>{t}</span></td><td>{e(r)}</td><td>{what}</td><td>{how}</td></tr>" for t, r, what, how in rows) + "</table></div>")
    if not_ready:
        trs = ""
        for release, row in not_ready:
            product, part, url = not_ready_cells(row)
            link = f"<br><a href='{e(url)}'>check the build</a>" if url else ""
            trs += (f"<tr><td><span class='pill p-red'>NOT READY</span></td><td>{e(release)}</td><td><b>{e(product)}</b> · {e(part)}{link}</td>"
                    f"<td>Wait until the Jira row is READY, or list it under <code>non_blocking</code> in <code>expected_packages/{e(release)}.json</code> if it does not matter.</td></tr>")
        out.append(f"<div class='card red'><h2>Not ready ({len(not_ready)})</h2><table style='width:100%'><tr><th>Type</th><th>Release</th><th>What</th><th>How to unblock</th></tr>{trs}</table></div>")
    if gate["warnings"]:
        out.append(f"<div class='card org'><h2>Warnings ({len(gate['warnings'])})</h2>"
                   + "".join(f"<details><summary>{e(w[:110])}{'…' if len(w) > 110 else ''}</summary><p>{e(w)}</p></details>" for w in other_warnings)
                   + "".join(f"<details><summary>{e(r)}: packages not checked on {len(ts)} client minions (no custom repository)</summary>"
                             + "".join(f"<span class='chip'>{e(t)}</span>" for t in ts) + "</details>" for r, ts in unchecked.items()) + "</div>")
    for release in releases:
        checks = gate.get("checks", {}).get(release, {})
        bad = sum(v != "ok" for row in checks.values() for v in row.values())
        good = sum(v == "ok" for row in checks.values() for v in row.values())
        wrong = bool(bad or gate["missing"][release] or gate["merge_warnings"][release] or any(b.startswith(f"{release}:") for b in gate["blockers"]))
        repository_set = sets.get(release, {})
        out.append(f"<div class='card {'red' if wrong else 'grn'}' id='rel-{e(release)}'><h2>{e(release)} · MIs and packages "
                   + (f"<span class='pill p-red'>{bad} not ok</span>" if bad else "<span class='pill p-grn'>all found</span>") + f" <span class='hint'>{good} ✓</span></h2>")
        mis = gate.get("mis", {}).get(release, [])
        if mis:
            out.append("<p><b>MIs:</b> " + "".join(
                f"<span class='pill p-grn'>{e(m['mi'])}</span> <span class='hint'>{e(m['ticket'])}" + (" · shared with the other release" if m["shared"] else "")
                + f" · {sum(k == m['mi'] or k.startswith(m['mi'] + '_') for repos in repository_set.values() for k in repos)} repositories</span> &nbsp; " for m in mis) + "</p>")
        else:
            out.append("<p><b>MIs:</b> none, this release has no MI of its own (client tools and PRs only)</p>")
        out.append(f"<details><summary><b>Repository set</b> ({sum(len(r) for r in repository_set.values())} repositories)</summary><table><tr><th>Target</th><th>Key</th><th>URL</th></tr>")
        out += [f"<tr><td>{e(target)}</td><td>{e(key)}</td><td>{e(url)}</td></tr>"
                for target, repos in sorted(repository_set.items()) for key, url in sorted(repos.items())]
        out.append("</table></details>")
        if checks:
            packages = sorted({p for row in checks.values() for p in row})
            out.append("<p class='hint'>✓ found · ⏱ found but too old · ✗ missing · empty: not expected on this target</p><div class='scroll'><table><tr><th class='stick'>target</th>"
                       + "".join(f"<th class='rot'><div>{e(p)}</div></th>" for p in packages) + "</tr>")
            for target in sorted(checks):
                out.append(f"<tr><td class='stick'>{e(target)}</td>" + "".join(
                    (lambda c: f"<td class='cell {c[0]}'>{c[1]}</td>")(CELL.get(checks[target].get(p), ("c-na", ""))) for p in packages) + "</tr>")
            out.append("</table></div>")
        else:
            out.append("<p class='hint'>Packages were not checked for this release.</p>")
        out.append("</div>")
    return "".join(out) + "</div></body></html>"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # a bad argument is a broken gate (gate.json, report.html), not a bare exit 2
        raise SystemExit(f"bad arguments: {message}")


def main(argv=None) -> int:
    # --outdir first, so that even an argument error can write its gate.json
    where = Parser(add_help=False, allow_abbrev=False)
    where.add_argument("--outdir", default="bv-prepare")
    try:
        outdir = Path(where.parse_known_args(argv)[0].outdir)
    except SystemExit:  # "--outdir" without a value: the main parser reports it, in the default directory
        outdir = Path("bv-prepare")
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jira", nargs="+", required=True, metavar="KEY[=REL]",
                        help="one or two release tickets; give it as --jira=\"KEY KEY\" when the text comes from a user")
    parser.add_argument("--proxy-pr-from", default="5.1=slmicro61_minion 5.2=slmicro62_minion", metavar="REL=MINION_KEY",
                        help="copy the SL Micro PR of this minion to the transactional proxy, per version, space separated "
                             "(same step as hub_release_repositories --proxy-pr-from; empty = none; default %(default)s)")
    parser.add_argument("--releases", default="", help="versions to build, comma separated, e.g. 5.2 or 5.1,5.2 "
                        "(default: every version the tickets give a plan for)")
    parser.add_argument("--content", default="", metavar="REL=CONTENT",
                        help="what each version ships, space separated: server, client_tools or server+client_tools "
                             "(e.g. '5.1=server 5.2=server+client_tools'); the package gate skips the other targets. Empty = all")
    parser.add_argument("--recency-days", default="21", help="recorded in gate.json (default %(default)s)")
    parser.add_argument("--expected-dir", default=str(Path(__file__).resolve().parent / "expected_packages"),
                        help="directory with <release>.json, the hand-maintained expected packages (default %(default)s)")
    parser.add_argument("--outdir", default="bv-prepare")
    outdir.mkdir(parents=True, exist_ok=True)
    # a failed rerun must not leave the files of an earlier green run for n8n or a person to pick up
    for stale in (*outdir.glob("gate*.json"), *outdir.glob("report*.html"), *outdir.glob("hub-*-custom_repositories.json")):
        stale.unlink()
    sets: dict = {}
    try:
        args = parser.parse_args(argv)
        args.jira = " ".join(args.jira).split()
        if not args.jira:
            raise SystemExit("no ticket given in --jira")
        for value in args.jira:  # before anything else looks at the text
            if not TOKEN_RE.match(value):
                raise SystemExit(f"bad --jira value {value!r}: expected KEY or KEY=5.1|5.2, like MSQA-1062")
        if len(args.jira) > 2:
            raise SystemExit("at most two tickets (a 5.1 and a 5.2 one)")
        gate = prepare(args, outdir, sets)
    except SystemExit as e:
        if not isinstance(e.code, str):  # --help
            raise
        gate = {"status": "broken", "error": str(e.code)}
    except Exception as e:  # noqa: BLE001 - n8n reads gate.json also for FAILURE builds
        gate = {"status": "broken", "error": f"{type(e).__name__}: {e}"}
    gate["can_start"] = gate["status"] == "green"
    gate["reasons"] = [gate["error"]] if "error" in gate else reasons_of(gate)
    (outdir / "gate.json").write_text(json.dumps(gate, indent=2, sort_keys=True), encoding="utf-8")
    (outdir / "report.html").write_text(render_report(gate, sets), encoding="utf-8")
    if "error" not in gate:
        for release in gate["due_dates"]:  # one gate and one report per version, next to the combined ones
            repository_set = sets.get(release, {})
            part = split_gate(gate, release)
            (outdir / f"gate-{release}.json").write_text(json.dumps(part, indent=2, sort_keys=True), encoding="utf-8")
            (outdir / f"report-{release}.html").write_text(render_report(part, {release: repository_set}), encoding="utf-8")
    print(f"bv-prepare: gate {gate['status']}" + (f": {gate['error']}" if "error" in gate else ""))
    return {"green": EXIT_GREEN, "blocked": EXIT_BLOCKED}.get(gate["status"], EXIT_BROKEN)


if __name__ == "__main__":
    sys.exit(main())
