terraform {
  required_version = ">= 1.6.0"
  required_providers {
    libvirt = {
      source  = "dmacvicar/libvirt"
      version = "0.8.3"
    }
    feilong = {
      source  = "bischoff/feilong"
      version = "0.0.10"
    }
  }
}

# Core Hypervisor
provider "libvirt" {
  uri = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_core.hypervisor}/system"
}

# Old SLE Host
provider "libvirt" {
  alias = "host_old_sle_rhlike"
  uri   = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_old_sle.hypervisor}/system"
}

# New SLE Host
provider "libvirt" {
  alias = "host_new_sle"
  uri   = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_new_sle.hypervisor}/system"
}

# Retail/Infrastructure Host
provider "libvirt" {
  alias = "host_retail"
  uri   = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_retail.hypervisor}/system"
}

# Debian/Ubuntu Host
provider "libvirt" {
  alias = "host_deblike"
  uri   = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_deblike.hypervisor}/system"
}

# ARM Host
provider "libvirt" {
  alias = "host_arm"
  uri   = "qemu+tcp://suma-arm.mgr.suse.de/system"
}

provider "libvirt" {
  alias = "host_ppc"
  uri   = "qemu+tcp://suma-ppc.mgr.suse.de/system"
}

provider "feilong" {
  connector   = "https://feilong.mgr.suse.de"
  admin_token = var.ZVM_ADMIN_TOKEN
  local_user  = var.S390_LOCAL_USER
}

# Base Core : Core Infra + Main Testsuite images
module "base_core" {
  source = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_core.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool   = var.BASE_CONFIGURATIONS.base_core.pool
    bridge = var.BASE_CONFIGURATIONS.base_core.bridge
  }
}

# Base Old SLE : SLES 12
module "base_old_sle" {
  providers = { libvirt = libvirt.host_old_sle_rhlike }
  source    = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_old_sle.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool   = var.BASE_CONFIGURATIONS.base_old_sle.pool
    bridge = var.BASE_CONFIGURATIONS.base_old_sle.bridge
  }
}

# Base RedHat : EL and Liberty
module "base_rhlike" {
  providers = { libvirt = libvirt.host_old_sle_rhlike }
  source    = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_rhlike.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool   = var.BASE_CONFIGURATIONS.base_rhlike.pool
    bridge = var.BASE_CONFIGURATIONS.base_rhlike.bridge
  }
}

# Base New SLE : SLES 15 + SLES 16 + SL(E) Micro
module "base_new_sle" {
  providers = { libvirt = libvirt.host_new_sle }
  source    = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_new_sle.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool   = var.BASE_CONFIGURATIONS.base_new_sle.pool
    bridge = var.BASE_CONFIGURATIONS.base_new_sle.bridge
  }
}

module "base_retail" {
  providers = { libvirt = libvirt.host_retail }
  source    = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_retail.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool               = var.BASE_CONFIGURATIONS.base_retail.pool
    bridge             = var.BASE_CONFIGURATIONS.base_retail.bridge
    additional_network = var.BASE_CONFIGURATIONS.base_retail.additional_network
  }
}

# Base Deb-like minions
module "base_deblike" {
  providers = { libvirt = libvirt.host_deblike }
  source    = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain

  images = var.BASE_CONFIGURATIONS.base_deblike.images

  ssh_key_path      = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool   = var.BASE_CONFIGURATIONS.base_deblike.pool
    bridge = var.BASE_CONFIGURATIONS.base_deblike.bridge
  }
}

# Keeps resources from existing state after the module label rename (safe no-op without prior state).
moved {
  from = module.build_validation_module
  to   = module.test_environment_module
}

module "test_environment_module" {
  source = "./modules/test_environment"

