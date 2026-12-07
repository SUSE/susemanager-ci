def run(params) {
    ansiColor('xterm') {
        timestamps {
            // Define paths and environment variables for reusability
            GString TestEnvironmentCleanerProgram = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/test_environment_cleaner/test_environment_cleaner_program/TestEnvironmentCleaner.py"
            // NEW: Path to the prepare_tfvars script
            GString PrepareTfvarsScript = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/tf_vars_generator/prepare_tfvars.py"

            GString resultdir = "${WORKSPACE}/results"
            GString resultdirbuild = "${resultdir}/${BUILD_NUMBER}"
            GString exports = "export BUILD_NUMBER=${BUILD_NUMBER}; export BUILD_VALIDATION=true; "
            String proxy_container_registry = params.proxy_container_registry ?: ''
            String serverHostname = null
            String controllerHostname = null
            String hypervisorUrl = null
            GString targetedTfFile = "${WORKSPACE}/../${params.targeted_project}/results/sumaform/main.tf"
            GString targetedTfStateFile = "${WORKSPACE}/../${params.targeted_project}/results/sumaform/terraform.tfstate"
            GString targetedSumaformDirPath = "${WORKSPACE}/../${params.targeted_project}/results/sumaform/"
            GString localSumaformDirPath = "${resultdir}/sumaform/"
            GString localTfStateFile = "${localSumaformDirPath}terraform.tfstate"
            GString localTfVarsFile = "${localSumaformDirPath}terraform.tfvars"
            GString localTfVarsFullFile = "${localSumaformDirPath}terraform.tfvars.full"

            // Detect the new Jenkins setup (containerized worker)
            def isNewJenkins = env.JENKINS_URL?.contains('jenkins.mgr.suse.de') || env.JENKINS_URL?.contains('jenkins.mgr.slc1.suse.org')
            // Credentials initialization: new Jenkins injects a secret via withCredentials,
            // old Jenkins sources the credentials file present on the host.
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

            // Construct the --tf-resources-to-delete argument dynamically
            ArrayList defaultResourcesToDelete = []
            if (params.delete_all_resources) {
                defaultResourcesToDelete.add('proxy')
                defaultResourcesToDelete.add('monitoring-server')
                defaultResourcesToDelete.add('build')
                defaultResourcesToDelete.add('terminal')
            }

            String defaultResourcesToDeleteArgs = defaultResourcesToDelete.isEmpty() ? '' : "--default-resources-to-delete ${defaultResourcesToDelete.join(' ')}"

            GString commonParams = "--outputdir ${resultdir} --tf ${targetedTfFile} --gitfolder ${resultdir}/sumaform --terraform-bin ${params.bin_path}"

            // Define shared environment variables for terraform calls
            GString environmentVars = """
                export TF_VAR_SERVER_CONTAINER_REGISTRY='unused'
                export TF_VAR_PROXY_CONTAINER_REGISTRY='${proxy_container_registry}'
                export TERRAFORM=${params.bin_path}
                export TERRAFORM_PLUGINS=${params.bin_plugins_path}
            """

            try {
                stage('Clone terracumber, susemanager-ci and sumaform') {
                    // Prevent rebuild option
                    if (currentBuild.getBuildCauses().toString().contains("RebuildCause")) {
                        error "Rebuild is blocked for this job."
                    }

                    // Create a directory to store the build results (if it does not exist). Needed for first run
                    sh "mkdir -p ${resultdir}"
                    git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                    dir("susemanager-ci") {
                        checkout scm
                    }
                }

                stage('Confirm Environment Cleanup') {
                    // Ask the user what environment they are cleaning, ensuring the answer matches params.targeted_project
                    def environmentChoice = input(
                            message: 'What environment are you cleaning?',
                            parameters: [
                                    string(name: 'Environment_Name', description: 'Enter the name of the environment you are cleaning.')
                            ]
                    )

                    // Validate that the user entered the correct environment
                    if (environmentChoice != params.targeted_project) {
                        error("The environment name entered does not match the targeted project. Aborting pipeline.")
                    }
                }

                stage("Copy terraform files from ${params.targeted_project}") {
                    // Copy tfstate and terraform directory to the result directory
                    sh """
                    rm -rf ${localSumaformDirPath} 
                    cp -r ${targetedSumaformDirPath} ${localSumaformDirPath}
                """
                }

                stage("Extract server hostname") {
                    try {
                        serverHostname = sh(
                                script: """
                            set -e
                            cd ${localSumaformDirPath}
                            tofu output -json configuration | jq -r '.server.hostname'
                        """,
                                returnStdout: true
                        ).trim()
                        controllerHostname = sh(
                                script: """
                            set -e
                            cd ${localSumaformDirPath}
                            tofu output -json configuration | jq -r '.controller.hostname'
                        """,
                                returnStdout: true
                        ).trim()

                        // Print the value for confirmation
                        echo "Extracted server hostname: ${serverHostname}"
                        echo "Extracted controller hostname: ${controllerHostname}"

                    } catch (Exception e) {
                        error("Failed to extract hostnames: ${e.message}")
                    }

                }

                GString programCall = "${TestEnvironmentCleanerProgram} --url ${serverHostname} ${defaultResourcesToDeleteArgs} --mode"

                stage('Delete the systems') {
                    sh(script: "${programCall} delete_systems")
                }
                stage('Delete config projects') {
                    sh(script: "${programCall} delete_config_projects")
                }
                stage('Delete software channels') {
                    // Same file the BV pipelines use for the non-MU channels (identical for 5.1 and 5.2)
                    sh(script: "${programCall} delete_software_channels --non-mu-channels-file ${WORKSPACE}/susemanager-ci/jenkins_pipelines/data/non_MU_channels_tasks_52.json")
                }
                if (params.delete_all_resources) {
                    // Before the activation keys: a profile whose key is gone cannot be listed or deleted any more
                    stage('Delete retail images') {
                        sh(script: "${programCall} delete_images")
                    }
                    stage('Delete retail image profiles') {
                        sh(script: "${programCall} delete_image_profiles")
                    }
                }
                stage('Delete activation keys') {
                    sh(script: "${programCall} delete_activation_keys")
                }
                stage('Delete minion users') {
                    sh(script: "${programCall} delete_users")
                }
                stage('Delete channel repositories') {
                    sh(script: "${programCall} delete_repositories")
                }
                stage('Delete salt keys') {
                    sh(script: "${programCall} delete_salt_keys")
                }
                if (params.delete_all_resources) {
                    stage('Delete system groups') {
                        sh(script: "${programCall} delete_system_groups")
                    }
                }
                stage('Delete ssh know hosts') {
                    sh(script: "${TestEnvironmentCleanerProgram} --url ${serverHostname} --mode delete_known_hosts")
                }

                stage('Delete distributions folders') {
                    sh(script: "${TestEnvironmentCleanerProgram} --url ${serverHostname} --mode delete_distributions")
                }

                if (params.redeploy_environment) {
                    stage('Check no provisioning is tainted') {
                        // A tainted terraform_data.provisioning is replaced by the apply below: it re-runs
                        // provisioning (e.g. mgr-storage-server on a server that already has data) and fails.
                        String tainted = sh(
                                script: """
                            jq -r '.resources[]
                                | select(.type == "terraform_data" and .name == "provisioning")
                                | .module as \$m | .instances[] | select(.status == "tainted") | \$m' ${localTfStateFile}
                        """,
                                returnStdout: true
                        ).trim()
                        if (tainted) {
                            error("Tainted provisioning would be re-run on:\n${tainted}\nRun 'tofu untaint' on them in ${targetedSumaformDirPath} first.")
                        }
                    }

                    stage('Delete client VMs') {
                        // Determine cleaning mode
                        String cleaningFlags = "--clean"
                        if (params.delete_all_resources) {
                            cleaningFlags += " --delete-all"
                        }

                        // Execute Terracumber CLI to deploy the environment without clients
                        withCreds {
                            sh """
                        #!/bin/bash
                        ${credInit}
                        ${environmentVars}
                        set -x
                        
                        # Backup the full tfvars file
                        cp "${localTfVarsFile}" "${localTfVarsFullFile}"

                        # Generate a stripped tfvars file (removing clients/minions)
                        python3 "${PrepareTfvarsScript}" \
                            --output "${localTfVarsFile}" \
                            --merge-files "${localTfVarsFullFile}" \
                            ${cleaningFlags}

                        # Apply changes (This will destroy the removed resources)
                        ${WORKSPACE}/terracumber-cli ${commonParams} --logfile ${resultdirbuild}/sumaform-cleanup.log --timings-file ${resultdirbuild}/sumaform-cleanup-timings.jsonl --graph-file ${resultdirbuild}/sumaform-cleanup-graph.dot.gz \
                            --init --sumaform-backend ${params.sumaform_backend} \
                            --skip-variables-check \
                            --runstep provision
                    """
                        }
                    }

                    stage('Delete salt keys of the deleted client VMs') {
                        // The first deletion runs while the old VMs are still up, and a running minion can put its key back
                        sh(script: "${programCall} delete_salt_keys")
                    }

                    stage('Redeploy the environment with new client VMs') {
                        // Run Terracumber to deploy the environment
                        withCreds {
                            sh """
                        #!/bin/bash
                        ${credInit}
                        ${environmentVars}
                        
                        # Restore the full tfvars file
                        cp "${localTfVarsFullFile}" "${localTfVarsFile}"

                        # Apply changes
                        ${WORKSPACE}/terracumber-cli ${commonParams} --logfile ${resultdirbuild}/sumaform.log --timings-file ${resultdirbuild}/sumaform-timings.jsonl --graph-file ${resultdirbuild}/sumaform-graph.dot.gz \
                            --init --sumaform-backend ${params.sumaform_backend} \
                            --skip-variables-check \
                            --runstep provision
                    """
                        }
                    }
                }

                stage('Sanity check') {
                    sh "${WORKSPACE}/terracumber-cli ${commonParams} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --skip-variables-check --cucumber-cmd 'cd /root/spacewalk/testsuite; ${exports} rake cucumber:build_validation_sanity_check'"
                }

                if (params.delete_all_resources) {
                    stage("Update terminal mac addresses to controller") {
                        // CHANGED: Added double backslashes \\ for sed capture groups
                        hypervisorUrl = sh(
                                script: """
                                set -e
                                sed -n 's/.*hypervisor *= *"\\([^"]*\\)".*/\\1/p' "${localTfVarsFile}" | head -n 1
                             """,
                                returnStdout: true).trim()

                        echo "Hypervisor URL: ${hypervisorUrl}"
                        sh(script: "${TestEnvironmentCleanerProgram} --url ${serverHostname}  --controller_url ${controllerHostname} --hypervisor_url ${hypervisorUrl} --mode update_terminal_mac_addresses")
                    }
                }


            }
            finally {
                stage('Copy back tfstate') {
                    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                        sh "cp ${localTfStateFile} ${targetedTfStateFile}"
                    }
                }

                stage('Rename tfstate to avoid copying it between runs') {
                    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                        sh "test -f ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py && python3 ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py --folder ${env.WORKSPACE}/results/${env.BUILD_NUMBER} || true"
                        archiveArtifacts artifacts: "results/sumaform/terraform.tfstate, results/${env.BUILD_NUMBER}/*-timings.jsonl, results/${env.BUILD_NUMBER}/*-deploy-report.txt, results/${env.BUILD_NUMBER}/*-graph.dot.gz"
                        archiveArtifacts artifacts: "results/sumaform/main.tf"
                        // Delete the old tfstate file after archiving
                        sh "rm -f ${localTfStateFile}"
                        sh "rm -rf ${localSumaformDirPath}main.tf ${localSumaformDirPath}./terraform"
                    }
                }
            }
        }
    }
}

return this
