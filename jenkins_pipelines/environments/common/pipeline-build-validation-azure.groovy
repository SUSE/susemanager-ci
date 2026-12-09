// Deploys a SUSE Multi-Linux Manager server, proxy and minions to Azure, into the shared infrastructure
// (virtual network, bastion) created by manager-build-validation-Azure-infra.
// The hosts are private: they are provisioned through the bastion.
def run(params) {
    if (load('jenkins_pipelines/environments/common/helpers/quiet-window.groovy').skipIfQuiet(manualWindow: 'MON 00:00-MON 05:00')) { return }
    def safe = load('jenkins_pipelines/environments/common/helpers/safe-step.groovy')
    ansiColor('xterm') {
        timestamps {
            env.resultdir = "${WORKSPACE}/results"
            env.resultdirbuild = "${resultdir}/${BUILD_NUMBER}"
            def azure_dir = "${resultdir}/sumaform-azure"

            // SCC credentials and registration codes (TF_VAR_* exports) of the sumaform-secrets credential, sourced from a temporary file
            def credInit = 'set +x; credFile=$(mktemp); echo "$SECRET_CONTENT" > "${credFile}"; chmod 600 "${credFile}"; . "${credFile}"; rm -f "${credFile}"; set -x'
            def withCreds = { Closure body ->
                withCredentials([string(credentialsId: 'sumaform-secrets', variable: 'SECRET_CONTENT')]) { body() }
            }
            // Exports the ARM_* variables of the azure-secrets credential without echoing them: set -a exports plain KEY=value lines too
            def azInit = 'set +x; set -a; . "${AZURE_SECRETS_FILE}"; set +a; set -x'

            def common_params = "--outputdir ${resultdir} --tf susemanager-ci/terracumber_config/tf_files/${params.tf_file} --gitfolder ${azure_dir} --terraform-bin ${params.bin_path}"
            if (params.deploy_parallelism) {
                common_params = "${common_params} --parallelism ${params.deploy_parallelism}"
            }

            // Destroy what the last deployment created on this agent, using the state and tfvars it left in the workspace.
            // The shared infrastructure is not part of this state and is kept.
            if (params.destroy_environment) {
                if (!params.confirm_destroy) {
                    error("destroy_environment requires confirm_destroy to be checked too")
                }
                stage('Destroy environment') {
                    if (!fileExists("${azure_dir}/terraform.tfstate")) {
                        error("No terraform state in ${azure_dir} on this agent: nothing to destroy")
                    }
                    withCreds {
                        sh "${credInit}; ${azInit}; cd ${azure_dir}; ${params.bin_path} init; ${params.bin_path} destroy -auto-approve"
                    }
                    sh "rm -rf ${azure_dir}"
                    currentBuild.description = "environment destroyed"
                }
                return
            }

            try {
                stage('Clone terracumber, susemanager-ci and sumaform') {
                    sh "mkdir -p ${resultdir}"
                    git url: params.terracumber_gitrepo, branch: params.terracumber_ref
                    dir("susemanager-ci") {
                        checkout scm
                    }
                    sh "./terracumber-cli ${common_params} --gitrepo ${params.sumaform_gitrepo} --gitref ${params.sumaform_ref} --runstep gitsync --sumaform-backend azure"
                }

                stage('Deploy Azure') {
                    // Azure installs the public half of key_file on the instances
                    def public_key_file = "${azure_dir}/key_file.pub"
                    sh "ssh-keygen -y -f ${params.key_file} > ${public_key_file}"
                    def NAME_PREFIX = env.JOB_NAME.toLowerCase().replace('.', '-')
                    writeFile file: "${azure_dir}/terraform.tfvars", encoding: "UTF-8", text:
                            "LOCATION = \"${params.azure_location}\"\n" +
                            "RESOURCE_GROUP_NAME = \"${params.resource_group_name}\"\n" +
                            "NAME_PREFIX = \"${NAME_PREFIX}-\"\n" +
                            "INFRA_NAME_PREFIX = \"${params.infra_name_prefix}\"\n" +
                            "MIRROR = \"${params.mirror_hostname?.trim() ?: ''}\"\n" +
                            "KEY_FILE = \"${params.key_file}\"\n" +
                            "PUBLIC_KEY_FILE = \"${public_key_file}\"\n"
                    // Keep only the selected minions of the deployment tfvars
                    def scriptArgs = " --output ${azure_dir}/terraform.tfvars"
                    scriptArgs += " --merge-files ${azure_dir}/terraform.tfvars ${params.deployment_tfvars}"
                    scriptArgs += " --clean --keep-resources ${params.minions_to_run.split(/,\s*/).join(' ')}"
                    sh "python3 ${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/tf_vars_generator/prepare_tfvars.py ${scriptArgs}"
                    // Every run deploys fresh hosts: virtual machines and data disks are recreated
                    withCreds {
                        sh "${credInit}; ${azInit}; export TERRAFORM=${params.bin_path}; export TERRAFORM_PLUGINS=${params.bin_plugins_path}; ./terracumber-cli ${common_params} --logfile ${resultdirbuild}/sumaform-azure.log --init --taint '.*(azurerm_linux_virtual_machine|azurerm_managed_disk).*' --runstep provision --sumaform-backend azure"
                    }
                }

                def server_hostname = sh(script: "jq -r '.outputs.server_private_name.value' ${azure_dir}/terraform.tfstate", returnStdout: true).trim()
                def bastion_hostname = sh(script: "jq -r '.outputs.bastion_public_name.value' ${azure_dir}/terraform.tfstate", returnStdout: true).trim()
                currentBuild.description = "server: ${server_hostname}<br>bastion: ${bastion_hostname}"
            }
            finally {
                stage('Save TF state') {
                    archiveArtifacts artifacts: "results/sumaform-azure/terraform.tfstate, results/sumaform-azure/.terraform/**/*", allowEmptyArchive: true
                }
                stage('Clean up old results') {
                    safe.run('clean-old-results') { sh "./clean-old-results -r ${resultdir}" }
                }
            }
        }
    }
}

return this
