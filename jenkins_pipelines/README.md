# jenkins_pipelines

This directory contains the Jenkins pipeline definitions used to deploy and test SUSE Multi-Linux Manager and Uyuni environments.

## Contents

- [environments](environments/): Job definitions for all testsuite including CI, Build Validation, personal, and reference environment pipelines
- [manager_prs](manager_prs/): Manager PR checks
- [uyuni_prs](uyuni_prs/): Uyuni PR checks
- [scripts](scripts/): Helper scripts used by the pipelines

## Directory structure

```
jenkins_pipelines/
├── data/                        # Non MU channels tasks description
├── environments/
│   ├── build-validation/        # One job file per BV environment (parameter files)
│   ├── ci/                      # One job file per nightly CI environment (5.1, 5.2, Head, Uyuni), run by pipeline-ci.groovy
│   ├── common/                  # Shared Groovy pipeline logic
│   ├── personal/                # Personal pipeline job definitions
│   ├── reference/               # Reference environment job files
│   ├── salt-shaker/             # One job file per Salt-shaker job (parameter files)
│   ├── sle-maintenance-update/  # One job file per SLE Maintenance environment (parameter files)
│   └── manager* | uyuni*        # One job file per other environment (parameter files) mainly CIs
├── manager_prs/                 # Manager automated tests on PRs
├── scripts/
│   ├── edit_bci_project/        # Edit BCI project to build container images (SLE MI BCI 5.1 and 5.2 pipeline)
│   ├── json_generator/          # JSON generation scripts
│   ├── test_review_summary/     # Test review summary script
│   ├── tests/                   # Unit tests for the scripts
│   └── tf_vars_generator/
│       └── prepare_tfvars.py    # tfvars assembly script (see below)
└── uyuni_prs/                   # Uyuni automated tests on PRs
```

### `environments/build-validation/`

Each file in this directory is a **job definition** for one BV environment (e.g. `manager-5.2-sles-qe-build-validation`). These files are thin wrappers: they define the job-specific parameters and delegate all pipeline logic to the shared `common/pipeline-build-validation.groovy`.

### `environments/ci/`

Nightly CI jobs (`manager-5.1-dev-acceptance-tests`, `manager-5.2-dev-acceptance-tests-podman`, `manager-Head-dev-acceptance-tests-podman`, `uyuni-master-dev-acceptance-tests-podman`). Thin wrappers that set `mutableParams.deployment_tfvars` and `nightly = true`, then delegate to `common/pipeline-ci.groovy`. They deploy with the generic `templates/build-validation-single-provider.tf` and a static tfvars file from `terracumber_config/tf_files/tfvars/ci/` (one per job, e.g. `mlm51_ci_prg.tfvars`), cleaned to the `minions_to_run` selection. The 5.1 PRG, 5.2, Head and Uyuni environments include a peripheral server (`server2_containerized`, `prh1`) for the hub stage (`must_run_hub`). The 5.1 SLC (`-BACKUP`) environment has none, so its `must_run_hub` defaults to `false`; keep it off unless a peripheral is added to `mlm51_ci_slc.tfvars` (with its DHCP/DNS entries).

The `*-acceptance-tests-RKE2` jobs (in `environments/ci/<job>`; the Jenkins `flowDefinition` script path must point there) run the same pipeline with `runtime = "rke2"` on `server_containerized`/`proxy_containerized` in their `*_rke2_ci_prg.tfvars` (plus `helm_chart_url`, `helm_chart_name`, `container_registry`); `pipeline-ci.groovy` adds the Install RKE2/Server/Proxy stages for job names ending in `-RKE2`. `must_run_hub` is off by default there: add a `server2_containerized` with `runtime = "rke2"` (and its DHCP/DNS entries) to enable it.

To add or change a CI environment: edit its tfvars (MACs must match the DHCP/DNS entries in the `infrastructure` repo), and keep the job file under `ci/`. Jenkins job paths (`flowDefinition`) live in `jenkins-container/jobs-*.json`.

### `environments/common/`

Contains the shared Groovy pipeline scripts reused across multiple jobs:

