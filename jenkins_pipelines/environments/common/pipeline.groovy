def run(params) {
    if (load('jenkins_pipelines/environments/common/helpers/quiet-window.groovy').skipIfQuiet()) { return }
    def safe = load('jenkins_pipelines/environments/common/helpers/safe-step.groovy')
    ansiColor('xterm') {
        timestamps {
            // Null-safe defaults for optional stage-control parameters (backward compat with env files that don't declare them)
            def runDeploy = params.run_deployment == null ? true : params.run_deployment
            def runCore = params.run_core == null ? true : params.run_core
            def runSecondary = params.run_secondary == null ? true : params.run_secondary

            // Init path env variables
            GString resultdir = "${env.WORKSPACE}/results"
            GString resultdirbuild = "${resultdir}/${env.BUILD_NUMBER}"

            // The junit plugin doesn't affect full paths
            GString junit_resultdir = "results/${env.BUILD_NUMBER}/results_junit"
            // Mutable: the AWS backend appends PUBLISH_CUCUMBER_REPORT below
            def exports = "export BUILD_NUMBER=${env.BUILD_NUMBER}; export CAPYBARA_TIMEOUT=${capybara_timeout}; export DEFAULT_TIMEOUT=${default_timeout}; export CUCUMBER_PUBLISH_QUIET=true;"
            GString common_params = "--outputdir ${resultdir} --tf ${params.tf_file} --gitfolder ${resultdir}/sumaform --terraform-bin ${params.bin_path}"


            if (params.deploy_parallelism) {
                common_params = "${common_params} --parallelism ${params.deploy_parallelism}"
            }
            // Bastion support (from pipeline.groovy)
            if (params.bastion_ssh_key_file) {
                common_params = "${common_params} --bastion_ssh_key ${params.bastion_ssh_key_file} --bastion_user ${params.bastion_username}"
                if (params.bastion_hostname) {
                    common_params = "${common_params} --bastion_hostname ${params.bastion_hostname}"
                }
            }

            def previous_commit = null
            def product_commit = null
            // CI-job detection: acceptance-tests jobs get mirror sync, flaky-test labels,
            // RRTG ingest and OBS/IBS product-commit tracking. Personal jobs skip them.
            def isAcceptanceJob = env.JOB_BASE_NAME.contains('-acceptance-tests')
            def mirror_scope = isAcceptanceJob ? env.JOB_BASE_NAME.split('-acceptance-tests')[0].replaceAll("-dev", "") : null
            def runtime = env.JOB_BASE_NAME.endsWith('-RKE2') ? 'rke2' : 'podman'
            def ci_label_map = [
                    '5.1'  : '5.1_ci',
                    '5.2'  : "5.2_${runtime}_ci",
                    'Head' : "head_${runtime}_ci",
                    'uyuni': "uyuni_${runtime}_ci"
            ]
            def ci_label = isAcceptanceJob ? (ci_label_map.find { k, v -> env.JOB_BASE_NAME.contains(k) }?.value ?: '') : ''
            def rrtg_version = isAcceptanceJob ? env.JOB_BASE_NAME.find(/5\.1|5\.2|Head/)?.toLowerCase() : null
            // 5.2 and head are reported per deployment flavour (podman / rke2)
            if (rrtg_version in ['5.2', 'head']) {
                rrtg_version += env.JOB_BASE_NAME.endsWith('-RKE2') ? '-rke2' : '-podman'
            }
            if (!rrtg_version && env.JOB_BASE_NAME == 'uyuni-master-dev-acceptance-tests-podman') {
                rrtg_version = 'uyuni-podman'
            }
            if (params.show_product_changes && isAcceptanceJob) {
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
                product_commit = product_commit.substring(product_commit.indexOf('[') + 1, product_commit.indexOf(']'));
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
            // Start pipeline
            def deployed = false
            def isNewJenkins = env.JENKINS_URL?.contains('jenkins.mgr.suse.de') || env.JENKINS_URL?.contains('jenkins.mgr.slc1.suse.org')
            def credInit = isNewJenkins
                    ? 'set +x; credFile=$(mktemp); echo "$SECRET_CONTENT" > "${credFile}"; chmod 600 "${credFile}"; . "${credFile}"; rm -f "${credFile}"; set -x'
                    : 'set +x; . /home/jenkins/.credentials; set -x'
            def withCreds = { Closure body ->
                if (isNewJenkins) {
                    withCredentials([string(credentialsId: 'sumaform-secrets', variable: 'SECRET_CONTENT')]) { body() }
                } else {
                    body()
                }
            }
            // Inactivity timeout: kills a cucumber run that has stopped producing output entirely.
            // Anything that is not a positive number of minutes falls back to the default.
            def rawIdleTimeout = params.cucumber_idle_timeout?.toString()?.trim()
            def cucumberIdleTimeoutMinutes = rawIdleTimeout?.isInteger() && rawIdleTimeout.toInteger() > 0 ? rawIdleTimeout.toInteger() : 60
            def withIdleTimeout = { Closure body ->
                timeout(activity: true, time: cucumberIdleTimeoutMinutes, unit: 'MINUTES') { body() }
            }
            // Destroy what the last deployment created on this agent, using the state and tfvars it left in the workspace
            if (params.destroy_environment) {
                if (!params.confirm_destroy) {
                    error("destroy_environment requires confirm_destroy to be checked too")
                }
                stage('Destroy environment') {
                    if (!fileExists("${resultdir}/sumaform/terraform.tfstate")) {
                        error("No terraform state in ${resultdir}/sumaform on this agent: nothing to destroy")
                    }
                    withCreds {
                        sh "${credInit}; cd ${resultdir}/sumaform || exit 1; ${params.bin_path} init; ${params.bin_path} destroy -auto-approve"
                    }
                    sh "rm -rf ${resultdir}/sumaform"
                    currentBuild.description = "environment destroyed"
                }
                return
            }
            try {
                withCreds {
                    stage('Clone terracumber, susemanager-ci and sumaform') {
                        if (params.show_product_changes) {
                            // Rename build using product commit hash (fall back to tf_file for personal jobs)
                            currentBuild.description = product_commit ? "[${product_commit}]" : "[${params.tf_file}]"
                        }
                        // Create a directory for  to place the directory with the build results (if it does not exist)
                        sh "mkdir -p ${resultdir}"
                        git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                        dir("susemanager-ci") {
                            checkout scm
                        }
                        // Always sync sumaform — the deploy stage needs the checkout regardless
                        sh """
                        #!/bin/bash
                        ${credInit}
                        ./terracumber-cli ${common_params} --gitrepo ${params.sumaform_gitrepo} --gitref ${params.sumaform_ref} --runstep gitsync
                    """
                        // Restore Terraform states from artifacts
                        if (params.use_previous_terraform_state && currentBuild.previousBuild != null) {
                            copyArtifacts projectName: currentBuild.projectName, selector: lastWithArtifacts()
                        }

                        // run minima sync on mirror
                        if (mirror_scope != null) {
                            def domain = sh(script: "grep -oP 'domain\\s*=\\s*\"\\K[^\"]+' ${params.tf_file}", returnStdout: true).trim()
                            sh "ssh root@minima-mirror-ci-bv.${domain} -t \"test -x /usr/local/bin/minima-${mirror_scope}.sh && /usr/local/bin/minima-${mirror_scope}.sh || echo 'no mirror script for this scope'\""
                        }
                    }
                    if (runDeploy) {
                        stage('Deploy') {
                            // Provision the environment
                            if (params.terraform_init) {
                                env.TERRAFORM_INIT = '--init'
                            } else {
                                env.TERRAFORM_INIT = ''
                            }
                            env.TERRAFORM_TAINT = ''
                            if (params.terraform_taint) {
                                switch (params.sumaform_backend) {
                                    case "libvirt":
                                        env.TERRAFORM_TAINT = " --taint '.*(domain|combustion_disk|cloudinit_disk|ignition_disk|main_disk|data_disk|database_disk|standalone_provisioning).*'";
                                        break;
                                    case "aws":
                                        env.TERRAFORM_TAINT = " --taint '.*(host).*'";
                                        exports = "${exports} export PUBLISH_CUCUMBER_REPORT=true;";
                                        break;
                                    default:
                                        println("ERROR: Unknown backend ${params.sumaform_backend}");
                                        sh "exit 1";
                                        break;
                                }
                            }
                            if (isNewJenkins) {
                                sh """
                                sed -i '/HYPERVISOR_PRIVATE_SSH_KEY_PATH/d' ${resultdir}/sumaform/terraform.tfvars 2>/dev/null || true
                                sed -i '/CONTROLLER_PUBLIC_SSH_KEY_PATH/d' ${resultdir}/sumaform/terraform.tfvars 2>/dev/null || true
                                echo 'HYPERVISOR_PRIVATE_SSH_KEY_PATH="/home/jenkins/.ssh/id_ed25519.worker"' >> ${resultdir}/sumaform/terraform.tfvars
                                echo 'CONTROLLER_PUBLIC_SSH_KEY_PATH="/home/jenkins/.ssh/id_ed25519.pub.controller"' >> ${resultdir}/sumaform/terraform.tfvars
                            """
                            }
                            sh """
                            #!/bin/bash
                            ${credInit}
                            set -o pipefail
                            export TF_VAR_CUCUMBER_GITREPO=${params.cucumber_gitrepo}
                            export TF_VAR_CUCUMBER_BRANCH=${params.cucumber_ref}
                            export TERRAFORM=${params.bin_path}
                            export TERRAFORM_PLUGINS=${params.bin_plugins_path}
                            ./terracumber-cli ${common_params} --logfile ${resultdirbuild}/sumaform.log --timings-file ${resultdirbuild}/sumaform-timings.jsonl --graph-file ${resultdirbuild}/sumaform-graph.dot.gz ${env.TERRAFORM_INIT} ${env.TERRAFORM_TAINT} --sumaform-backend ${params.sumaform_backend} --runstep provision | sed -u -E 's/([^.]+)module\\.([^.]+)\\.module\\.([^.]+)(\\.module\\.[^.]+)?(\\[[0-9]+\\])?(\\.module\\.[^.]+)?(\\.[^.]+)?(.*)/\\1\\2.\\3\\8/'
                        """
                            deployed = true
                            // Collect and tag Flaky tests from the GitHub Board
                            def rakeTarget = ci_label ? "utils:collect_and_tag_flaky_tests[${ci_label}]" : "utils:collect_and_tag_flaky_tests"
                            def statusCode = sh script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake ${rakeTarget}'", returnStatus: true
                        }
                    } else {
                        deployed = true
                    }
                    stage('Product changes') {
                        if (params.show_product_changes) {
                            sh """
                        # Comparison between:
                        #  - the previous git revision of spacewalk (or uyuni) repository pushed in IBS (or OBS)
                        #  - the git revision of the current spacewalk (or uyuni) repository pushed in IBS (or OBS)
                        # Note: This is a trade-off, we should be comparing the git revisions of all the packages composing our product
                        #       For that extra mile, we need a new tag in the repo metadata of each built, with the git revision of the related repository.
                    """
                            sh script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/; git --no-pager log --pretty=format:\"%h %<(16,trunc)%cn  %s  %d\" ${previous_commit}..${product_commit}'", returnStatus: true
                        } else {
                            println("Product changes disabled, checkbox 'show_product_changes' was not enabled'")
                        }
                    }
                    stage('Sanity Check') {
                        withIdleTimeout {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:sanity_check'"
                        }
                    }
                    stage('Core - Setup') {
                        if (runCore) {
                            withIdleTimeout {
                                sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:core'"
                                sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:reposync'"
                            }
                        }
                    }
                    stage('Core - Proxy') {
                        if (runCore) {
                            withIdleTimeout {
                                sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:proxy'"
                            }
                        }
                    }
                    stage('Core - Initialize clients') {
                        if (runCore) {
                            withIdleTimeout {
                                sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake parallel:init_clients'"
                            }
                        }
                    }
                    stage('Secondary features') {
                        if (runSecondary) {
                            def tags_list = ""
                            // When triggered by cron the Active Choices plugin (JENKINS-42568) always returns
                            // the first checkbox value instead of none, so ignore functional_scopes on timer builds.
                            def isTimerTriggered = currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause')
                            def effectiveScopes = isTimerTriggered ? '' : params.functional_scopes
                            if (effectiveScopes) {
                                // Re-add the @ prefix stripped from the job parameters
                                // (Jenkins' Safe HTML markup formatter escapes @ as &#64; in Active Choices labels).
                                // startsWith guard keeps backward compatibility with jobs still passing @-prefixed scopes.
                                def transformed_scopes = effectiveScopes.split(',')
                                        .collect { it.trim() }
                                        .collect { it.startsWith('@') ? it : "@${it}" }
                                        .join(' or ')
                                // --cucumber-cmd below is single-quoted, and rake re-splits TAGS through a
                                // shell, so the value carries its own quotes rather than nesting single ones.
                                tags_list = "export TAGS=\"\\\"${transformed_scopes}\\\"\"; "
                            }
                            def statusCode1 = 1
                            def statusCode2 = 1
                            def statusCode3 = 1
                            withIdleTimeout { statusCode1 = sh(script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd '${tags_list}cd /root/spacewalk/testsuite; ${exports} rake cucumber:secondary'", returnStatus: true) }
                            withIdleTimeout { statusCode2 = sh(script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd '${tags_list}cd /root/spacewalk/testsuite; ${exports} rake ${params.rake_namespace}:secondary_parallelizable'", returnStatus: true) }
                            withIdleTimeout { statusCode3 = sh(script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd '${tags_list}cd /root/spacewalk/testsuite; ${exports} rake ${params.rake_namespace}:secondary_finishing'", returnStatus: true) }
                            sh "exit \$(( ${statusCode1}|${statusCode2}|${statusCode3} ))"
                        }
                    }
                }
            }
            finally {
                stage('Save TF state') {
                    safe.run('deploy-report') { sh "test -f ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py && python3 ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py --folder ${env.WORKSPACE}/results/${env.BUILD_NUMBER} --parallelism ${params.deploy_parallelism ?: 10} || true" }
                    archiveArtifacts artifacts: "results/sumaform/terraform.tfstate, results/sumaform/.terraform/**/*, results/${env.BUILD_NUMBER}/*-timings.jsonl, results/${env.BUILD_NUMBER}/*-deploy-report.txt, results/${env.BUILD_NUMBER}/*-graph.dot.gz", allowEmptyArchive: true
                }

                stage('Get results') {
                    def error = 0
                    try {
                    if (deployed) {
                        try {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:finishing'"
                        } catch (err) {
                            println("ERROR: rake cucumber:finishing failed: ${err}")
                            error = 1
                        }
                        try {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake utils:generate_test_report'"
                        } catch (err) {
                            println("ERROR: rake utils:generate_test_report failed: ${err}")
                            error = 1
                        }
                        safe.run('getresults') { sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep getresults" }
                        // In the case of an AWS environment, we want to export the reports to a publicly accessible web server.
                        if (params.sumaform_backend == "aws") {
                            try {
                                sh """
                              ./terracumber-cli ${common_params} \\
                                --logfile ${resultdirbuild}/webserver.log \\
                                --runstep cucumber \\
                                --cucumber-cmd 'mkdir -p /mnt/www/${env.BUILD_NUMBER} && \\
                                                rsync -avz --no-owner --no-group  /root/spacewalk/testsuite/results/${env.BUILD_NUMBER}/ /mnt/www/${env.BUILD_NUMBER}/ && \\
                                                ( rsync -av --no-owner --no-group  /root/spacewalk/testsuite/spacewalk-debug.tar.bz2 /mnt/www/${env.BUILD_NUMBER}/ || true ) && \\
                                                rsync -av --no-owner --no-group  /root/spacewalk/testsuite/logs/ /mnt/www/${env.BUILD_NUMBER}/ && \\
                                                rsync -avz --no-owner --no-group  /root/spacewalk/testsuite/results/${env.BUILD_NUMBER}/results/cucumber_report/ /mnt/www/${env.BUILD_NUMBER}/'
                            """
                            } catch (err) {
                                println("ERROR: Exporting reports to external AWS Web Server: ${err}")
                                error = 1
                            }
                        }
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
                        // skipPublishingChecks: Checks API not configured on this instance
                        catchError(buildResult: 'FAILURE', stageResult: 'SUCCESS') {
                            junit allowEmptyResults: true,
                                    testResults: "${junit_resultdir}/*.xml",
                                    skipPublishingChecks: true
                        }
                    }
                    // Send email
                    try {
                        sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/mail.log --runstep mail"
                    } catch (err) {
                        println("ERROR: sending the results email failed: ${err}")
                        error = 1
                    }

                    if (rrtg_version) {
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

                    sh "exit ${error}"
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
