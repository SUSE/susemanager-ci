#!/bin/sh
# Check the syntax of the pipelines of jenkins_pipelines, and of the shell of their sh steps, with the Groovy of Jenkins.
#
#   validate.sh               every pipeline and job definition of the repository
#   validate.sh --shell-dir DIR   the same, and the shell of every sh step is also written to DIR, for shellcheck
#                                 (shellcheck_report.py DIR)
#   validate.sh --self-test   the fixtures of tests/fixtures: the good one must pass, the bad ones must fail
#   validate.sh --helper-tests   the tests of jenkins_pipelines/environments/common/helpers (tests/helpers), no Jenkins
#
# Jenkins runs the pipelines with Groovy 2.4: the official image of that version is used, by its digest.
# DOCKER=podman VOLUME_OPTIONS=ro,Z can be set to run it with podman.
set -eu

IMAGE='docker.io/library/groovy:2.4-jre8@sha256:158582f1bcf84d6c96cad690240e6cbb2817fc79e8eae2e248f35b7329c4b2a7'
cd "$(dirname "$0")/../../.."
CHECK=.github/workflows/pipelines-validation/validate_groovy.groovy

# SHELL_DIR, when set, is the folder where the shell of the sh steps is written
check() {
    if [ -n "${SHELL_DIR:-}" ]; then
        "${DOCKER:-docker}" run --rm -v "$(pwd -P):/repo:${VOLUME_OPTIONS:-ro}" -v "$SHELL_DIR:/shell:rw${SHELL_OPTIONS:+,$SHELL_OPTIONS}" \
            -w /repo "$IMAGE" groovy "$CHECK" --shell-dir=/shell "$@"
    else
        "${DOCKER:-docker}" run --rm -v "$(pwd -P):/repo:${VOLUME_OPTIONS:-ro}" -w /repo "$IMAGE" groovy "$CHECK" "$@"
    fi
}

if [ "${1:-}" = "--shell-dir" ]; then
    # An absolute path without links: the container needs it, and it must be writable by it
    mkdir -p "$2"
    SHELL_DIR=$(cd "$2" && pwd -P)
    chmod 777 "$SHELL_DIR"
    rm -f "$SHELL_DIR"/*.sh "$SHELL_DIR/index.tsv"
    shift 2
fi

if [ "${1:-}" = "--helper-tests" ]; then
    tests=.github/workflows/pipelines-validation/tests/helpers
    exec "${DOCKER:-docker}" run --rm -v "$(pwd -P):/repo:${VOLUME_OPTIONS:-ro}" -w /repo "$IMAGE" \
        groovy -cp "$tests/fakes" "$tests/run_helper_tests.groovy"
fi

if [ "${1:-}" = "--self-test" ]; then
    fixtures=.github/workflows/pipelines-validation/tests/fixtures
    status=0
    check "$fixtures/good.groovy" || { echo "SELF-TEST FAILED: the good fixture was refused"; status=1; }
    for bad in "$fixtures"/bad_*.groovy; do
        if check "$bad" > /dev/null; then
            echo "SELF-TEST FAILED: $bad was accepted"
            status=1
        else
            echo "refused, as it must be: $bad"
        fi
    done
    # shellcheck has to refuse an error that Groovy and bash -n accept, and say nothing of the good fixture
    dump=$(mktemp -d)
    SHELL_DIR=$dump
    chmod 777 "$dump"
    check "$fixtures/good.groovy" "$fixtures/shellcheck_bad.groovy" > /dev/null
    for fixture in good shellcheck_bad; do
        mkdir "$dump/$fixture"
        grep "$fixture.groovy" "$dump/index.tsv" | cut -f1 | while read -r snippet; do mv "$dump/$snippet" "$dump/$fixture/"; done
        grep "$fixture.groovy" "$dump/index.tsv" > "$dump/$fixture/index.tsv" || true
    done
    python3 .github/workflows/pipelines-validation/shellcheck_report.py "$dump/good" > /dev/null \
        || { echo "SELF-TEST FAILED: shellcheck refused the good fixture"; status=1; }
    if python3 .github/workflows/pipelines-validation/shellcheck_report.py "$dump/shellcheck_bad" > /dev/null; then
        echo "SELF-TEST FAILED: shellcheck accepted shellcheck_bad.groovy"
        status=1
    else
        echo "refused by shellcheck, as it must be: $fixtures/shellcheck_bad.groovy"
    fi
    rm -rf "$dump"
    exit $status
fi

# The pipelines and the job definitions: the .groovy files and everything that is not documentation or data, not the scripts
# nor the data. The job definitions have dots in their names (manager-5.2-sles-qe-build-validation): a file without a dot is
# not the rule. The list of extensions is the same as in check_references.py.
files=$(find jenkins_pipelines -type f ! -path 'jenkins_pipelines/scripts/*' ! -path 'jenkins_pipelines/data/*' \
    ! -name '*.md' ! -name '*.sh' ! -name '*.json' ! -name '*.txt' ! -name '*.yml' ! -name '*.yaml' ! -name '*.py' | sort)
# shellcheck disable=SC2086
check $files
