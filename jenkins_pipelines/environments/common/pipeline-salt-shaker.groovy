def run(params) {
    ansiColor('xterm') {
        timestamps {
            // Init path env variables
            env.resultdir = "${WORKSPACE}/results"
            env.resultdirbuild = "${resultdir}/${BUILD_NUMBER}"

            // The junit plugin doesn't affect full paths
            GString junit_resultdir = "results/${BUILD_NUMBER}/results_junit"
            env.common_params = "--outputdir ${resultdir} --tf ${params.tf_file} --gitfolder ${resultdir}/sumaform --terraform-bin ${params.bin_path}"

            // Start pipeline
            def deployed = false
            try {
                stage('Clone terracumber, susemanager-ci and sumaform') {
                    // Create a directory for  to place the directory with the build results (if it does not exist)
                    sh "mkdir -p ${resultdir}"
                    git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                    dir("susemanager-ci") {
                        checkout scm
                    }
                    // Clone sumaform
                    sh "set +x; source /home/jenkins/.credentials set -x; ./terracumber-cli ${common_params} --gitrepo ${params.sumaform_gitrepo} --gitref ${params.sumaform_ref} --runstep gitsync"
                    // Restore Terraform states from artifacts
                    if (params.use_previous_terraform_state) {
                        copyArtifacts projectName: currentBuild.projectName, selector: specific("${currentBuild.previousBuild.number}")
                    }
                }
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
                                break;
                            default:
                                println("ERROR: Unknown backend ${params.sumaform_backend}");
                                sh "exit 1";
                                break;
                        }
                    }
                    retry(count: 3) {
                        sh "set +x; source /home/jenkins/.credentials set -x; export TERRAFORM=${params.bin_path}; export TERRAFORM_PLUGINS=${params.bin_plugins_path}; ./terracumber-cli ${common_params} --logfile ${resultdirbuild}/sumaform.log --timings-file ${resultdirbuild}/sumaform-timings.jsonl --graph-file ${resultdirbuild}/sumaform-graph.dot.gz ${env.TERRAFORM_INIT} ${env.TERRAFORM_TAINT} --sumaform-backend ${params.sumaform_backend} --runstep provision"
                        deployed = true
                        if (params.wait_after_deploy) {
                            echo "Waiting ${params.wait_after_deploy} seconds after sumaform deployment (usually to allow transactional system to reboot)"
                            sh "sleep ${params.wait_after_deploy}"
                        }
                    }
                }
                stage('Salt Shaker testsuite - Unit tests') {
                    if (!params.run_unit_tests) {
                        echo "Skipping unit tests as they were not selected for this execution"
                        return
                    }
                    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                        if (!params.testsuite_dir) {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --skiplist ${params.skip_list_url} unit -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-unit.xml -vvv --color=yes --tb=native'"
                        } else {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --directory ${params.testsuite_dir} --skiplist ${params.skip_list_url} unit -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-unit.xml -vvv --color=yes --tb=native'"
                        }
                    }
                }

                stage('Salt Shaker testsuite - Integration tests') {
                    if (!params.run_integration_tests) {
                        echo "Skipping integration tests as they were not selected for this execution"
                        return
                    }
                    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                        if (!params.testsuite_dir) {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --skiplist ${params.skip_list_url} integration -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-integration.xml -vvv --color=yes --tb=native'"
                        } else {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --directory ${params.testsuite_dir} --skiplist ${params.skip_list_url} integration -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-integration.xml -vvv --color=yes --tb=native'"
                        }
                    }
                }

                stage('Salt Shaker testsuite - Functional tests') {
                    if (!params.run_functional_tests) {
                        echo "Skipping functional tests as they were not selected for this execution"
                        return
                    }
                    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                        if (!params.testsuite_dir) {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --skiplist ${params.skip_list_url} functional -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-functional.xml -vvv --color=yes --tb=native'"
                        } else {
                            sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker --saltshaker-cmd '/usr/bin/salt-test --package-flavor ${params.salt_flavor} --directory ${params.testsuite_dir} --skiplist ${params.skip_list_url} functional -- --core-tests --ssh-tests --slow-tests --run-expensive --run-destructive --junitxml /root/results_junit/junit-report-functional.xml -vvv --color=yes --tb=native'"
                        }
                    }
                }
            }
            finally {
                stage('Save TF state') {
                    sh "test -f ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py && python3 ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py --folder ${env.WORKSPACE}/results/${env.BUILD_NUMBER} || true"
                    archiveArtifacts artifacts: "results/sumaform/terraform.tfstate, results/sumaform/.terraform/**/*, results/${env.BUILD_NUMBER}/*-timings.jsonl, results/${env.BUILD_NUMBER}/*-deploy-report.txt, results/${env.BUILD_NUMBER}/*-graph.dot.gz"
                }

                stage('Get results') {
                    def error = 0
                    if (deployed) {
                        sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep saltshaker_getresults"
                        // skipPublishingChecks: Checks API not configured on this instance
                        // skipMarkingBuildUnstable: prevents warning icon when checks are skipped
                        junit allowEmptyResults: true, testResults: "${junit_resultdir}/*.xml", skipPublishingChecks: true, skipMarkingBuildUnstable: true
                    }
                    // Send email
                    sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/mail.log --runstep saltshaker_mail"
                    // Clean up old results
                    sh "./clean-old-results -r ${resultdir}"
                    sh "exit ${error}"
                }
            }
        }
    }
}

return this
