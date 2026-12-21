import org.jenkinsci.plugins.pipeline.modeldefinition.Utils

def run(params) {
    if (load('jenkins_pipelines/environments/common/helpers/quiet-window.groovy').skipIfQuiet(manualWindow: 'MON 00:00-MON 05:00')) { return }
    def safe = load('jenkins_pipelines/environments/common/helpers/safe-step.groovy')
    ansiColor('xterm') {
        timestamps {
            //Capybara configuration
            def capybara_timeout = 60
            def default_timeout = 500
            env.bootstrap_timeout = 800

            env.controller_hostname = null
            GString TestEnvironmentCleanerProgram = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/test_environment_cleaner/test_environment_cleaner_program/TestEnvironmentCleaner.py"
            GString tfvarsPrepareScript = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/tf_vars_generator/prepare_tfvars.py"

            deployed = false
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
            env.resultdir = "${WORKSPACE}/results"
            env.resultdirbuild = "${resultdir}/${BUILD_NUMBER}"
            GString localSumaformDirPath = "${resultdir}/sumaform/"
            // The junit plugin doesn't affect full paths
            GString junit_resultdir = "results/${BUILD_NUMBER}/results_junit"
            env.exports = "export BUILD_NUMBER=${BUILD_NUMBER}; export BUILD_VALIDATION=true; export CAPYBARA_TIMEOUT=${capybara_timeout}; export DEFAULT_TIMEOUT=${default_timeout}; export CUCUMBER_PUBLISH_QUIET=true;"
            if (params.must_run_upgrade) {
                // Fail before provisioning when the upgrade target is incomplete, instead of after deploy and client preparation
                if (!params.upgrade_container_registry?.trim()) {
                    error('must_run_upgrade is set but upgrade_container_registry is empty')
                }
                // The run must go from the released baseline to the target, through a client bootstrapped before and smoke-tested after
                def upgradeRequired = ['must_deploy', 'enable_proxy_stages', 'enable_client_stages', 'must_boot_node', 'must_run_tests']
                def upgradeDisabled = upgradeRequired.findAll { !params[it] }
                if (upgradeDisabled) {
                    error("must_run_upgrade needs these parameters enabled: ${upgradeDisabled.join(', ')}")
                }
                // Target of the upgrade stages, read by the upgrade features on the controller. Values are escaped for the controller shell
                // Server and proxy share registry and tag. The tools repositories are added once custom_repositories.json is known
                def upgradeTag = params.upgrade_container_tag?.trim() ?: 'latest'
                env.exports += " export UPGRADE_SERVER_REGISTRY=${shQuote(params.upgrade_container_registry.trim())};"
                env.exports += " export UPGRADE_PROXY_REGISTRY=${shQuote(params.upgrade_container_registry.trim())};"
                env.exports += " export UPGRADE_SERVER_TAG=${shQuote(upgradeTag)};"
                env.exports += " export UPGRADE_PROXY_TAG=${shQuote(upgradeTag)};"
                env.exports += " export UPGRADE_IMAGE_SUBPATH=${shQuote(params.upgrade_image_subpath ?: '')};"
            }
            String tfVariablesFile = 'susemanager-ci/terracumber_config/tf_files/variables/build-validation-variables.tf'
            String tfRefEnvironmentFile = 'susemanager-ci/terracumber_config/tf_files/personal/environment.tfvars'

            // In-process throttle slots (per-job, scoped to this pipeline run)
            def muLockSlots = new java.util.concurrent.atomic.AtomicInteger(0)
            // spacewalk-repo-sync holds a server-wide lock: non MU stages run it by hand and fail when it is taken
            def nonMuLockSlots = new java.util.concurrent.atomic.AtomicInteger(0)
            def smokeTestSlots = new java.util.concurrent.atomic.AtomicInteger(0)
            def bootstrapRepoSlots = new java.util.concurrent.atomic.AtomicInteger(0)
            // Variables to store none critical stage run status
            def monitoring_stage_result_fail = false
            def client_stage_result_fail = false
            def products_and_salt_migration_stage_result_fail = false
            def retail_stage_result_fail = false
            def hub_stage_result_fail = false
            def hubBuild = null
            def server_container_registry = params.server_container_registry ?: ''
            def proxy_container_registry = params.proxy_container_registry ?: ''
            def server_container_image = params.server_container_image ?: ''
            // Parameters used for sandbox pipeline
            def product_version = params.product_version ?: ''
            def base_os = params.base_os ?: ''
            // Version passed to maintenance_json_generator.py: it has no default anymore,
            // so every environment offering mi_ids has to name the version explicitly.
            def json_generator_version = params.json_generator_version ?: ''

            env.common_params = "--outputdir ${resultdir} --tf ${params.tf_file} --gitfolder ${resultdir}/sumaform --tf_variables_description_file=${tfVariablesFile} --terraform-bin ${params.bin_path}"

            if (params.deploy_parallelism) {
                env.common_params = "${env.common_params} --parallelism ${params.deploy_parallelism}"
            }
            // Inactivity timeout: kills a cucumber run that has stopped producing output entirely.
            // Measured on full runs, the worst legitimate silence outside the product sync stays
            // under 5 minutes, while the sync itself went silent for 62 minutes in
            // one run, so it gets a timeout of its own.
            // Anything that is not a positive number of minutes falls back to the default.
            // No 'def': both values are read from runCucumberRakeTarget() and clientTestingStages().
            def idleTimeoutMinutesOr = { value, int fallback ->
                def raw = value?.toString()?.trim()
                raw?.isInteger() && raw.toInteger() > 0 ? raw.toInteger() : fallback
            }
            cucumberIdleTimeoutMinutes = idleTimeoutMinutesOr(params.cucumber_idle_timeout, 60)
            productSyncIdleTimeoutMinutes = idleTimeoutMinutesOr(params.product_sync_idle_timeout, 180)
            try {
                if (params.enable_hub_stages) {
                    def hubJobName = env.JOB_NAME.replaceFirst(/^(manager-(?:head|\d+\.\d+)).*/, '$1-qe-hub-testing')
                    hubBuild = build job: hubJobName,
                        wait: false,
                        propagate: false,
                        parameters: [
                            booleanParam(name: 'must_deploy_hub', value: params.must_deploy),
                            string(name: 'server_container_registry', value: params.server_container_registry ?: ''),
                            string(name: 'proxy_container_registry', value: params.proxy_container_registry ?: ''),
                            string(name: 'server_container_image', value: params.server_container_image ?: ''),
                            text(name: 'custom_repositories', value: params.custom_repositories ?: '{}'),
                            string(name: 'mi_ids', value: params.mi_ids ?: ''),
                            string(name: 'json_generator_version', value: params.json_generator_version ?: ''),
                            booleanParam(name: 'must_run_hub_core', value: true),
                            booleanParam(name: 'must_sync_hub', value: true),
                            booleanParam(name: 'enable_hub_proxy_stages', value: true),
                            booleanParam(name: 'enable_hub_monitoring_stages', value: true),
                            booleanParam(name: 'enable_hub_peripheral_stages', value: true),
                        ]
                }
                stage('Clone terracumber, susemanager-ci') {
                    // Create a directory for  to place the directory with the build results (if it does not exist)
                    sh "mkdir -p ${resultdir}"
                    git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                    dir("susemanager-ci") {
                        checkout scm
                    }
                }

                stage('Name run') {
                    currentBuild.description = nameDisplay(params)
                }

                stage('Build containers') {
                    if (params.container_project && params.mi_project && params.must_deploy) {
                        def SCRIPT_DIR = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/edit_bci_project"
                        sh """
                        set -e
                        python3 -m venv ${WORKSPACE}/venv || true
                        if [ ! -x ${WORKSPACE}/venv/bin/python3 ]; then
                            echo "venv creation incomplete/failed (missing bin/python3) - likely no working ensurepip bundled with this image's python3-venv package. Recreating without pip and bootstrapping it manually."
                            rm -rf ${WORKSPACE}/venv
                            python3 -m venv --without-pip ${WORKSPACE}/venv
                            curl -sS https://bootstrap.pypa.io/get-pip.py | ${WORKSPACE}/venv/bin/python3
                        fi
                    """
                        sh "${WORKSPACE}/venv/bin/pip install -r ${SCRIPT_DIR}/requirements.txt"
                        // Backstop above edit.py's own --timeout (3600s); stderr logging goes to the console
                        def buildStatus = 0
                        timeout(time: 90, unit: 'MINUTES') {
                            buildStatus = sh(script: "${WORKSPACE}/venv/bin/python ${SCRIPT_DIR}/edit.py --container-project ${params.container_project} --mi-project ${params.mi_project}", returnStatus: true)
                        }
                        if (buildStatus != 0) {
                            currentBuild.description = "${currentBuild.description ?: ''} [Build containers failed, exit ${buildStatus}]"
                            error("Build containers failed (exit ${buildStatus}, 1=build/dependency 2=timeout 3=osc error): see the ERROR line above")
                        }
                        custom_project_path = "registry.suse.de/${params.container_project.toLowerCase().replaceAll(':', '/')}/containerfile"
                        server_container_registry = custom_project_path
                        proxy_container_registry = custom_project_path
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                stage('Deploy') {
                    if (params.use_previous_terraform_state && currentBuild.previousBuild != null) {
                        // Restore Terraform states from artifacts
                        copyArtifacts(
                                projectName: env.JOB_NAME,
                                selector: lastWithArtifacts(),
                                optional: true
                        )
                    }

                    if (params.must_deploy) {
                        withCreds {
                            // Clone sumaform
                            sh """
                            #!/bin/bash
                            set -e -o pipefail
                            ${credInit}
                            ./terracumber-cli ${common_params} --gitrepo ${params.sumaform_gitrepo} --gitref ${params.sumaform_ref} --runstep gitsync
                        """

                            // Generate custom_repositories.json file in the workspace from the value passed by parameter
                            if (params.custom_repositories?.trim()) {
                                writeFile file: 'custom_repositories.json', text: params.custom_repositories, encoding: "UTF-8"
                            }
                            // Generate custom_repositories.json file in the workspace using a Python script - MI Identifiers passed by parameter
                            if (params.mi_ids?.trim()) {
                                if (!json_generator_version) {
                                    error("json_generator_version is not set for this environment, cannot generate custom_repositories.json from mi_ids")
                                }
                                node('jenkins-agent') {
                                    checkout scm
                                    def res_python_script_ = sh(script: "python3 jenkins_pipelines/scripts/json_generator/maintenance_json_generator.py --version ${json_generator_version} --mi_ids ${params.mi_ids}", returnStatus: true)
                                    echo "Build Validation JSON script return code:\n ${res_python_script_}"
                                    if (res_python_script_ != 0) {
                                        error("MI IDs (${params.mi_ids}) passed by parameter are wrong (or already released)")
                                    }
                                }
                            }
                            // Upgrade run: the server and proxy patch repositories must not be present at deploy, otherwise
                            // provisioning (combustion, pkg.latest) already installs the patched tools. Their first Server/Proxy
                            // repository is kept as the upgrade tools repository, added at the upgrade stage. Client sections stay.
                            // prepare_tfvars.py custom_repos_to_tfvars() reads the split keys and falls back to the flat server/proxy keys: strip all six.
                            if (params.must_run_upgrade) {
                                def customRepos = fileExists('custom_repositories.json') ? readJSON(file: 'custom_repositories.json') : [:]
                                ['server', 'proxy'].each { host ->
                                    def keys = [host, "${host}_transactional".toString(), "${host}_non_transactional".toString()]
                                    def url = keys.findResults { customRepos[it]?.values() }.flatten().find { it ==~ "(?i).*[-_/]${host}[-_].*" }
                                    if (!url) {
                                        error("must_run_upgrade needs a ${host} repository in custom_repositories (${keys.join(', ')}) for the new tools")
                                    }
                                    env.exports += " export UPGRADE_${host.toUpperCase()}_TOOLS_REPO=${shQuote(url)};"
                                    keys.each { customRepos.remove(it) }
                                }
                                writeJSON(file: 'custom_repositories.json', json: customRepos)
                            }

                            def locationFile = "susemanager-ci/terracumber_config/tf_files/tfvars/location.tfvars"
                            def outputFile = "${localSumaformDirPath}terraform.tfvars"

                            // Build Common Arguments
                            def s390LocalUser
                            if (env.JENKINS_URL?.contains('jenkins.mgr.suse.de'))
                                s390LocalUser = 'jenkins@jenkins-node.mgr.suse.de'
                            else if (env.JENKINS_URL?.contains('jenkins.mgr.slc1.suse.org'))
                                s390LocalUser = 'jenkins@jenkins-node.mgr.slc1.suse.org'
                            else
                                s390LocalUser = 'jenkins@jenkins-worker.mgr.suse.de'
                            def commonArgs = " --output \"${outputFile}\""
                            commonArgs += " --inject SERVER_CONTAINER_REGISTRY=${server_container_registry}"
                            commonArgs += " --inject PROXY_CONTAINER_REGISTRY=${proxy_container_registry}"
                            commonArgs += " --inject SERVER_CONTAINER_IMAGE=${server_container_image}"
                            commonArgs += " --inject CUCUMBER_GITREPO=${params.cucumber_gitrepo}"
                            commonArgs += " --inject CUCUMBER_BRANCH=${params.cucumber_ref}"
                            if (isNewJenkins) {
                                commonArgs += " --inject HYPERVISOR_PRIVATE_SSH_KEY_PATH=\"/home/jenkins/.ssh/id_ed25519.worker\""
                                commonArgs += " --inject CONTROLLER_PUBLIC_SSH_KEY_PATH=\"/home/jenkins/.ssh/id_ed25519.pub.controller\""
                                commonArgs += " --inject S390_LOCAL_USER=\"${s390LocalUser}\""
                            }
                            if (product_version) {
                                commonArgs += " --inject PRODUCT_VERSION=${product_version}"
                            }
                            if (base_os) {
                                commonArgs += " --inject BASE_OS=${base_os}"
                            }
                            if (fileExists('custom_repositories.json')) {
                                commonArgs += " --custom-repositories-json ${WORKSPACE}/custom_repositories.json"
                            }

                            // Personal scenario specific arguments
                            def scenarioArgs = ""

                            //  -- Personal BV Arguments --
                            if (params.environment) {
                                // We construct from env reference. No cleaning needed as we only add selected minions.
                                scenarioArgs += " --env-file \"${tfRefEnvironmentFile}\" --user \"${params.environment}\" --product-version \"${product_version}\""
                                scenarioArgs += " --minion1 \"${params.minion1}\""
                                scenarioArgs += " --minion2 \"${params.minion2}\""
                                scenarioArgs += " --minion3 \"${params.minion3}\""
                                scenarioArgs += " --minion4 \"${params.minion4}\""
                                scenarioArgs += " --minion5 \"${params.minion5}\""
                                scenarioArgs += " --minion6 \"${params.minion6}\""
                                scenarioArgs += " --minion7 \"${params.minion7}\""
                                scenarioArgs += " --base-os \"${base_os}\""
                                if (params.deploy_retail) {
                                    scenarioArgs += " --deploy-retail"
                                }
                                scenarioArgs += " --merge-files \"${locationFile}\"" // Merge location only

                            } else if (params.get('deployment_tfvars')) {
                                // -- Common BV arguments --
                                // We load a static file and clean it based on minions_to_run list.
                                def minionsToKeep = params.minions_to_run.split(/,\s*/).join(' ')
                                scenarioArgs += " --merge-files \"${params.deployment_tfvars}\" \"${locationFile}\""
                                scenarioArgs += " --clean --keep-resources ${minionsToKeep}"
                            } else {
                                error "No environment or deployment_tfvars specified"
                            }

                            // Generate the tfvars
                            sh "python3 ${tfvarsPrepareScript} ${commonArgs} ${scenarioArgs}"

                            // Deploy the environment
                            sh """
                            #!/bin/bash
                            set -e -o pipefail
                            ${credInit}
                            export TERRAFORM=${params.bin_path}
                            export TERRAFORM_PLUGINS=${params.bin_plugins_path}
            
                        ./terracumber-cli ${common_params} \
                            --logfile ${resultdirbuild}/sumaform.log --timings-file ${resultdirbuild}/sumaform-timings.jsonl --graph-file ${resultdirbuild}/sumaform-graph.dot.gz \
                            --init \
                            --taint '.*(domain|combustion_disk|cloudinit_disk|ignition_disk|main_disk|data_disk|database_disk|standalone_provisioning|server_extra_nfs_mounts).*' \
                            ${(!params.mode || params.mode == 'BV') ? "--custom-repositories ${WORKSPACE}/custom_repositories.json" : ''} \
                            --sumaform-backend ${params.sumaform_backend} \
                            --skip-variables-check \
                            --tf_configuration_files "${outputFile}" \
                            --runstep provision
                    """

                            // Generate features and rake files
                            runCucumberRakeTarget('utils:generate_build_validation_features')
                            runCucumberRakeTarget('jenkins:generate_rake_files_build_validation')
                            deployed = true
                        }
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                stage('Sanity check') {
                    def nodesHandler = getNodesHandler(params)
                    runCucumberRakeTarget('cucumber:build_validation_sanity_check', false, nodesHandler.envVariableListToDisable)
                    // Extract controller hostname
                    try {
                        env.controller_hostname = sh(
                                script: """
                            set -e
                            cd ${localSumaformDirPath}
                            tofu output -json configuration | jq -r '.controller.hostname'
                        """,
                                returnStdout: true
                        ).trim()

                        // Print the values for confirmation
                        echo "Extracted controller hostname: ${env.controller_hostname}"

                    } catch (Exception e) {
                        error("Failed to extract hostnames: ${e.message}")
                    }
                }

                stage('Run core features') {
                    if (params.must_run_core && (deployed || !params.must_deploy)) {
                        runCucumberRakeTarget('cucumber:build_validation_core')
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                stage('Copy the new custom repository json file to controller') {


                    if (params.push_new_custom_repositories) {
                        // Generate custom_repositories.json file in the workspace from the value passed by parameter
                        if (params.custom_repositories?.trim()) {
                            writeFile file: 'custom_repositories.json', text: params.custom_repositories, encoding: "UTF-8"
                        }

                        // Generate custom_repositories.json file in the workspace using a Python script - MI Identifiers passed by parameter
                        if (params.mi_ids?.trim()) {
                            if (!json_generator_version) {
                                error("json_generator_version is not set for this environment, cannot generate custom_repositories.json from mi_ids")
                            }
                            node('jenkins-agent') {
                                checkout scm
                                def res_python_script_ = sh(script: "python3 jenkins_pipelines/scripts/json_generator/maintenance_json_generator.py --version ${json_generator_version} --mi_ids ${params.mi_ids}", returnStatus: true)
                                echo "Build Validation JSON script return code:\n ${res_python_script_}"
                                if (res_python_script_ != 0) {
                                    error("MI IDs (${params.mi_ids}) passed by parameter are wrong (or already released)")
                                }
                            }
                        }
                        sh(script: "${TestEnvironmentCleanerProgram} --url ${env.controller_hostname} --mode update_custom_repositories")
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                stage('Sync. products and channels') {
                    if (params.must_sync && (deployed || !params.must_deploy)) {
                        // Get minion list from tofu state list command
                        def nodesHandler = getNodesHandler(params)
                        def res_products = runCucumberRakeTarget('cucumber:build_validation_reposync', true, nodesHandler.envVariableListToDisable, productSyncIdleTimeoutMinutes)
                        echo "Custom channels and MU repositories status code: ${res_products}"
                        sh "exit ${res_products}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                /** Proxy stages begin **/
                stage('Add MUs Proxy') {
                    if (params.must_add_MU_repositories && params.enable_proxy_stages) {
                        echo 'Add proxy custom channels and MU repositories'
                        def res_mu_repos = runCucumberRakeTarget('cucumber:build_validation_add_maintenance_update_repositories_proxy', true)
                        echo "Custom channels and MU repositories status code: ${res_mu_repos}"
                        sh "exit ${res_mu_repos}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Add Activation Keys Proxy') {
                    if (params.must_add_keys && params.enable_proxy_stages) {
                        echo 'Add proxy activation key'
                        def res_add_keys = runCucumberRakeTarget('cucumber:build_validation_add_activation_key_proxy', true)
                        echo "Add Proxy Activation Key status code: ${res_add_keys}"
                        sh "exit ${res_add_keys}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Create bootstrap repository Proxy') {
                    if (params.must_create_bootstrap_repos && params.enable_proxy_stages) {
                        echo 'Create bootstrap repository ${node}'
                        def res_create_bootstrap_repos = runCucumberRakeTarget('cucumber:build_validation_create_bootstrap_repository_proxy', true)
                        echo "Create Proxy bootstrap repository status code: ${res_create_bootstrap_repos}"
                        sh "exit ${res_create_bootstrap_repos}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Bootstrap Proxy') {
                    if (params.must_boot_node && params.enable_proxy_stages) {
                        def res_init_proxy = runCucumberRakeTarget('cucumber:build_validation_init_proxy', true)
                        echo "Init Proxy status code: ${res_init_proxy}"
                        sh "exit ${res_init_proxy}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                /** Proxy stages end **/

                /** Monitoring stages begin **/
                // Hide monitoring for qe update pipeline
                if (params.enable_monitoring_stages) {
                    try {
                        stage('Add MUs Monitoring') {
                            if (params.must_add_MU_repositories && params.enable_monitoring_stages) {
                                echo 'Add custom channels and MU repositories'
                                def res_mu_repos = runCucumberRakeTarget('cucumber:build_validation_add_maintenance_update_repositories_monitoring_server', true)
                                echo "Custom channels and MU repositories status code: ${res_mu_repos}"
                                sh "exit ${res_mu_repos}"
                            } else if (isNewJenkins) {
                                Utils.markStageSkippedForConditional(STAGE_NAME)
                            }
                        }
                        stage('Add Activation Keys Monitoring') {
                            if (params.must_add_keys && params.enable_monitoring_stages) {
                                echo 'Add server monitoring activation key'
                                def res_add_keys = runCucumberRakeTarget('cucumber:build_validation_add_activation_key_monitoring_server', true)
                                echo "Add Server Monitoring Activation Key status code: ${res_add_keys}"
                                sh "exit ${res_add_keys}"
                            } else if (isNewJenkins) {
                                Utils.markStageSkippedForConditional(STAGE_NAME)
                            }
                        }
                        stage('Create bootstrap repository Monitoring') {
                            if (params.must_create_bootstrap_repos && params.enable_monitoring_stages) {
                                echo 'Create server monitoring bootstrap repository'
                                def res_create_bootstrap_repos = runCucumberRakeTarget('cucumber:build_validation_create_bootstrap_repository_monitoring_server', true)
                                echo "Create Server Monitoring bootstrap repository status code: ${res_create_bootstrap_repos}"
                                sh "exit ${res_create_bootstrap_repos}"
                            } else if (isNewJenkins) {
                                Utils.markStageSkippedForConditional(STAGE_NAME)
                            }
                        }
                        stage('Bootstrap Monitoring Server') {
                            if (params.must_boot_node && params.enable_monitoring_stages) {
                                echo 'Register monitoring server as minion with gui'
                                def res_init_monitoring = runCucumberRakeTarget('cucumber:build_validation_init_monitoring', true)
                                echo "Init Monitoring Server status code: ${res_init_monitoring}"
                                sh "exit ${res_init_monitoring}"
                            } else if (isNewJenkins) {
                                Utils.markStageSkippedForConditional(STAGE_NAME)
                            }
                        }
                    } catch (Exception ex) {
                        println('Monitoring server bootstrap failed ')
                        monitoring_stage_result_fail = true
                    }
                }
                /** Monitoring stages end **/

                // With the upgrade, bootstrap the clients first and run the smoke tests after the upgrade
                if (params.must_run_upgrade && params.enable_client_stages) {
                    try {
                        stage('Clients stages before upgrade') {
                            clientTestingStages(params, muLockSlots, nonMuLockSlots, smokeTestSlots, bootstrapRepoSlots, isNewJenkins, 'prepare')
                        }
                    } catch (Exception ex) {
                        println('ERROR: one or more clients have failed before the upgrade, the upgrade stages are not run')
                        client_stage_result_fail = true
                        // Do not upgrade the released baseline without a bootstrapped client; the finally block still collects the results
                        throw ex
                    }
                }
                // Upgrade (must_run_upgrade): clients are bootstrapped before it, smoke tests and migration run after it
                stage('Upgrade uyuni-tools') {
                    if (params.must_run_upgrade) {
                        def res_upgrade_tools = runCucumberRakeTarget('cucumber:build_validation_upgrade_tools', true)
                        echo "Upgrade uyuni-tools status code: ${res_upgrade_tools}"
                        sh "exit ${res_upgrade_tools}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Upgrade server') {
                    if (params.must_run_upgrade) {
                        def res_upgrade_server = runCucumberRakeTarget('cucumber:build_validation_upgrade_server', true)
                        echo "Upgrade server status code: ${res_upgrade_server}"
                        sh "exit ${res_upgrade_server}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Upgrade proxy') {
                    if (params.must_run_upgrade) {
                        def res_upgrade_proxy = runCucumberRakeTarget('cucumber:build_validation_upgrade_proxy', true)
                        echo "Upgrade proxy status code: ${res_upgrade_proxy}"
                        sh "exit ${res_upgrade_proxy}"
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }

                /** Clients stages begin **/
                if (params.enable_client_stages) {
                    // Call the minion testing.
                    try {
                        stage('Clients stages') {
                            clientTestingStages(params, muLockSlots, nonMuLockSlots, smokeTestSlots, bootstrapRepoSlots, isNewJenkins, params.must_run_upgrade ? 'smoke' : 'all')
                        }
                    } catch (Exception ex) {
                        println('ERROR: one or more clients have failed')
                        client_stage_result_fail = true
                    }
                }
                /** Clients stages end **/

                /** Products and Salt migration stages begin **/
                try {
                    stage('Products and Salt migration stages') {
                        if (params.must_run_products_and_salt_migration_tests) {
                            clientMigrationStages()
                        } else if (isNewJenkins) {
                            Utils.markStageSkippedForConditional(STAGE_NAME)
                        }
                    }
                } catch (Exception ex) {
                    println('ERROR: one or more migrations have failed')
                    products_and_salt_migration_stage_result_fail = true
                }
                /** Products and Salt migration stages stages end **/

                /** Retail stages begin **/
                stage('Retail: Bootstrap build hosts') {
                    if (params.must_prepare_retail) {
                        parallel(
                                'Init build host sles15sp7': {
                                    stage('Init build host sles15sp7') {
                                        def res_init_buildhost_sles15sp7 = runCucumberRakeTarget('cucumber:build_validation_retail_init_sles15sp7_buildhost', true)
                                        echo "Retail proxy status code: ${res_init_buildhost_sles15sp7}"
                                        sh "exit ${res_init_buildhost_sles15sp7}"
                                    }
                                },
                                'Init build host sles15sp6': {
                                    stage('Init build host sles15sp6') {
                                        def res_init_buildhost_sles15sp6 = runCucumberRakeTarget('cucumber:build_validation_retail_init_sles15sp6_buildhost', true)
                                        echo "Retail proxy status code: ${res_init_buildhost_sles15sp6}"
                                        sh "exit ${res_init_buildhost_sles15sp6}"
                                    }
                                }
                        )
                        stage('Configure retail proxy') {
                            def res_configure_retail_proxy = runCucumberRakeTarget('cucumber:build_validation_retail_configure_proxy', true, null, null, 3000)
                            sh "exit ${res_configure_retail_proxy}"
                        }
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                stage('Retail: Test terminal deployments') {
                    if (params.must_test_retail_terminal) {
                        def nodesHandler = getNodesHandler(params)
                        // Filter the nodeList for items that are terminals
                        // The handler already identifies 'terminal' strings in the state
                        Set<String> terminalsList = nodesHandler.fullNodeList.findAll { it.contains('terminal') }
                                .collect { it.replace('_terminal', '') }
                        echo "Dynamic Terminal List detected from Handler: ${terminalsList}"
                        if (terminalsList.isEmpty()) {
                            error "No terminal modules found in Terraform state!"
                        }
                        // ----- End: Get Terminal List -----

                        def terminal_deployment_testing = [:]
                        terminalsList.each { terminal ->
                            terminal_deployment_testing["${terminal}"] = {
                                stage("Build image for ${terminal}") {
                                    def res_build_image = runCucumberRakeTarget("cucumber:build_validation_retail_build_image_${terminal}", true)
                                    sh "exit ${res_build_image}"
                                }
                                stage("Prepare group and saltboot for ${terminal}") {
                                    def res_prepare_group_saltboot = runCucumberRakeTarget("cucumber:build_validation_retail_prepare_group_saltboot_${terminal}", true)
                                    sh "exit ${res_prepare_group_saltboot}"
                                }
                                stage("Deploy terminal ${terminal}") {
                                    def res_deploy_terminal = runCucumberRakeTarget("cucumber:build_validation_retail_deploy_terminal_${terminal}", true)
                                    sh "exit ${res_deploy_terminal}"
                                }
                            }
                        }
                        parallel terminal_deployment_testing
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                }
                /** Retail stages end **/
            }
            finally {
                stage('Save TF state') {
                    safe.run('deploy-report') { sh "test -f ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py && python3 ${env.WORKSPACE}/results/sumaform/tools/deploy_report/deploy_report.py --folder ${env.WORKSPACE}/results/${env.BUILD_NUMBER} --parallelism ${params.deploy_parallelism ?: 10} || true" }
                    archiveArtifacts artifacts: "results/sumaform/terraform.tfstate, results/sumaform/.terraform/**/*, results/${env.BUILD_NUMBER}/*-timings.jsonl, results/${env.BUILD_NUMBER}/*-deploy-report.txt, results/${env.BUILD_NUMBER}/*-graph.dot.gz"
                }

                stage('Get results') {
                    def result_error = 0
                    if (deployed || !params.must_deploy) {
                        try {
                            runCucumberRakeTarget('cucumber:build_validation_finishing')
                        } catch (Exception ex) {
                            println("ERROR: rake cucumber:build_validation_finishing failed")
                            result_error = 1
                        }
                        try {
                            runCucumberRakeTarget('utils:generate_test_report')
                        } catch (Exception ex) {
                            println("ERROR: rake utils:generate_test_report failed")
                            result_error = 1
                        }
                        safe.run('getresults') { sh "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep getresults" }
                        safe.run('publishHTML') {
                            publishHTML(target: [
                                    allowMissing         : true,
                                    alwaysLinkToLastBuild: false,
                                    keepAll              : true,
                                    reportDir            : "${resultdirbuild}/results/cucumber_report/",
                                    reportFiles          : 'index.html',
                                    reportName           : "Build Validation report"]
                            )
                        }
//                    junit allowEmptyResults: true, testResults: "${junit_resultdir}/*.xml", skipPublishingChecks: true
                    }
                    // Clean up old results
                    safe.run('clean-old-results') { sh "./clean-old-results -r ${resultdir}" }
                    if (hubBuild != null) {
                        hub_stage_result_fail = hubBuild.get().result != 'SUCCESS'
                    }
                    // Fail pipeline if client stages failed
                    if (client_stage_result_fail) {
                        error("Client stage failed")
                    }
                    // Fail pipeline if monitoring stages failed
                    if (monitoring_stage_result_fail) {
                        error("Monitoring stage failed")
                    }
                    // Fail pipeline if products or Salt migration stages failed
                    if (products_and_salt_migration_stage_result_fail) {
                        error("Product or Salt migration stage failed")
                    }
                    // Fail pipeline if retail stages failed
                    if (retail_stage_result_fail) {
                        error("Retail stage failed")
                    }
                    if (hub_stage_result_fail) {
                        error("Hub stage failed")
                    }
                    sh "exit ${result_error}"
                }
            }
        }
    }
}

// Declared as top-level methods (not closures assigned to undeclared vars) so they stay
// resolvable from any method on this script object, including across a pipeline resume -
// closure-valued script bindings have been observed coming back null in that case,
// causing a "No such DSL method" NoSuchMethodError instead of running the timeout.
def withIdleTimeoutOf(int minutes, Closure body) {
    timeout(activity: true, time: minutes, unit: 'MINUTES') { body() }
}

def withIdleTimeout(Closure body) {
    withIdleTimeoutOf(cucumberIdleTimeoutMinutes, body)
}

// Escape single quotes so the value can sit inside a single-quoted shell argument
def shEscape(String value) {
    return value.replace("'", "'\\''")
}

// Single-quote a value for a POSIX shell
def shQuote(String value) {
    return "'" + shEscape(value) + "'"
}

/**
 * Executes a rake command inside the terracumber cucumber step.
 * @param rake_target The full rake target string (e.g., 'cucumber:build_validation_core').
 * @param return_status Boolean to decide if the command should return the exit status.
 * @param disableMinions Optional list of environment variables to unset (for parallel client stages).
 * @param idleTimeoutMinutes Optional inactivity timeout, for the few targets that stay silent longer than the default.
 * @param wallSeconds Optional wall-clock limit, enforced by coreutils timeout (exit 124, or 137 if it had to be killed).
 *                    Do not use Jenkins timeout() for this: stopping one sh step kills every sh step of the same
 *                    workspace (durable-task kills by a workspace-wide cookie), i.e. all parallel branches.
 */
def runCucumberRakeTarget(String rake_target, boolean return_status = false, disableMinions = null, Integer idleTimeoutMinutes = null, Integer wallSeconds = null) {
    // Note: The disableMinions is provided as a space-separated string in the code (e.g., in getNodesHandler(params)),
    // For compatibility with the original structure where getNodesHandler(params).envVariableListToDisable is a string.
    def unset_vars = ""
    if (disableMinions) {
        // If it's a list/set, join it to a string. If it's already a string, use it.
        def list_to_join = disableMinions instanceof String ? disableMinions.split(' ') : disableMinions
        unset_vars = list_to_join ? "unset ${list_to_join.join(' ')}; " : ""
    }

    def wall_prefix = wallSeconds ? "timeout -k 30 -s TERM ${wallSeconds}s " : ""
    def script = """
        ${wall_prefix}./terracumber-cli ${common_params} \\
            --logfile ${resultdirbuild}/testsuite.log \\
            --runstep cucumber \\
            --cucumber-cmd '${unset_vars}${shEscape(env.exports)} cd /root/spacewalk/testsuite; rake ${rake_target}'
    """

    // Remove leading/trailing whitespace and execute
    def final_script = script.stripIndent().trim()

    // Inactivity timeout: kills a cucumber run that has stopped producing output entirely.
    def idleMinutes = idleTimeoutMinutes ?: cucumberIdleTimeoutMinutes
    if (return_status) {
        def status = 1
        withIdleTimeoutOf(idleMinutes) {
            status = sh(script: final_script, returnStatus: true)
        }
        return status
    } else {
        withIdleTimeoutOf(idleMinutes) {
            sh final_script
        }
    }
}

// Develop a function that outlines the various stages of a minion.
// These stages will be executed concurrently.
// phase: 'all' (default), 'prepare' (everything but the smoke tests) or 'smoke' (only the smoke tests), used around the upgrade.
def clientTestingStages(params, muLockSlots, nonMuLockSlots, smokeTestSlots, bootstrapRepoSlots, isNewJenkins, String phase = 'all') {
    if (phase == 'smoke') {
        params = params + [must_add_MU_repositories: false, must_add_non_MU_repositories: false, must_add_keys: false, must_create_bootstrap_repos: false, must_boot_node: false]
    } else if (phase == 'prepare') {
        params = params + [must_run_tests: false]
    }

    // Implement a hash map to store the various stages of nodes.
    def tests = [:]

    // Load JSON matching non MU repositories data (non_MU_channels_tasks_file variable declared at the pipeline description level)
    def json_matching_non_MU_data = readJSON(file: params.non_MU_channels_tasks_file)

    //Get minion list from tofu state list command
    def nodesHandler = getNodesHandler(params)
    if (params.must_run_upgrade && nodesHandler.nodeList.isEmpty()) {
        // parallel with no branches succeeds: without a deployed client the upgrade would not be validated
        error('must_run_upgrade needs at least one deployed client to bootstrap and smoke-test, none of the selected minions is deployed')
    }
    def bootstrap_repository_status = nodesHandler.BootstrapRepositoryStatus
    def required_custom_channel_status = nodesHandler.CustomChannelStatus
    // Construct a stage list for each node.
    nodesHandler.nodeList.each { node ->
        tests["${node}"] = {
            // Generate a temporary list that comprises of all the minions except the one currently undergoing testing.
            // This list is utilized to establish an SSH session exclusively with the minion undergoing testing.
            def temporaryList = nodesHandler.envVariableList.toList() - node.toUpperCase()
            // SLES for SAP 15 features are skipped unless the plain SLES 15 variable is also set (Before hook in env.rb)
            if (node.startsWith('slesforsap15sp')) {
                temporaryList = temporaryList - node.replace('slesforsap', 'sles').toUpperCase()
            }
            def nodeTag = node
            stage("${node}") {
                echo "Testing ${node}"
            }
            stage("Add MUs ${node}") {
                if (params.must_add_MU_repositories) {
                    if (!node.contains('ssh')) {
                        withThrottle(muLockSlots, 5) {
                            echo 'Add custom channels and MU repositories'
                            def res_mu_repos = runCucumberRakeTarget("cucumber:build_validation_add_maintenance_update_repositories_${nodeTag}", true, temporaryList, null, 600)
                            echoHtmlReportPath("build_validation_add_maintenance_update_repositories_${nodeTag}")
                            echo "Custom channels and MU repositories status code: ${res_mu_repos}"
                            if (res_mu_repos != 0) {
                                required_custom_channel_status[node] = 'FAIL'
                                error("Add custom channels and MU repositories failed with status code: ${res_mu_repos}")
                            }
                        }

                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
                // Don't update required_custom_channel_status for minion who needs non MU repositories
                if (!json_matching_non_MU_data.containsKey(node)) {
                    required_custom_channel_status[node] = 'CREATED'
                }
            }
            stage("Add non MU Repositories ${node}") {
                if (params.must_add_non_MU_repositories) {
                    if (!node.contains('ssh')) {
                        // We have this condition inside the stage to see in Jenkins which minion is skipped
                        if (json_matching_non_MU_data.containsKey(node)) {
                            def build_validation_non_MU_script = json_matching_non_MU_data["${node}"]
                            withThrottle(nonMuLockSlots, 1) {
                                withThrottle(muLockSlots, 5) {
                                    echo 'Add non MU Repositories'
                                    def res_non_MU_repositories = runCucumberRakeTarget("cucumber:${build_validation_non_MU_script}", true, temporaryList)
                                    echo "Non MU Repositories status code: ${res_non_MU_repositories}"
                                    echoHtmlReportPath(build_validation_non_MU_script)
                                    if (res_non_MU_repositories != 0) {
                                        required_custom_channel_status[node] = 'FAIL'
                                        error("Add common channels failed with status code: ${res_non_MU_repositories}")
                                    }
                                }
                            }
                        } else if (isNewJenkins) {
                            Utils.markStageSkippedForConditional(STAGE_NAME)
                        }
                    } else if (isNewJenkins) {
                        Utils.markStageSkippedForConditional(STAGE_NAME)
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
                // Don't overwrite required_custom_channel_status variable for minions who don't need non MU repositories ( protect overwrite of add MU fails )
                if (json_matching_non_MU_data.containsKey(node)) {
                    required_custom_channel_status[node] = 'CREATED'
                }
            }
            stage("Add Activation Keys ${node}") {
                // skip this stage for Salt migration minion
                if (params.must_add_keys && !node.contains('salt_migration_minion')) {
                    if (node.contains('sshminion')) {
                        // SSH minion need mandatory custom channel repository. The channel is created during minion stage.
                        // This section wait until minion creates custom channel.
                        def minion_name_without_ssh = node.replaceAll('sshminion', 'minion')
                        println "Waiting for mandatory custom channel for ${node} to be created by ${minion_name_without_ssh}."
                        waitUntil {
                            required_custom_channel_status[minion_name_without_ssh] != 'NOT_CREATED'
                        }
                        if (required_custom_channel_status[minion_name_without_ssh] == 'FAIL') {
                            error("${minion_name_without_ssh} creates mandatory custom channel failed")
                        }
                    }
                    echo 'Add Activation Keys'
                    def res_add_keys = runCucumberRakeTarget("cucumber:build_validation_add_activation_key_${nodeTag}", true, temporaryList)
                    echoHtmlReportPath("build_validation_add_activation_key_${nodeTag}")
                    echo "Add Activation Keys status code: ${res_add_keys}"
                    if (res_add_keys != 0) {
                        bootstrap_repository_status[node] = 'FAIL'
                        error("Add Activation Keys failed with status code: ${res_add_keys}")
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
            }
            stage("Create bootstrap repository ${node}") {
                if (params.must_create_bootstrap_repos) {
                    if (node.contains('sshminion')) {
                        // SSH minion need bootstrap repository. The bootstrap repository is created during minion stage.
                        // This section wait until minion creates bootstrap repository
                        def minion_name_without_ssh = node.replaceAll('sshminion', 'minion')
                        println "Waiting for bootstrap repository creation by ${minion_name_without_ssh} for ${node}."
                        waitUntil {
                            bootstrap_repository_status[minion_name_without_ssh] != 'NOT_CREATED'
                        }
                        if (bootstrap_repository_status[minion_name_without_ssh] == 'FAIL') {
                            error("${minion_name_without_ssh} creates bootstrap repository failed")
                        } else {
                            println "Bootstrap repository available for ${node} "
                        }
                    } else {
                        // Make sure s390 minions create their bootstrap repositories after the x86_64 equivalents to avoid flushing the repository folders.
                        if (node.contains('s390')){
                            def minion_name_without_s390 = node.replaceAll('s390', '')
                            waitUntil {
                                bootstrap_repository_status[minion_name_without_s390] != 'NOT_CREATED'
                            }
                        }
                        // Allow only one node at a time to create bootstrap repository in the manager.
                        withThrottle(bootstrapRepoSlots, 1) {
                            echo 'Create bootstrap repository'
                            def res_create_bootstrap_repository = runCucumberRakeTarget("cucumber:build_validation_create_bootstrap_repository_${nodeTag}", true, temporaryList, null, 320)
                            echoHtmlReportPath("build_validation_create_bootstrap_repository_${nodeTag}")
                            echo "Create bootstrap repository status code: ${res_create_bootstrap_repository}"
                            if (res_create_bootstrap_repository != 0) {
                                bootstrap_repository_status[node] = 'FAIL'
                                error("Create bootstrap repository failed with status code: ${res_create_bootstrap_repository}")
                            }
                        }
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
                bootstrap_repository_status[node] = 'CREATED'
            }
            stage("Bootstrap client ${node}") {
                if (params.must_boot_node) {
                    randomWait()
                    echo 'Bootstrap clients'
                    // Temporarily modify env.exports to include the bootstrap timeout
                    def custom_exports = shEscape("${env.exports} export DEFAULT_TIMEOUT=${env.bootstrap_timeout};")
                    // The helper doesn't easily allow overriding env.exports. For this unique case, we'll keep the logic inline to modify the environment variable within the script block for the special DEFAULT_TIMEOUT.
                    def res_init_clients = 1
                    withIdleTimeout {
                        res_init_clients = sh(script: "./terracumber-cli ${common_params} --logfile ${resultdirbuild}/testsuite.log --runstep cucumber --cucumber-cmd 'unset ${temporaryList.join(' ')}; ${custom_exports} cd /root/spacewalk/testsuite; rake cucumber:build_validation_init_client_${nodeTag}'", returnStatus: true)
                    }
                    echoHtmlReportPath( "build_validation_init_client_${nodeTag}")
                    echo "Init clients status code: ${res_init_clients}"
                    if (res_init_clients != 0) {
                        error("Bootstrap clients failed with status code: ${res_init_clients}")
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
            }
            stage("Run Smoke Tests ${node}") {
                if (params.must_run_tests) {
                    randomWait()
                    withThrottle(smokeTestSlots, 10) {
                        echo 'Run Smoke tests'
                        def res_smoke_tests = runCucumberRakeTarget("cucumber:build_validation_smoke_tests_${nodeTag}", true, temporaryList, null, 7200)
                        echoHtmlReportPath("build_validation_smoke_tests_${nodeTag}")
                        echo "Smoke tests status code: ${res_smoke_tests}"
                        if (res_smoke_tests != 0) {
                            error("Run Smoke tests failed with status code: ${res_smoke_tests}")
                        }
                    }
                } else if (isNewJenkins) {
                    Utils.markStageSkippedForConditional(STAGE_NAME)
                }
            }
        }
    }
    // Once all the stages have been correctly configured, run in parallel
    parallel tests
}

def getNodesHandler(params) {
    // Employ the terraform state list command to generate the list of nodes.
    // Due to the disparity between the node names in the test suite and those in the environment variables of the controller, two separate lists are maintained.
    Set<String> nodeList = new HashSet<String>()
    Set<String> envVar = new HashSet<String>()
    def BootstrapRepositoryStatus = [:]
    def CustomChannelStatus       = [:]
    def modules = sh(script: "cd ${resultdir}/sumaform || exit 1; tofu state list",
            returnStdout: true)
    String[] moduleList = modules.split("\n")
    moduleList.each { line ->
        def parts = line.tokenize(".")
        def nodePart = parts.find { it.contains('minion') || it.contains('client') || it.contains('buildhost') || it.contains('terminal') }
        if (nodePart) {
            // Remove the [0] or any other index suffix
            def cleanNodeName = nodePart.replaceAll(/\[\d+\]/, "")
            nodeList.add(cleanNodeName)
            envVar.add(cleanNodeName.toUpperCase())
        }
    }
    echo ("Check minion to run ${params.minions_to_run}")
    // Convert jenkins minions list parameter to list
    Set<String> nodesToRun = params.minions_to_run.split(/,\s*/)
    // Create a variable with declared nodes on Jenkins side but not deploy and print it
    def notDeployedNode = nodesToRun.findAll { !nodeList.contains(it) }
    println "These minions are declared in jenkins but not deployed! ${notDeployedNode}"
    // Check the difference between the nodes deployed and the nodes declared in Jenkins side
    // This difference will be the nodes to disable
    def disabledNodes = nodeList.findAll { !nodesToRun.contains(it) }
    // Convert this list to cucumber compatible environment variable
    def envVarDisabledNodes = disabledNodes.collect { it.toUpperCase() }
    // Create a node list without the disabled nodes. ( use to configure the client stage )
    def nodeListWithoutDisabledNodes = nodeList - disabledNodes
    // Create a map storing mu synchronization state for each minion.
    // This map is to be sure ssh minions have the MU channel ready.
    for (node in nodeListWithoutDisabledNodes ) {
        BootstrapRepositoryStatus[node] = 'NOT_CREATED'
        CustomChannelStatus[node]       = 'NOT_CREATED'
    }
    // envVariableListToDisable is returned as a space-separated string, as it's used directly in the 'sh' script in 'Sanity check'
    return [nodeList:nodeListWithoutDisabledNodes, fullNodeList: nodeList, envVariableList:envVar, envVariableListToDisable:envVarDisabledNodes.join(' '), CustomChannelStatus:CustomChannelStatus, BootstrapRepositoryStatus:BootstrapRepositoryStatus]
}

// Creates a stage for each product or client migration feature.
// Proceeds to execute them concurrently.
def clientMigrationStages() {
    def migration_tests = [:]

    def features_list = sh(script: "./terracumber-cli ${common_params} --runstep cucumber --cucumber-cmd 'ls -1 /root/spacewalk/testsuite/features/build_validation/migration/'", returnStdout: true)
    String[] migration_features = features_list.split("\n").findAll { it.contains("migration_") }
    // create a stage for each migration feature
    migration_features.each{ feature ->
        def minion = cleanMigrationFeatureName(feature)

        migration_tests["${minion}"] = {
            stage("${minion} migration") {
                def res_minion_migration = runCucumberRakeTarget("cucumber:build_validation_migration_${minion}", true)
                echo "${minion} migration status code: ${res_minion_migration}"
                if (res_minion_migration != 0) {
                    error("Migration test for ${minion} failed with status code: ${res_minion_migration}")
                }
            }
        }
    }
    // run them in parallel
    parallel migration_tests
}

def randomWait() {
    def randomWait = new Random().nextInt(180)
    println "Waiting for ${randomWait} seconds"
    sleep randomWait
}

def nameDisplay(params) {
    def buildLabel = []

    if (params.must_deploy) buildLabel << 'deploy'
    if (params.must_run_core) buildLabel << 'core'
    if (params.must_run_upgrade) buildLabel << 'upgrade'
    if (params.must_sync) buildLabel << 'reposync'

    buildLabel << buildComponentLabel("proxy", params, [
            'must_add_MU_repositories'     : 'AddMU',
            'must_add_keys'                : 'ActKeys',
            'must_create_bootstrap_repos'  : 'CrBoot',
            'must_boot_node'               : 'Boot'
    ], params.enable_proxy_stages)

    buildLabel << buildComponentLabel("monitoring", params, [
            'must_add_MU_repositories'     : 'AddMU',
            'must_add_keys'                : 'ActKeys',
            'must_create_bootstrap_repos'  : 'CrBoot',
            'must_boot_node'               : 'Boot'
    ], params.enable_monitoring_stages)

    buildLabel << buildComponentLabel("client", params, [
            'must_add_MU_repositories'     : 'AddMU',
            'must_add_non_MU_repositories' : 'AddNonMU',
            'must_add_keys'                : 'ActKeys',
            'must_create_bootstrap_repos'  : 'CrBoot',
            'must_boot_node'               : 'Boot',
            'must_run_tests'               : 'Smoke'
    ], params.enable_client_stages)

    if (params.must_run_products_and_salt_migration_tests) buildLabel << 'migration'
    if (params.must_prepare_retail) buildLabel << 'PrepRetail'
    if (params.must_test_retail_terminal) buildLabel << 'TestRetail'

    // Manually filter null/empty items to avoid findAll()
    def filteredLabel = []
    for (item in buildLabel) {
        if (item) {
            filteredLabel << item
        }
    }

    def baseOs = params.base_os ?: ''
    def fullLabel = "${params.product_version_display}${baseOs ? "_${baseOs}" : ""} - ${filteredLabel.join(' ')}"

    if (fullLabel.length() > 160) {
        return "#${env.BUILD_NUMBER} - ${params.product_version_display}${baseOs ? "_${baseOs}" : ""}"
    }
    return fullLabel
}

def buildComponentLabel(component, params, conditionsMap, isEnabled) {
    if (!isEnabled) return null

    def options = []
    for (entry in conditionsMap) {
        if (params.get(entry.key)) {
            options << entry.value
        }
    }
    return options ? "${component}[${options.join(' ')}]" : null
}

// Function to extract the minion name from the migration feature
def cleanMigrationFeatureName(String feature) {
    if (feature.startsWith("migration_")) {
        feature = feature.substring("migration_".length())
    }
    if (feature.endsWith(".feature")) {
        feature = feature.substring(0, feature.length() - ".feature".length())
    }
    return feature
}

/**
 * Fetches the HTML report path from the file exposed via HTTPS on the controller
 * and logs the full HTTPS URL to the job steps.
 * * @param rake_target The rake target (e.g., build_validation_smoke_tests_NODETAG).
 */
def echoHtmlReportPath(String rake_target) {
    // Construct the full URL to the file containing the HTML path
    def path_export_url = "https://${env.controller_hostname}/results/${env.BUILD_NUMBER}/html_paths/${rake_target}_html_path.txt"

    def html_report_path = ''
    try {
        // Use httpRequest to fetch the file content
        def response = httpRequest(url: path_export_url, ignoreSslErrors: true, throwExceptionOnError: true, quiet: true)

        if (response.status == 200) {
            // The content is the full relative path to the HTML report
            html_report_path = response.content.trim()

            // Construct and log the full HTTPS URL for the actual report
            def full_html_url = "https://${env.controller_hostname}/${html_report_path}"
            echo "HTML Report URL: ${full_html_url}"
        } else {
            echo "Warning: Failed to fetch HTML path file. HTTP Status: ${response.status}"
        }
    } catch (Exception e) {
        echo "Error fetching HTML path from ${path_export_url}: ${e.getMessage()}"
    }
}

@NonCPS
def tryAcquireSlot(java.util.concurrent.atomic.AtomicInteger slots, int max) {
    int current = slots.get()
    if (current < max) {
        return slots.compareAndSet(current, current + 1)
    }
    return false
}

@NonCPS
def releaseSlot(java.util.concurrent.atomic.AtomicInteger slots) {
    slots.decrementAndGet()
}

// No Jenkins timeout() here on purpose: when it fires it kills every sh step of the workspace, i.e. all
// parallel branches. Bound the wall-clock time with runCucumberRakeTarget's wallSeconds instead.
def withThrottle(java.util.concurrent.atomic.AtomicInteger slots, int max, Closure body) {
    waitUntil {
        tryAcquireSlot(slots, max)
    }
    try {
        body()
    } finally {
        releaseSlot(slots)
    }
}

return this
