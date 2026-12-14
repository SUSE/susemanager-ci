# bv-prepare

Answers one question before a Build Validation (BV) campaign starts: **can BV start for 5.1 / 5.2, and if not, why?**

It reads the MSQA Jira release ticket(s), builds the `custom_repositories.json` of each version, and checks that the repositories hold the packages the release must deliver. It never triggers a BV pipeline.

## Flow

```mermaid
flowchart LR
  J[Jira MSQA ticket 5.1 and/or 5.2] --> P[parse MIs, SLFO PRs, NOT READY rows]
  P --> R[route per version: own server MIs/PRs + the client tools of both tickets]
  R --> G[generate + merge Repository set per version]
  G --> C[gate: repos, packages, recency]
  C --> O[gate-REL.json, report-REL.html]
  O --> S{exit}
  S -->|0| OK[green: SUCCESS]
  S -->|10| BL[blocked: UNSTABLE]
  S -->|1| BR[broken: FAILURE]
```

## Run it

Jenkins job `bv-prepare` (file `jenkins_pipelines/environments/build-validation/bv-prepare`). Always pass the repo and ref that hold this code:

| Parameter | Meaning |
|---|---|
| `jira_tickets` | One or two tickets, `KEY[=REL]`, e.g. `MSQA-1061 MSQA-1062` |
| `releases` | `5.1`, `5.2` or `5.1,5.2`. Empty = every version the tickets give a plan for |
| `proxy_pr_from` | `REL=MINION_KEY`, space separated: copy the SL Micro PR of that minion to the transactional proxy (the `--proxy-pr-from` step of `hub_release_repositories.py`). Default `5.1=slmicro61_minion 5.2=slmicro62_minion`; empty = none. A warning names a minion without PR |
| `content` | What each version ships, `REL=CONTENT` space separated: `server`, `client_tools` or `server+client_tools` (e.g. `5.1=server 5.2=server+client_tools`). The package gate checks only the targets of that content (`server` = server and proxy). Empty = all targets |
| `recency_days` | Days a package build may be older than the Jira due date (default 21) |
| `susemanager_ci_gitrepo` | susemanager-ci repository to run (default `https://github.com/SUSE/susemanager-ci.git`). Only `SUSE` or `maximenoel8` is accepted: the code runs with the Jira token, so other forks are refused |
| `susemanager_ci_ref` | Branch or tag of that repository to run (default `master`) |

The job passes the tickets as one quoted value (`--jira="$BV_JIRA_TICKETS"`), so text typed in the form is data, never an option. Every token must look like `KEY` or `KEY=5.1|5.2`. A bad value, an empty value, more than two tickets or an unknown option gives a `broken` `gate.json` and `report.html` and exit 1.

Locally (needs `JIRA_API_TOKEN`, `JIRA_URL`):

```bash
cd jenkins_pipelines/scripts/json_generator
python3 bv_prepare.py --jira MSQA-1061 MSQA-1062 --releases 5.2 --outdir /tmp/bv-prepare
```

## Output (`--outdir`, archived by the job)

| File | Content |
|---|---|
| `hub-<rel>-custom_repositories.json` | The Repository set to paste into the hub job. Absent when the version is blocked before the build |
| `gate-<rel>.json`, `report-<rel>.html` | Gate and report of one version (a blocked version does not hide the other one) |
| `gate.json`, `report.html` | Both versions together |

