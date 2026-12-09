variable "LOCATION" {
  type = string
}

// Existing resource group of the shared infrastructure, where the environment is deployed too
variable "RESOURCE_GROUP_NAME" {
  type = string
}

// Prefix of the shared infrastructure deployed by azure_infra.tf (manager-build-validation-Azure-infra)
variable "INFRA_NAME_PREFIX" {
  type = string
  default = "mlm-bv-azure-"
}

// Private address of the Azure mirror deployed by azure_infra.tf (see the description of the last manager-build-validation-Azure-infra build), empty for no mirror
variable "MIRROR" {
  type = string
  default = ""
}

variable "NAME_PREFIX" {
  type = string
}

variable "KEY_FILE" {
  type = string
  default = "/home/jenkins/.ssh/testing-suma.pem"
}

// Public half of KEY_FILE, installed on the instances
variable "PUBLIC_KEY_FILE" {
  type = string
}

variable "SCC_USER" {
  type = string
  default = null
}

variable "SCC_PASSWORD" {
  type = string
  default = null
}

variable "SLES_REGISTRATION_CODE" {
  type = string
  default = null
}

variable "ENVIRONMENT_CONFIGURATION" {
  description = "Environment declaration"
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
  source             = "./modules/base"
  cc_username        = var.SCC_USER
  cc_password        = var.SCC_PASSWORD
  name_prefix        = var.NAME_PREFIX
  mirror             = var.MIRROR != "" ? var.MIRROR : null
  testsuite          = true
  use_avahi          = false
  // The sumaform default ~/.ssh/id_ed25519.pub does not exist on Jenkins agents: hosts get the controller key per module
  ssh_key_path       = null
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
  image                = "smlm-server-52-byos"
  main_disk_size       = 100
  repository_disk_size = 1000
  database_disk_size   = 0
  // Azure has only BYOS SMLM images: the server is not registered to SCC and takes its product repositories from the Azure mirror (MIRROR)
  product_version      = "5.2-released"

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
  install_salt_bundle            = false
  ssh_key_path                   = "./salt/controller/id_ed25519.pub"
}

module "proxy_containerized" {
  count                   = lookup(var.ENVIRONMENT_CONFIGURATION, "proxy_containerized", null) != null ? 1 : 0
  source                  = "./modules/proxy_containerized"
  base_configuration      = module.base.configuration
  server_configuration    = module.server.configuration
  name                    = var.ENVIRONMENT_CONFIGURATION.proxy_containerized.name
  image                   = "smlm-proxy-52-byos"
  provision               = false
  product_version         = "5.2-released"
  auto_configure          = false
  use_os_released_updates = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"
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
  install_salt_bundle     = false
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
  install_salt_bundle     = false
  ssh_key_path            = "./salt/controller/id_ed25519.pub"
  provider_settings = {
    vm_size = "Standard_B2s"
  }
}

output "bastion_public_name" {
  value = lookup(module.base.configuration, "bastion_host", null)
}

output "server_private_name" {
  value = module.server.configuration.hostname
}
