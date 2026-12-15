ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac    = "aa:b2:92:42:00:f0"
    name   = "controller"
    memory = 4096
    vcpu   = 4

    no_auth_registry         = "registry.mgr.suse.de"
    auth_registry            = "registry.mgr.suse.de:5000/cucutest"
    auth_registry_username   = "cucutest"
    auth_registry_password   = "cucusecret"
    server_http_proxy        = "http-proxy.mgr.suse.de:3128"
    custom_download_endpoint = "ftp://minima-mirror-ci-bv.mgr.suse.de:445"
  }
  server_containerized = {
    mac                                       = "aa:b2:92:42:00:f1"
    name                                      = "server"
    image                                     = "slmicro62o"
    string_registry                           = true
    memory                                    = 32768
    vcpu                                      = 8
    main_disk_size                            = 500
    repository_disk_size                      = 0
    database_disk_size                        = 0
    disable_auto_bootstrap                    = false
    disable_auto_channel_sync                 = false
    use_os_released_updates                   = false
    server_mounted_mirror                     = ""
    kubernetes_create_static_var_spacewalk_pv = true
    kubernetes_create_static_var_pgsql_pv     = true
    runtime                                   = "rke2"
    container_registry                        = "registry.suse.de/devel/galaxy/manager/main/mlm-beta-products-sle15/containerfile/suse/multi-linux-manager/5.3/x86_64"
    helm_chart_name                           = "server-helm"
    helm_chart_url                            = "oci://registry.suse.de/devel/galaxy/manager/main/mlm-beta-products-sle15/charts/suse/multi-linux-manager/5.3"
    use_devel_oci                             = true
  }
  proxy_containerized = {
    mac                = "aa:b2:92:42:00:f2"
    name               = "proxy"
    image              = "slmicro62o"
    string_registry    = true
    memory             = 16384
    vcpu               = 2
    main_disk_size     = 200
    runtime            = "rke2"
    container_registry = "registry.suse.de/devel/galaxy/manager/main/mlm-beta-products-sle15/containerfile/suse/multi-linux-manager/5.3/x86_64"
    helm_chart_name    = "proxy-helm"
    helm_chart_url     = "oci://registry.suse.de/devel/galaxy/manager/main/mlm-beta-products-sle15/charts/suse/multi-linux-manager/5.3"
    use_devel_oci      = true
  }

  # Standard Minions
  sles15sp7_minion = {
    mac    = "aa:b2:92:42:00:f6"
    name   = "suse-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_sshminion = {
    mac    = "aa:b2:92:42:00:f8"
    name   = "suse-sshminion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  rocky10_minion = {
    mac    = "aa:b2:92:42:00:fa"
    name   = "rhlike-minion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  ubuntu2404_minion = {
    mac    = "aa:b2:92:42:00:fb"
    name   = "deblike-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_buildhost = {
    mac                   = "aa:b2:92:42:00:fd"
    name                  = "build-host"
    terminal_private_name = "pxeboot"
    terminal_manufacturer = "Intel"
    terminal_product      = "Genuine"
    terminal_private_ip   = 4
  }
  product_version = "head"
  name_prefix     = "mlm-ci-head-rke2-"
  url_prefix      = "https://jenkins.mgr.suse.de/job/manager-Head-dev-acceptance-tests-RKE2"
}
BASE_CONFIGURATIONS = {
  base_core = {
    images             = ["slmicro62o", "opensuse160o", "ubuntu2404o", "sles15sp7o", "rocky10o"]
    pool               = "ssd"
    bridge             = "br0"
    hypervisor         = "suma-01.mgr.suse.de"
    additional_network = "192.168.199.0/24"
  }
}
MAIL_SUBJECT          = "Results Head-RKE2-PRG $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results Head-RKE2-PRG: Environment setup failed"
LOCATION              = "prg2"
