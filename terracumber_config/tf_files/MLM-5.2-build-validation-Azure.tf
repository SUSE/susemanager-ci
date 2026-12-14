// Mandatory variables for terracumber
variable "URL_PREFIX" {
  type    = string
  default = "https://jenkins.mgr.suse.de/job/manager-5.2-qe-build-validation-Azure/"
}

// Not really used as this is for --runall parameter, and we run cucumber step by step
variable "CUCUMBER_COMMAND" {
  type    = string
  default = "export PRODUCT='SUSE-Manager' && run-testsuite"
}

variable "CUCUMBER_GITREPO" {
  type    = string
  default = "https://github.com/SUSE/spacewalk.git"
}

variable "CUCUMBER_BRANCH" {
  type    = string
  default = "Manager-5.2"
}

variable "CUCUMBER_RESULTS" {
  type    = string
  default = "/root/spacewalk/testsuite"
}

variable "MAIL_SUBJECT" {
  type    = string
  default = "Results Manager5.2-Azure-BV $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
}

variable "MAIL_TEMPLATE" {
  type    = string
  default = "../mail_templates/mail-template-jenkins.txt"
}

variable "MAIL_SUBJECT_ENV_FAIL" {
  type    = string
  default = "Results Manager5.2-Azure-BV: Environment setup failed"
}

variable "MAIL_TEMPLATE_ENV_FAIL" {
  type    = string
  default = "../mail_templates/mail-template-jenkins-env-fail.txt"
}

variable "MAIL_FROM" {
  type    = string
  default = "galaxy-noise@suse.de"
}

variable "MAIL_TO" {
  type    = string
  default = "galaxy-noise@suse.de"
}

variable "GIT_USER" {
  type    = string
  default = null // Not needed for master, as it is public
}

variable "GIT_PASSWORD" {
  type    = string
  default = null // Not needed for master, as it is public
}

// sumaform specific variables
variable "LOCATION" {
  type = string
}

// Existing resource group of the shared infrastructure, where the environment is deployed too
variable "RESOURCE_GROUP_NAME" {
  type = string
}

// Prefix of the shared infrastructure deployed by azure_infra.tf (manager-build-validation-Azure-infra)
variable "INFRA_NAME_PREFIX" {
  type    = string
  default = "mlm-bv-azure-"
}

// Private address of the Azure mirror deployed by azure_infra.tf (see the description of the last manager-build-validation-Azure-infra build).
// Required: without it BYOS repositories fall back to dist.suse.de/ibs, unreachable from Azure
variable "MIRROR" {
  type = string
  validation {
    condition     = var.MIRROR != ""
    error_message = "MIRROR is required: dist.suse.de is not reachable from Azure."
  }
}

variable "NAME_PREFIX" {
  type = string
}

variable "KEY_FILE" {
  type    = string
  default = "/home/jenkins/.ssh/testing-suma.pem"
}

// Public half of KEY_FILE, installed on the instances
variable "PUBLIC_KEY_FILE" {
  type = string
}

variable "SCC_USER" {
  type    = string
  default = null
}

variable "SCC_PASSWORD" {
  type    = string
  default = null
}

variable "SLES_REGISTRATION_CODE" {
  type    = string
  default = null
}

variable "ARCHITECTURE" {
  description = "Server and Proxy architecture: x86_64 or arm64"
  type        = string
  default     = "x86_64"
}

variable "SERVER_ADDITIONAL_REPOS" {
  type        = map(string)
  description = "extra server repositories in the form {label = \"url\"}"
  default     = {}
}

variable "PROXY_ADDITIONAL_REPOS" {
  type        = map(string)
  description = "extra proxy repositories in the form {label = \"url\"}"
  default     = {}
}

variable "ENVIRONMENT_CONFIGURATION" {
  description = "Environment declaration"
}

locals {
  empty_minion_config = { ids = [], hostnames = [], macaddrs = [], private_macs = [], ipaddrs = [] }
  empty_proxy_config  = { hostname = null }
}

// The subscription is taken from ARM_SUBSCRIPTION_ID.
// No resource provider registration: it needs subscription-wide permissions, and Microsoft.Compute and Microsoft.Network are registered already
provider "azurerm" {
  features {}
  resource_provider_registrations = "none"
}

// Look up the subnets and the bastion created by azure_infra.tf
data "azurerm_subnet" "infra" {
  for_each             = toset(["public", "private", "private-additional"])
  name                 = "${var.INFRA_NAME_PREFIX}${each.key}-sn"
  virtual_network_name = "${var.INFRA_NAME_PREFIX}network"
  resource_group_name  = var.RESOURCE_GROUP_NAME
}

data "azurerm_public_ip" "bastion" {
  name                = "${var.INFRA_NAME_PREFIX}bastion-pubIP0"
  resource_group_name = var.RESOURCE_GROUP_NAME
}

module "base" {
  source      = "./modules/base"
  cc_username = var.SCC_USER
  cc_password = var.SCC_PASSWORD
  name_prefix = var.NAME_PREFIX
  mirror      = var.MIRROR
  testsuite   = true
  use_avahi   = false
  // The sumaform default ~/.ssh/id_ed25519.pub does not exist on Jenkins agents: hosts get the controller key per module
  ssh_key_path = null
  provider_settings = {
    location            = var.LOCATION
    resource_group_name = var.RESOURCE_GROUP_NAME
    key_file            = var.KEY_FILE
    public_key_location = var.PUBLIC_KEY_FILE

    create_network               = false
    public_subnet_id             = data.azurerm_subnet.infra["public"].id
    private_subnet_id            = data.azurerm_subnet.infra["private"].id
    private_additional_subnet_id = data.azurerm_subnet.infra["private-additional"].id
    bastion_host                 = data.azurerm_public_ip.bastion.ip_address
  }
}