  # --- PROVIDER MAPPING ---
  # Plug the specific hardware providers into the logic slots
  providers = {
    libvirt.host_old_sle = libvirt.host_old_sle_rhlike
    libvirt.host_new_sle = libvirt.host_new_sle
    libvirt.host_rhlike  = libvirt.host_old_sle_rhlike
    libvirt.host_deblike = libvirt.host_deblike
    libvirt.host_retail  = libvirt.host_retail
    libvirt.host_arm     = libvirt.host_arm
    libvirt.host_ppc     = libvirt.host_ppc
    feilong              = feilong
  }

  # --- BASE MAPPING ---
  # Map roles to the specific distributed bases
  module_base_configurations = {
    default = module.base_core.configuration
    old_sle = module.base_old_sle.configuration
    new_sle = module.base_new_sle.configuration
    rhlike  = module.base_rhlike.configuration
    deblike = module.base_deblike.configuration
    retail  = module.base_retail.configuration
  }

  environment_configuration       = var.ENVIRONMENT_CONFIGURATION
  base_configurations             = var.BASE_CONFIGURATIONS
  platform_location_configuration = var.PLATFORM_LOCATION_CONFIGURATION
  location                        = var.LOCATION
  product_version                 = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version

  scc_user         = var.SCC_USER
  scc_password     = var.SCC_PASSWORD
  scc_ptf_user     = var.SCC_PTF_USER
  scc_ptf_password = var.SCC_PTF_PASSWORD
  zvm_admin_token  = var.ZVM_ADMIN_TOKEN
  s390_local_user  = var.S390_LOCAL_USER

  git_user         = var.GIT_USER
  git_password     = var.GIT_PASSWORD
  cucumber_gitrepo = var.CUCUMBER_GITREPO
  cucumber_branch  = var.CUCUMBER_BRANCH

  server_container_registry                 = var.SERVER_CONTAINER_REGISTRY
  server_container_image                    = var.SERVER_CONTAINER_IMAGE
  server_additional_repos                   = var.SERVER_ADDITIONAL_REPOS
  server_additional_repos_transactional     = var.SERVER_ADDITIONAL_REPOS_TRANSACTIONAL
  server_additional_repos_non_transactional = var.SERVER_ADDITIONAL_REPOS_NON_TRANSACTIONAL
  proxy_container_registry                  = var.PROXY_CONTAINER_REGISTRY
  proxy_additional_repos                    = var.PROXY_ADDITIONAL_REPOS
  proxy_additional_repos_transactional      = var.PROXY_ADDITIONAL_REPOS_TRANSACTIONAL
  proxy_additional_repos_non_transactional  = var.PROXY_ADDITIONAL_REPOS_NON_TRANSACTIONAL
  base_os                                   = var.BASE_OS
  hypervisor_private_ssh_key_path           = var.HYPERVISOR_PRIVATE_SSH_KEY_PATH
  controller_private_ssh_key_path           = var.CONTROLLER_PRIVATE_SSH_KEY_PATH
  controller_public_ssh_key_path            = var.CONTROLLER_PUBLIC_SSH_KEY_PATH

  # Containerized server sizing and behavior, overridable from server_containerized in ENVIRONMENT_CONFIGURATION
  server_containerized_memory                    = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.memory, 40960)
  server_containerized_vcpu                      = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.vcpu, 10)
  server_containerized_main_disk_size            = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.main_disk_size, 100)
  server_containerized_repository_disk_size      = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.repository_disk_size, 3333)
  server_containerized_database_disk_size        = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.database_disk_size, 300)
  server_containerized_disable_auto_bootstrap    = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.disable_auto_bootstrap, true)
  server_containerized_disable_auto_channel_sync = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.disable_auto_channel_sync, true)
  server_containerized_use_os_released_updates   = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.use_os_released_updates, true)
  # null = location default mirror, "" = no mirror
  server_containerized_server_mounted_mirror = try(var.ENVIRONMENT_CONFIGURATION.server_containerized.server_mounted_mirror, null)
}


output "configuration" {
  sensitive = true
  value = {
    controller = module.test_environment_module.configuration.controller
    server     = module.test_environment_module.configuration.server_configuration
  }
}