`gate.json` and `gate-<rel>.json`: `status` (`green`, `blocked`, `broken`), `can_start` (true only when green), `reasons` (plain sentences, one per problem, empty when green; this is the field to read for "can BV start, and if not, why"), `blockers`, `missing` (MIs without a repository), `missing_packages` and `stale_packages` per target, `merge_warnings`, `not_ready_rows`, `warnings`, `tickets`, `due_dates`, `container_registry` (per version: `registry.suse.de/suse/maintenance/<MI>/suse_sle-15-sp7_update_products_multilinuxmanager<51|52>_update_containerfile`, from the MI on the ticket's "containers" row; absent for a version whose content has no server, and a warning when the ticket has no such row), `mis` (per version: each MI with its ticket and whether it is shared with the other version) and `checks` (per version, per target, every expected package as `ok`, `missing` or `stale`). The HTML report (Build Validation Pre-Flight Report) shows, in this order: count tiles, three cards (Repository, Package list, Date; a blocker turns Package list and Date into NOT CHECKED), Tickets, Blocks, Not ready, Warnings, then one section per version with its MIs, a folded Repository set and the target × package matrix (green found, orange too old, red missing). A version section is red when anything in it is wrong.

## Gate rules

- Every MI of the ticket has a repository on IBS.
- A key shared by the sles and micro tables has the same value in both.
- No `NOT READY` row, unless the row is in the `non_blocking` list of the expected file of its ticket's release. **Client tools are shared by 5.1 and 5.2** (also when a ticket delivers them as a PR only, without any MI: the other version still gets a plan, and the generator is told not to look up open incidents), whichever ticket delivers them: a NOT READY client tools, salt or other-packages row blocks both versions. Server/proxy rows (under the "extensions", "server" or "proxy" headings of the ticket) block the release of their ticket only.
- Every required package (`expected_packages/<rel>.json`) is in the repositories of each target it applies to, and its newest build is at most `recency_days` older than the Jira due date. `watched` packages are checked only when a repository ships them.
- Only targets that receive a custom repository are checked. A client target without one is named in a warning.
- Deb targets (debian, ubuntu, raspios): presence only, no build time.

Expected file: `expected_packages/<rel>.json`, hand-maintained. `only` and `except` take family names (`sles12`, `sles15`, `sles16`, `slemicro5`, `slmicro6`, `el7`, `el8`, `el9`, `el10`, `deb`; `FAMILIES` in `bv_prepare.py`), globs or minion names. One `scope` per package (`client`, `server`, `proxy`). Known limit: `mgrctl` on the server and the container image packages are not checked.

## Unblock a blocked run

| Blocker | Cause | Action |
|---|---|---|
| `the ticket(s) look released, SLFO PullRequest N is gone from IBS` | The ticket is already released, its PR repositories are deleted | Use a live ticket. Nothing to fix in the code |
| `MI N has no repository` | The MI is not published yet on IBS | Wait for the build, or fix the MI row in the ticket, then rerun |
| `<pkg> missing on <target>` | The repository of that target lacks an expected package | Add the MI or build that ships it, or fix the expected file if the package is not expected there |
| `<pkg> newest build <date> on <target>` | Build older than due date minus `recency_days` | Rebuild or add a newer MI, or raise `recency_days` for this campaign |
| `no expected-package file` | `expected_packages/<rel>.json` is missing | Create it (copy the previous version) |
| `NOT READY` row | A deliverable of the ticket is not ready (the report names it; `gate-<rel>.json` lists it under `not_ready_rows` of the versions it blocks) | The owner of the row finishes it. If it never blocks BV, add its text to `non_blocking` |
| shared key differs between sles and micro | Two MIs give different repositories for one key | Fix the MI rows of the ticket |

After the fix, rerun the job. Nothing is cached between runs.

### The n8n start workflow cannot run it yet

The job runs `SUSE/susemanager-ci` only, and `master` does not have this code yet. The workflow sends only `jira_tickets` and `recency_days`.

1. Now: push the branch to `SUSE/susemanager-ci` and make the workflow also send `susemanager_ci_ref=<that branch>`.
2. Later: when the branch is merged into master, the default is right. Remove the parameter from the workflow.

## Tests

```bash
cd jenkins_pipelines/scripts && python3 -m unittest tests.test_bv_prepare   # 73 tests, ~60 s, fake Jira and IBS
```

Mock on the real ticket text (read-only snapshot of MSQA-1061/1062, fake IBS with fresh packages), four scenarios and a report:

```bash
python3 /home/claude/workspace/output/mock-bv-prepare/run_scenarios.py   # writes REPORT.md next to it
```

| Scenario | Expected |
|---|---|
| green | exit 0, both versions green |
| package missing (`--drop mgrctl`) | exit 10, `mgrctl` listed on every target |
| released ticket (`--gone 372`) | exit 10, both versions "look released" |
| `--gone 68` | exit 10, only 5.2 blocked (5.1 never uses the Packages PR 68) |