module "server" {
  source               = "./modules/server_containerized"
  base_configuration   = module.base.configuration
  mirror_nfs_server    = false
  name                 = var.ENVIRONMENT_CONFIGURATION.server_containerized.name
  image                = var.ARCHITECTURE == "arm64" ? "smlm-server-52-arm64-byos" : "smlm-server-52-byos"
  main_disk_size       = 100
  repository_disk_size = 1000
  database_disk_size   = 0
  // Azure has only BYOS SMLM images: the server is not registered to SCC and takes its product repositories from the Azure mirror (MIRROR)
  product_version = "5.2-released"

  auto_accept                    = false
  monitored                      = false
  disable_firewall               = false
  allow_postgres_connections     = false
  skip_changelog_import          = false
  mgr_sync_autologin             = false
  create_sample_channel          = false
  create_sample_activation_key   = false
  create_sample_bootstrap_script = false
  publish_private_ssl_key        = false
  use_os_released_updates        = false
  disable_download_tokens        = false
  large_deployment               = false
  provision                      = true
  ssh_key_path                   = "./salt/controller/id_ed25519.pub"

  additional_repos = var.SERVER_ADDITIONAL_REPOS
}

module "proxy_containerized" {
  count                   = lookup(var.ENVIRONMENT_CONFIGURATION, "proxy_containerized", null) != null ? 1 : 0
  source                  = "./modules/proxy_containerized"
  base_configuration      = module.base.configuration
  server_configuration    = module.server.configuration
  name                    = var.ENVIRONMENT_CONFIGURATION.proxy_containerized.name
  image                   = var.ARCHITECTURE == "arm64" ? "smlm-proxy-52-arm64-byos" : "smlm-proxy-52-byos"
  provision               = false
  product_version         = "5.2-released"
  auto_configure          = false
  use_os_released_updates = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"

  additional_repos = var.PROXY_ADDITIONAL_REPOS
}

module "sles15sp7_minion" {
  source                  = "./modules/minion"
  count                   = lookup(var.ENVIRONMENT_CONFIGURATION, "sles15sp7_minion", null) != null ? 1 : 0
  base_configuration      = module.base.configuration
  name                    = var.ENVIRONMENT_CONFIGURATION.sles15sp7_minion.name
  image                   = "sles15sp7o"
  server_configuration    = module.server.configuration
  sles_registration_code  = var.SLES_REGISTRATION_CODE
  auto_connect_to_master  = false
  use_os_released_updates = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"
  provider_settings = {
    vm_size = "Standard_B2s"
  }
}

module "sles15sp7_sshminion" {
  source                  = "./modules/sshminion"
  count                   = lookup(var.ENVIRONMENT_CONFIGURATION, "sles15sp7_sshminion", null) != null ? 1 : 0
  base_configuration      = module.base.configuration
  name                    = var.ENVIRONMENT_CONFIGURATION.sles15sp7_sshminion.name
  image                   = "sles15sp7o"
  sles_registration_code  = var.SLES_REGISTRATION_CODE
  use_os_released_updates = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"
  provider_settings = {
    vm_size = "Standard_B2s"
  }
}

// Azure Marketplace RHEL image (pay-as-you-go, repositories from RHUI)
module "rhel9_minion" {
  source                  = "./modules/minion"
  count                   = lookup(var.ENVIRONMENT_CONFIGURATION, "rhel9_minion", null) != null ? 1 : 0
  base_configuration      = module.base.configuration
  name                    = var.ENVIRONMENT_CONFIGURATION.rhel9_minion.name
  image                   = "rhel9"
  server_configuration    = module.server.configuration
  auto_connect_to_master  = false
  use_os_released_updates = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"
  provider_settings = {
    vm_size = "Standard_B2s"
  }
}

module "controller" {
  source             = "./modules/controller"
  name               = "controller"
  base_configuration = module.base.configuration
  provider_settings = {
    vm_size = "Standard_F4s_v2"
  }

  swap_file_size            = null
  no_mirror                 = true
  is_using_build_image      = false
  is_using_scc_repositories = false
  // Cucumber repository configuration for the controller
  git_username = var.GIT_USER
  git_password = var.GIT_PASSWORD
  git_repo     = var.CUCUMBER_GITREPO
  branch       = var.CUCUMBER_BRANCH

  server_configuration = module.server.configuration
  proxy_configuration  = length(module.proxy_containerized) > 0 ? module.proxy_containerized[0].configuration : local.empty_proxy_config

  sles15sp7_minion_configuration    = length(module.sles15sp7_minion) > 0 ? module.sles15sp7_minion[0].configuration : local.empty_minion_config
  sles15sp7_sshminion_configuration = length(module.sles15sp7_sshminion) > 0 ? module.sles15sp7_sshminion[0].configuration : local.empty_minion_config
  rhel9_minion_configuration        = length(module.rhel9_minion) > 0 ? module.rhel9_minion[0].configuration : local.empty_minion_config
}

output "bastion_public_name" {
  value = lookup(module.base.configuration, "bastion_host", null)
}

output "configuration" {
  sensitive = true
  value = {
    controller = module.controller.configuration
    server     = module.server.configuration
    bastion = {
      hostname = lookup(module.base.configuration, "bastion_host", null)
    }
  }
}
