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

provider "libvirt" {
  uri = "qemu+tcp://${var.BASE_CONFIGURATIONS.base_core["hypervisor"]}/system"
}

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

module "base_core" {
  source = "./modules/base"

  cc_username     = var.SCC_USER
  cc_password     = var.SCC_PASSWORD
  product_version = var.PRODUCT_VERSION != null ? var.PRODUCT_VERSION : var.ENVIRONMENT_CONFIGURATION.product_version
  name_prefix     = var.ENVIRONMENT_CONFIGURATION.name_prefix
  use_avahi       = false
  domain          = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].domain
  ssh_key_path    = var.CONTROLLER_PUBLIC_SSH_KEY_PATH
  images = coalesce(try(var.BASE_CONFIGURATIONS.base_core.images, null), [
    "sles12sp5o",
    "sles15sp4o", "sles15sp5o", "sles15sp6o", "sles15sp7o",
    "sles160o", "sles161o", "slesforsap160o", "slesforsap161o",
    "slemicro53-ign", "slemicro54-ign", "slemicro55o",
    "slmicro60o", "slmicro61o", "slmicro62o", "tumbleweedo",
    "almalinux8o", "almalinux9o", "almalinux10o",
    "amazonlinux2023o",
    "centos7o",
    "libertylinux9o", "libertylinux10o",
    "openeuler2403o",
    "oraclelinux9o", "oraclelinux10o",
    "rocky8o", "rocky9o", "rocky10o",
    "ubuntu2204o", "ubuntu2404o", "ubuntu2604o",
    "debian13o", "raspios13o",
    "opensuse160o"
  ])

  mirror            = var.PLATFORM_LOCATION_CONFIGURATION[var.LOCATION].mirror
  use_mirror_images = true
  testsuite         = true

  provider_settings = {
    pool               = var.BASE_CONFIGURATIONS.base_core["pool"]
    bridge             = var.BASE_CONFIGURATIONS.base_core["bridge"]
    additional_network = var.BASE_CONFIGURATIONS.base_core["additional_network"]
  }
}

# Keeps resources from existing state after the module label rename (safe no-op without prior state).
moved {
  from = module.build_validation_module
  to   = module.test_environment_module
}

module "test_environment_module" {
  source = "./modules/test_environment"

  providers = {
    libvirt.host_old_sle = libvirt
    libvirt.host_new_sle = libvirt
    libvirt.host_rhlike  = libvirt
    libvirt.host_deblike = libvirt
    libvirt.host_retail  = libvirt
    libvirt.host_arm     = libvirt.host_arm
    libvirt.host_ppc     = libvirt.host_ppc
    feilong              = feilong
  }

  module_base_configurations = {
    default = module.base_core.configuration
  }

  # --- VARIABLES ---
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