| File                                       | Purpose                              |
|--------------------------------------------|--------------------------------------|
| `pipeline-build-validation.groovy`         | Standard BV pipeline (deploy + test) |
| `pipeline-build-validation-cloud.groovy`   | BV pipeline for AWS and Azure deployments (`cloud` parameter) |
| `pipeline-build-validation-aws-mirror.groovy` | Shared AWS infrastructure (VPC, bastion, private mirror) for the AWS BV pipelines |
| `pipeline-build-validation-cleanup.groovy` | Standalone cleanup pipeline for BV   |
| `pipeline-personal.groovy`                 | Personal CI pipeline                 |
| `pipeline-ci.groovy`                       | CI pipeline (tfvars deployment, core, secondary, hub) used by `environments/ci/` and `reference/` |
| `pipeline.groovy`                          | Legacy testsuite pipeline (remaining CI jobs) |
| `pipeline-salt-shaker.groovy`              | Salt-shaker pipeline                 |

## Build Validation pipeline

### How it works

The BV pipeline assembles a `terraform.tfvars` file at runtime by merging several sources, then passes it to terracumber for deployment. The assembly is handled by `prepare_tfvars.py` (see [tfvars generator](#tfvars-generator) below).

The pipeline supports two deployment modes, selected by which parameter is provided:

**Standard BV** (`deployment_tfvars` parameter): loads a static per-environment tfvars file from `terracumber_config/tf_files/tfvars/build-validation/`, optionally strips minions not listed in `minions_to_run`, then merges location variables and injects dynamic values from Jenkins.

**Personal BV** (`environment` parameter) — *work in progress*: a minimalist sandbox (controller, server, proxy, and up to 7 minions) that lets a developer test a specific submission or minion change in isolation, without impacting shared BV environments. Unlike *Sandbox BV* (which is used for BV pipeline development), Personal BV is intended for testing submission content. Personal BV reuses the same hardware as Personal CI; the two are **mutually exclusive** — only one can be deployed at a time on the same hardware.

### Key parameters

| Parameter | Description |
|---|---|
| `deployment_tfvars` | Path to the static `.tfvars` file for the environment (standard BV) |
| `minions_to_run` | Space-separated list of resource keys to keep; all others are stripped from the tfvars |
| `environment` | Personal environment identifier (personal BV, mutually exclusive with `deployment_tfvars`) |
| `sumaform_gitrepo` / `sumaform_ref` | Sumaform repository and branch to clone |
| `must_deploy` | Whether to run the deploy stage |
| `use_previous_terraform_state` | Restore Terraform state from the previous build's artifacts |
| `custom_repositories` | JSON string with additional package repositories to inject |
| `mi_ids` | Maintenance Incident IDs; triggers JSON generation for MI testing |
| `server_container_registry` / `proxy_container_registry` | Container image sources injected into tfvars |
| `cucumber_gitrepo` / `cucumber_ref` | Cucumber testsuite repository and branch |

### tfvars generator

`scripts/tf_vars_generator/prepare_tfvars.py` assembles the final `terraform.tfvars` consumed by terracumber. It is called during the Deploy stage before `tofu apply`.

**What it does:**

- Merges the static per-environment tfvars file with `tfvars/location.tfvars` (site-specific network settings)
- Injects dynamic values from Jenkins at runtime (container repositories, image tags, Cucumber branch, product version, etc.) via `--inject KEY=VALUE` flags
- Injects the custom repositories via `---custom-repositories-json` flag, will be used for server and proxy
- In standard BV mode: strips minions not present in `minions_to_run` via `--clean --keep-resources` to allow partial deployments without editing the tfvars file
- In personal BV mode: constructs a minimalist configuration from a personal environment reference, selecting only the minions the user wants to test against (*work in progress*)

**Invocation in the pipeline (standard BV, simplified):**

```bash
python3 scripts/tf_vars_generator/prepare_tfvars.py \
  --output terraform.tfvars \
  --inject SERVER_CONTAINER_REGISTRY=<value> \
  --inject CUCUMBER_BRANCH=<value> \
  --merge-files deployment.tfvars location.tfvars \
  --clean --keep-resources sles15sp7_minion rocky8_minion ...
```

The output file is then passed to terracumber via `--tf_configuration_files`.

For the full picture of how the tfvars files are structured and how they map to the sumaform `test_environment` module, see [terracumber_config/README.md](../terracumber_config/README.md).
