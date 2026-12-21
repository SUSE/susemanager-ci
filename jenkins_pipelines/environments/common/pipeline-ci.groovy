import org.jenkinsci.plugins.pipeline.modeldefinition.Utils

// Standalone CI pipeline: clone -> deploy (BV mechanism) -> CI rake states ->
// hub_testing -> results. Self-contained on purpose: a load-ed Groovy script
// cannot see helpers defined in the caller, and the spec accepts duplication
// over sharing so BV/CI stay independent.
def run(params) {
    if (load('jenkins_pipelines/environments/common/helpers/quiet-window.groovy').skipIfQuiet()) { return }
    def safe = load('jenkins_pipelines/environments/common/helpers/safe-step.groovy')
    def st = load('jenkins_pipelines/environments/common/helpers/stage-status.groovy')
    def scopes = load('jenkins_pipelines/environments/common/helpers/scopes-to-tags.groovy')
    def rke2 = load('jenkins_pipelines/environments/common/rke2/rke2.groovy')
    ansiColor('xterm') {
        timestamps {
            // RKE2 jobs (name ending in -RKE2) get their own defaults and stages from rke2/rke2.groovy
            def isRke2 = rke2.isRke2Job(env.JOB_BASE_NAME, params.runtime)
            def rke2Defaults = isRke2 ? rke2.defaults() : [:]
            // Capybara configuration
            def capybara_timeout = params.capybara_timeout == null ? (rke2Defaults.capybara_timeout ?: 60) : params.capybara_timeout
            def default_timeout = params.default_timeout == null ? (rke2Defaults.default_timeout ?: 500) : params.default_timeout

            env.resultdir = "${WORKSPACE}/results"
            env.resultdirbuild = "${resultdir}/${BUILD_NUMBER}"
            GString localSumaformDirPath = "${resultdir}/sumaform/"
            // The junit plugin doesn't affect full paths
            GString junit_resultdir = "results/${BUILD_NUMBER}/results_junit"
            GString tfvarsPrepareScript = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/tf_vars_generator/prepare_tfvars.py"
            String tfVariablesFile = 'susemanager-ci/terracumber_config/tf_files/variables/build-validation-variables.tf'

            env.exports = "export BUILD_NUMBER=${BUILD_NUMBER}; export CAPYBARA_TIMEOUT=${capybara_timeout}; export DEFAULT_TIMEOUT=${default_timeout}; export CUCUMBER_PUBLISH_QUIET=true;"

            def deployed = false
            // Null-safe stage gates (default on) so callers can skip stages —
            // e.g. must_run_secondary=false + must_run_hub=true runs hub alone.
            def runCore = params.must_run_core == null ? true : params.must_run_core
            def runSecondary = params.must_run_secondary == null ? true : params.must_run_secondary
            def runHub = params.must_run_hub == null ? true : params.must_run_hub
            // mode 'reference': plain reference environment (@reference scenarios, sanity check still runs),
            // plus functional_scopes narrowing the Hub Testing stage.
            def isReference = params.mode == 'reference'
            // REFERENCE_ENV enables the @reference scenarios of the testsuite (Rocky 10 and Ubuntu 24.04 sync).
            if (isReference) {
                env.exports = "${env.exports} export REFERENCE_ENV=true;"
            }
            def product_version = params.product_version ?: ''
            def json_generator_version = params.json_generator_version ?: ''

            // Nightly extras ported from pipeline.groovy: product changes, sanity check, flaky-test tagging,
            // mirror sync and RRTG ingest. Opt-in: only jobs that set params.nightly get them.
            def isNightly = params.nightly == true
            def showProductChanges = isNightly && params.show_product_changes
            def previous_commit = null
            def product_commit = null
            def runtime = isRke2 ? 'rke2' : 'podman'
            def mirror_scope = isNightly ? env.JOB_BASE_NAME.split('-acceptance-tests')[0].replaceAll("-dev", "") : null
            def ci_label_map = [
                    '5.1'  : '5.1_ci',
                    '5.2'  : "5.2_${runtime}_ci",
                    'Head' : "head_${runtime}_ci",
                    'uyuni': "uyuni_${runtime}_ci"
            ]
            def ci_label = isNightly ? (ci_label_map.find { k, v -> env.JOB_BASE_NAME.contains(k) }?.value ?: '') : ''
            def rrtg_version = isNightly ? env.JOB_BASE_NAME.find(/5\.1|5\.2|Head/)?.toLowerCase() : null
            // 5.2 and head are reported per deployment flavour (podman / rke2)
            if (rrtg_version in ['5.2', 'head']) {
                rrtg_version += isRke2 ? '-rke2' : '-podman'
            }
            if (isNightly && !rrtg_version && env.JOB_BASE_NAME in ['uyuni-master-dev-acceptance-tests-podman', 'uyuni-master-dev-acceptance-tests-RKE2']) {
                rrtg_version = "uyuni-${runtime}"
            }
            if (showProductChanges) {
                // Retrieve the hash commit of the last product built in OBS/IBS and previous job
                def prefix = env.JOB_BASE_NAME.split('-acceptance-tests')[0]
                if (prefix == "uyuni-master-dev") {
                    prefix = "manager-Head-dev"
                }
                // The 2obs jobs are releng, not dev
                prefix = prefix.replaceAll("-dev", "-releng")
                def request = httpRequest ignoreSslErrors: true, url: "https://ci.suse.de/job/${prefix}-2obs/lastBuild/api/json"
                def requestJson = readJSON text: request.getContent()
                product_commit = "${requestJson.actions.lastBuiltRevision.SHA1}"
                product_commit = product_commit.substring(product_commit.indexOf('[') + 1, product_commit.indexOf(']'))
                print "Current product commit: ${product_commit}"
                // Walk back past builds without a "[commit]" description (e.g. quiet-window skips)
                def previousBuild = currentBuild.getPreviousBuild()
                def hasCommit = { String d -> d != null && d.indexOf('[') >= 0 && d.indexOf(']') > d.indexOf('[') }
                while (previousBuild != null && !hasCommit(previousBuild.description)) {
                    previousBuild = previousBuild.getPreviousBuild()
                }
                if (previousBuild == null) {
                    previous_commit = product_commit
                } else {
                    def desc = previousBuild.description
                    previous_commit = desc.substring(desc.indexOf('[') + 1, desc.indexOf(']'))
                }
                print "Previous product commit: ${previous_commit}"
            }

            def credInit = 'set +x; credFile=$(mktemp); echo "$SECRET_CONTENT" > "${credFile}"; chmod 600 "${credFile}"; . "${credFile}"; rm -f "${credFile}"; set -x'
            def withCreds = { Closure body ->
                withCredentials([string(credentialsId: 'sumaform-secrets', variable: 'SECRET_CONTENT')]) { body() }
            }

            // Shared by every job using this pipeline
            def deployParallelism = 10
            def tfFile = 'susemanager-ci/terracumber_config/tf_files/templates/build-validation-single-provider.tf'
            def sumaformBackend = 'libvirt'
            def terraformBin = '/usr/bin/tofu'
            def terraformPlugins = '/usr/bin'
            env.common_params = "--outputdir ${resultdir} --tf ${tfFile} --gitfolder ${resultdir}/sumaform --tf_variables_description_file=${tfVariablesFile} --terraform-bin ${terraformBin} --parallelism ${deployParallelism}"

            // Inactivity timeout: kills a cucumber run that has stopped producing output entirely.
            def rawIdleTimeout = params.cucumber_idle_timeout?.toString()?.trim()
            def cucumberIdleTimeoutMinutes = rawIdleTimeout?.isInteger() && rawIdleTimeout.toInteger() > 0 ? rawIdleTimeout.toInteger() : (rke2Defaults.idle_timeout_minutes ?: 60)
            def withIdleTimeout = { Closure body ->
                timeout(activity: true, time: cucumberIdleTimeoutMinutes, unit: 'MINUTES') { body() }
            }

            // Build a terracumber cucumber invocation for a rake target.
            // prefix carries per-run env exports (e.g. TAGS) that must precede the cd.
            // Note: Jenkins CPS-transforms this closure, which does not honor Groovy
            // default parameter values — a missing prefix arrives as null, not ''.
            def cucumberCmd = { String rake_target, String prefix = null ->
                def safePrefix = prefix ?: ''
                "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd '${safePrefix}cd /root/spacewalk/testsuite; ${env.exports} rake ${rake_target}'"
            }

            // One short rake call per family (run_sets/secondary_{seq,par}_<family>.yml), in run order.
            // Parallel families run concurrently: each parallel_cucumber uses the Capybara ports
            // 8888+offset+N (N < 6), so every family gets its own CAPYBARA_PORT_OFFSET.
            def sequentialFamilies = ['server', 'clients', 'onboarding', 'salt', 'actions', 'proxy',
                                      'misc', 'cobbler', 'shared_state', 'diskcheck']
            def parallelFamilies = ['server', 'clients']

            // What the pipeline plans to run, in order, for the QE hub: a stage that is cut by a timeout or never
            // starts leaves no cucumber report, and only this file says why (see helpers/stage-status.groovy).
            // The keys are the stage names: runRake and the core stages record under STAGE_NAME.
            def plannedStages = ['Sanity Check': 'cucumber:sanity_check', 'Core - Setup': 'cucumber:core, cucumber:reposync']
            if (!isRke2) {
                plannedStages['Core - Proxy'] = 'cucumber:proxy'
            }
            plannedStages['Core - Initialize clients'] = 'parallel:init_clients'
            if (!isReference) {
                sequentialFamilies.each { plannedStages["Sequential - ${it}".toString()] = "cucumber:secondary_seq_${it}".toString() }
                parallelFamilies.each { plannedStages["Parallel - ${it}".toString()] = "cucumber:secondary_par_${it}".toString() }
            }
            plannedStages['Hub Testing'] = 'cucumber:hub_server_to_server'
            if (!isReference) {
                plannedStages['Secondary - Finalize'] = 'cucumber:secondary_finishing'
            }

            try {
                // First statement of the try: an interruption of the first write still runs the finally
                st.plan("${resultdirbuild}/stage_status.json".toString(), plannedStages)
                stage('Clone terracumber, susemanager-ci') {
                    if (showProductChanges) {
                        // Rename build using product commit hash; the next build reads it back as previous_commit
                        currentBuild.description = product_commit ? "[${product_commit}]" : "[${tfFile}]"
                    }
                    sh "mkdir -p ${resultdir}"
                    git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                    dir("susemanager-ci") {
                        checkout scm
                    }
                    // Run minima sync on the mirror of the deployment: LOCATION comes from the deployment tfvars,
                    // the mirror host from location.tfvars (not from the Jenkins host, which may differ).
                    if (mirror_scope != null) {
                        def location = sh(script: "grep -oP '^LOCATION\\s*=\\s*\"\\K[^\"]+' ${params.deployment_tfvars}", returnStdout: true).trim()
                        def mirror = sh(script: "sed -n '/^  ${location} = {/,/}/p' susemanager-ci/terracumber_config/tf_files/tfvars/location.tfvars | grep -oP 'mirror\\s*=\\s*\"\\K[^\"]+'", returnStdout: true).trim()
                        sh "ssh root@${mirror} -t \"test -x /usr/local/bin/minima-${mirror_scope}.sh && /usr/local/bin/minima-${mirror_scope}.sh || echo 'no mirror script for this scope'\""
                    }
                }

                stage('Deploy') {

                    if (params.must_deploy) {
                        // Jenkins hands out a "@N" copy of the workspace when the base one is still leased, i.e. the
                        // previous run is not fully finished. The copy has no Terraform state, so Deploy would plan a
                        // full create against infrastructure that already exists. Stop before touching libvirt.
                        if (env.WORKSPACE ==~ /.*@\d+$/) {
                            error("Workspace ${env.WORKSPACE} is a Jenkins copy (@N): the previous build still holds the base workspace and the Terraform state is not here. Wait for it to finish, then re-run.")
                        }
                        withCreds {
                            // Clone sumaform
                            sh """
                            #!/bin/bash
                            set -e -o pipefail
                            ${credInit}
                            ./terracumber-cli ${common_params} --gitrepo ${params.sumaform_gitrepo} --gitref ${params.sumaform_ref} --runstep gitsync
                        """

                            // custom_repositories.json from parameter (self-skips when unset)
                            if (params.custom_repositories?.trim()) {
                                writeFile file: 'custom_repositories.json', text: params.custom_repositories, encoding: "UTF-8"
                            }
                            // custom_repositories.json from MI Identifiers (self-skips when unset)
                            if (params.mi_ids?.trim()) {
                                if (!json_generator_version) {
                                    error("json_generator_version is not set for this environment, cannot generate custom_repositories.json from mi_ids")
                                }
                                node('manager-jenkins-node') {
                                    checkout scm
                                    def res_python_script_ = sh(script: "python3 jenkins_pipelines/scripts/json_generator/maintenance_json_generator.py --version ${json_generator_version} --mi_ids ${params.mi_ids}", returnStatus: true)
                                    echo "CI JSON script return code:\n ${res_python_script_}"
                                    if (res_python_script_ != 0) {
                                        error("MI IDs (${params.mi_ids}) passed by parameter are wrong (or already released)")
                                    }
                                    stash name: 'custom_repos_json', includes: 'custom_repositories.json'
                                }
                                unstash 'custom_repos_json'
                            }

                            def locationFile ="susemanager-ci/terracumber_config/tf_files/tfvars/location.tfvars"
                            def outputFile = "${localSumaformDirPath}terraform.tfvars"

                            def s390LocalUser
                            if (env.JENKINS_URL?.contains('jenkins.mgr.suse.de'))
                                s390LocalUser = 'jenkins@jenkins-node.mgr.suse.de'
                            else if (env.JENKINS_URL?.contains('jenkins.mgr.slc1.suse.org'))
                                s390LocalUser = 'jenkins@jenkins-node.mgr.slc1.suse.org'
                            else
                                s390LocalUser = 'jenkins@jenkins-worker.mgr.suse.de'
                            def commonArgs = " --output \"${outputFile}\""
                            // Empty means the nightly defaults of the product version: only an override is injected
                            if (params.container_registry) {
                                commonArgs += " --inject SERVER_CONTAINER_REGISTRY=${params.container_registry}"
                                commonArgs += " --inject PROXY_CONTAINER_REGISTRY=${params.container_registry}"
                            }
                            commonArgs += " --inject CUCUMBER_GITREPO=${params.cucumber_gitrepo}"
                            commonArgs += " --inject CUCUMBER_BRANCH=${params.cucumber_ref}"
                            commonArgs += " --inject HYPERVISOR_PRIVATE_SSH_KEY_PATH=\"/home/jenkins/.ssh/id_ed25519.worker\""
                            commonArgs += " --inject CONTROLLER_PUBLIC_SSH_KEY_PATH=\"/home/jenkins/.ssh/id_ed25519.pub.controller\""
                            commonArgs += " --inject S390_LOCAL_USER=\"${s390LocalUser}\""
                            if (product_version) {
                                commonArgs += " --inject PRODUCT_VERSION=${product_version}"
                            }
                            if (params.base_os) {
                                commonArgs += " --inject BASE_OS=${params.base_os}"
                            }
                            if (fileExists('custom_repositories.json')) {
                                commonArgs += " --custom-repositories-json ${WORKSPACE}/custom_repositories.json"
                            }

                            // CI deploys from a static tfvars file, cleaned to the minions_to_run list.
                            def scenarioArgs = ""
                            if (params.get('deployment_tfvars')) {
                                def minionsToKeep = params.minions_to_run.split(/,\s*/).join(' ')
                                // Personal jobs: an overlay (MACs, hypervisor) deep-merged over the version tfvars
                                def overlay = params.overlay_tfvars ? " \"${params.overlay_tfvars}\"" : ""
                                scenarioArgs += " --merge-files \"${params.deployment_tfvars}\"${overlay} \"${locationFile}\"${overlay ? ' --deep-merge' : ''}"
                                scenarioArgs += " --clean --keep-resources ${minionsToKeep}"
                            } else {
                                error "No deployment_tfvars specified"
                            }

                            // Generate the tfvars
                            sh "python3 ${tfvarsPrepareScript} ${commonArgs} ${scenarioArgs}"

                            // Deploy the environment. mode='ci' drops --custom-repositories.
                            sh """
                            #!/bin/bash
                            set -e -o pipefail
                            ${credInit}
                            export TERRAFORM=${terraformBin}
                            export TERRAFORM_PLUGINS=${terraformPlugins}

                        ./terracumber-cli ${common_params} \
                            --logfile ${resultdirbuild}/sumaform.log --timings-file ${resultdirbuild}/sumaform-timings.jsonl --graph-file ${resultdirbuild}/sumaform-graph.dot.gz \
                            --init \
                            --taint '.*(domain|combustion_disk|cloudinit_disk|ignition_disk|main_disk|data_disk|database_disk|standalone_provisioning|server_extra_nfs_mounts).*' \
                            ${(!params.mode || params.mode == 'BV') ? "--custom-repositories ${WORKSPACE}/custom_repositories.json" : ''} \
                            --sumaform-backend ${sumaformBackend} \
                            --skip-variables-check \
                            --tf_configuration_files "${outputFile}" \
                            --runstep provision
                    """
                            deployed = true
                            if (isNightly) {
                                // Collect and tag flaky tests from the GitHub Board (non-fatal)
                                def rakeTarget = ci_label ? "utils:collect_and_tag_flaky_tests[${ci_label}]" : "utils:collect_and_tag_flaky_tests"
                                sh script: cucumberCmd(rakeTarget), returnStatus: true
                            }
                        }
                    } else {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                // RKE2 only: install RKE2, the server and the proxy. Other jobs leave these stages out instead of showing them skipped.
                if (isRke2) {
                    rke2.installStages(params.must_deploy, cucumberCmd, withIdleTimeout)
                }

                // Reference jobs never show product changes: leave the stage out instead of showing it skipped.
                if (!isReference) {
                    stage('Product changes') {
                        if (showProductChanges) {
                            // Comparison between the previous and the current git revision of the spacewalk (or uyuni)
                            // repository pushed in IBS (or OBS), run on the controller.
                            sh script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/; git --no-pager log --pretty=format:\"%h %<(16,trunc)%cn  %s  %d\" ${previous_commit}..${product_commit}'", returnStatus: true
                        } else {
                            Utils.markStageSkippedForConditional(STAGE_NAME)
                        }
                    }
                }

                stage('Sanity Check') {
                    st.run(STAGE_NAME) {
                        withIdleTimeout {
                            sh cucumberCmd('cucumber:sanity_check')

                        }
                    }
                }

                // --- CI rake states (copied from pipeline.groovy) ---
                stage('Core - Setup') {
                    if (runCore) {
                        st.run(STAGE_NAME) {
                            withIdleTimeout {
                                sh cucumberCmd('cucumber:core')
                                sh cucumberCmd('cucumber:reposync')
                            }
                        }
                    } else {
                        st.skip(STAGE_NAME, 'must_run_core=false')
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                // RKE2 installs and checks the proxy in 'Install Proxy on RKE2': leave this podman proxy stage out.
                if (!isRke2) {
                    stage('Core - Proxy') {
                        if (runCore) {
                            st.run(STAGE_NAME) {
                                withIdleTimeout {
                                    sh cucumberCmd('cucumber:proxy')
                                }
                            }
                        } else {
                            st.skip(STAGE_NAME, 'must_run_core=false')
                            Utils.markStageSkippedForConditional(STAGE_NAME)
                        }
                    }
                }
                stage('Core - Initialize clients') {
                    if (runCore) {
                        st.run(STAGE_NAME) {
                            withIdleTimeout {
                                sh cucumberCmd('parallel:init_clients')
                            }
                        }
                    } else {
                        st.skip(STAGE_NAME, 'must_run_core=false')
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Secondary') {
                    def tags_list = runSecondary ? scopes.toTags(params.functional_scopes, true) : ''
                    // A failing sub-stage marks itself and the build FAILURE but the next one still runs,
                    // so a secondary failure no longer skips hub testing or the finalize step.
                    def runRake = { String task, boolean enabled, String tags = '' ->
                        if (enabled) {
                            // catchInterruptions: false so an abort or idle timeout still exits the stage
                            catchError(buildResult: 'FAILURE', stageResult: 'FAILURE', catchInterruptions: false) {
                                st.run(STAGE_NAME) {
                                    withIdleTimeout { sh cucumberCmd(task, tags) }
                                }
                            }
                        } else {
                            st.skip(STAGE_NAME, 'disabled by the must_run_* parameters')
                            Utils.markStageSkippedForConditional(STAGE_NAME)
                        }
                    }
                    // Reference jobs run no secondary tests: leave these stages out instead of showing them skipped.
                    if (!isReference) {
                        stage('Secondary - Sequential') {
                            sequentialFamilies.each { family ->
                                stage("Sequential - ${family}") {
                                    runRake("cucumber:secondary_seq_${family}", runSecondary, tags_list)
                                }
                            }
                        }
                        stage('Secondary - Parallel') {
                            def branches = [:]
                            for (int i = 0; i < parallelFamilies.size(); i++) {
                                def family = parallelFamilies[i]
                                def portOffset = i * 10
                                branches["Parallel - ${family}"] = {
                                    stage("Parallel - ${family}") {
                                        // The offset travels in the rake prefix: the command runs on the controller.
                                        runRake("cucumber:secondary_par_${family}", runSecondary,
                                                "export CAPYBARA_PORT_OFFSET=${portOffset}; ${tags_list}")
                                    }
                                }
                            }
                            parallel branches
                        }
                    }
                    stage('Hub Testing') {
                        // Other jobs run the whole hub set; only the reference job narrows it by scope.
                        // Its functional_scopes is a plain string, so it is valid on cron builds too.
                        def hubTags = isReference ? scopes.toTags(params.functional_scopes, false) : ''
                        runRake('cucumber:hub_server_to_server', runHub, hubTags)
                    }
                    if (!isReference) {
                        stage('Secondary - Finalize') {
                            runRake("cucumber:secondary_finishing", runSecondary, tags_list)
                        }
                    }
                }
            }
            finally {
                // Before anything else: records the stages that never started or were cut, and writes the file that
                // the hub reads (abort-safe: a failure here must not skip the results)
                safe.run('stage-status') { st.settle() }
                stage('Save TF state') {
                    safe.run('deploy-report') { sh "test -f ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py && python3 ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py --folder ${env.WORKSPACE}/results/${env.BUILD_NUMBER} --parallelism ${deployParallelism} || true" }
                    safe.run('save-tfstate') { archiveArtifacts artifacts: "results/sumaform/terraform.tfstate, results/sumaform/.terraform/**/*, results/${env.BUILD_NUMBER}/*-timings.jsonl, results/${env.BUILD_NUMBER}/*-deploy-report.txt, results/${env.BUILD_NUMBER}/*-graph.dot.gz", allowEmptyArchive: true }
                }

                stage('Get results') {
                    def result_error = 0
                    try {
                        if (deployed || !params.must_deploy) {
                            // safe.run keeps an abort from escaping the finally block (ABORTED is recorded)
                            if (!safe.run('finishing') { sh cucumberCmd('cucumber:finishing') }) { result_error = 1 }
                            if (!safe.run('generate_test_report') { sh cucumberCmd('utils:generate_test_report') }) { result_error = 1 }
                            safe.run('getresults') { sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep getresults" }
                            safe.run('publishHTML') {
                                publishHTML(target: [
                                        allowMissing         : true,
                                        alwaysLinkToLastBuild: false,
                                        keepAll              : true,
                                        reportDir            : "${resultdirbuild}/results/cucumber_report/",
                                        reportFiles          : 'index.html',
                                        reportName           : "TestSuite Report"]
                                )
                            }
                            catchError(buildResult: 'FAILURE', stageResult: 'SUCCESS') {
                                junit allowEmptyResults: true,
                                        testResults: "${junit_resultdir}/*.xml",
                                        skipPublishingChecks: true
                            }
                        }
                        // Send email. The mail step does not read the deployment tfvars: it uses the variable defaults of
                        // the BV variables file ("Set in TFVARS", galaxy-noise@), so everything is passed as TF_VAR_* overrides.
                        // Nightly jobs take MAIL_SUBJECT* from their deployment tfvars (status and counts are filled in by
                        // terracumber) and mail galaxy-ci@, as pipeline.groovy does. Other jobs get generic subjects.
                        if (!safe.run('mail') {
                            def mailEnv = ["TF_VAR_URL_PREFIX=${env.JOB_URL.replaceAll('/+$', '')}"]
                            if (isNightly) {
                                def tfvarsValue = { String key ->
                                    sh(script: "grep -oP '^${key}\\s*=\\s*\"\\K[^\"]+' ${params.deployment_tfvars}", returnStdout: true).trim()
                                }
                                mailEnv += ['TF_VAR_MAIL_FROM=jenkins@suse.de', 'TF_VAR_MAIL_TO=galaxy-ci@suse.de']
                                mailEnv += ['TF_VAR_MAIL_SUBJECT=' + tfvarsValue('MAIL_SUBJECT'),
                                            'TF_VAR_MAIL_SUBJECT_ENV_FAIL=' + tfvarsValue('MAIL_SUBJECT_ENV_FAIL')]
                            } else {
                                mailEnv += ["TF_VAR_MAIL_SUBJECT=CI ${product_version} #${BUILD_NUMBER}",
                                            "TF_VAR_MAIL_SUBJECT_ENV_FAIL=CI ${product_version} #${BUILD_NUMBER}: environment failed"]
                            }
                            // the mail templates append /<BUILD_NUMBER>, so the job URL must not end with a slash
                            withEnv(mailEnv) {
                                sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/mail.log --runstep mail"
                            }
                        }) { result_error = 1 }

                        if (rrtg_version) {
                            safe.run('rrtg-ingest') {
                                withCreds {
                                    sh """
                                  #!/bin/bash
                                  ${credInit}
                                  set +x  # credInit re-enables tracing, which would print RRTG_USER:RRTG_PASS below
                                  curl -sf -k -X POST \\
                                    "https://su-agent.qe-hub.mgr.suse.de/api/rrtg/ingest/${rrtg_version}?build=${env.BUILD_NUMBER}" \\
                                    -u "\${RRTG_USER}:\${RRTG_PASS}" \\
                                    -H "Content-Type: application/json" \\
                                  || echo "RRTG ingest failed (non-fatal)"
                                """
                                }
                            }
                        }
                        sh "exit ${result_error}"
                    } finally {
                        // Clean up old results — in finally so it runs even when getresults/mail fail
                        safe.run('clean-old-results') { sh "./clean-old-results -r ${resultdir}" }
                    }
                }
            }
        }
    }
}

return this
