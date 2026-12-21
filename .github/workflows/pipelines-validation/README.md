# Validation of the pipelines

Run by `.github/workflows/pipelines-validation.yml` for the pull requests that change `jenkins_pipelines/` or
`terracumber_config/`. Nothing needs Jenkins.

| Check | What it finds |
|---|---|
| `validate_groovy.groovy` | A syntax error in a pipeline or in a job definition (grammar and AST, with the Groovy 2.4 of Jenkins), and a syntax error in the shell of an `sh` step: the string is taken from the AST, the `${...}` are replaced by a word, and `bash -n` reads it. A missing quote or `fi` in one of the long one-line commands is found here, not in a night job. |
| `shellcheck_report.py` | shellcheck on the same shell (`validate.sh --shell-dir DIR` writes it). An error fails the check; a warning is an annotation on the line of the pipeline and does not fail: the pipelines have a few that were always there (`cd` without `|| exit`, which the `-e` of the `sh` step covers). `SC1090`/`SC1091` (files that cannot be followed from here) are off. |
| `tests/helpers/run_helper_tests.groovy` | What the helpers of `environments/common/helpers` (`stage-status`, `safe-step`, `scopes-to-tags`, `quiet-window`, `personal-profile`) and `environments/common/rke2/rke2.groovy` do, not only that they parse. They are loaded as they are, with the Jenkins steps they call (`sh`, `writeJSON`, `error`, `currentBuild`) as closures and `tests/helpers/fakes/` for `FlowInterruptedException` and `Utils`. A helper that changes its answer, or a tfvars file that `personal-profile` points to and that is gone, fails here. |
| `check_references.py` | A file that is `load`ed and does not exist, a path of `susemanager-ci/...` (`tf_file`, `deployment_tfvars`...) that does not exist (case included), a json file that is not valid. |

The job definitions and the pipelines are the files `*.groovy` and every file of `jenkins_pipelines/` that is not documentation or data (`.md`, `.sh`, `.json`, `.txt`, `.yml`, `.yaml`, `.py`): the job definitions have dots in their names (`manager-5.2-sles-qe-build-validation`), so "no extension" is not the rule. `scripts/` and `data/` are left out.

## Run it

```
.github/workflows/pipelines-validation/validate.sh --shell-dir /tmp/shell && python3 .github/workflows/pipelines-validation/shellcheck_report.py /tmp/shell   # shellcheck too
.github/workflows/pipelines-validation/validate.sh               # needs docker (DOCKER=podman VOLUME_OPTIONS=ro,Z SHELL_OPTIONS=Z for podman)
.github/workflows/pipelines-validation/validate.sh --self-test   # the check must refuse the bad fixtures
.github/workflows/pipelines-validation/validate.sh --helper-tests   # the tests of the helpers (with docker)
groovy -cp .github/workflows/pipelines-validation/tests/helpers/fakes .github/workflows/pipelines-validation/tests/helpers/run_helper_tests.groovy   # the same, with a local Groovy 2.4
python3 .github/workflows/pipelines-validation/check_references.py
python3 -m unittest discover -s .github/workflows/pipelines-validation/tests
```

## Known problems

`known_problems.txt` has the problems that were already there when the check was added: they do not fail, a new one does.
The check says when a line can be deleted because its problem is fixed.

## What it does not do

It cannot know whether a parameter that a shared pipeline reads (`params.name`) is defined by every job that loads it:
the pipelines read optional parameters with `?:` or `if (params.name)`, so such a check would only produce noise. It does
not run the pipelines either: a name that is wrong inside a step (`env.X`, a method of a plugin) is found by a run.
