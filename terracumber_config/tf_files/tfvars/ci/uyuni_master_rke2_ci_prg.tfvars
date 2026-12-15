ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac    = "aa:b2:93:01:00:10"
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
    mac                                       = "aa:b2:93:01:00:11"
    name                                      = "server"
    image                                     = "tumbleweedo"
    string_registry                           = true
    memory                                    = 32768
    vcpu                                      = 8
    main_disk_size                            = 60
    repository_disk_size                      = 250
    database_disk_size                        = 60
    disable_auto_bootstrap                    = false
    disable_auto_channel_sync                 = false
    use_os_released_updates                   = false
    server_mounted_mirror                     = ""
    kubernetes_create_static_var_spacewalk_pv = true
    kubernetes_create_static_var_pgsql_pv     = true
    runtime                                   = "rke2"
    container_registry                        = "registry.opensuse.org/systemsmanagement/uyuni/master/containerfile/uyuni"
    helm_chart_name                           = "server-helm"
    helm_chart_url                            = "oci://registry.opensuse.org/systemsmanagement/uyuni/master/charts/uyuni"
    use_devel_oci                             = true
  }
  proxy_containerized = {
    mac                = "aa:b2:93:01:00:12"
    name               = "proxy"
    image              = "tumbleweedo"
    string_registry    = true
    memory             = 16384
    vcpu               = 2
    main_disk_size     = 200
    runtime            = "rke2"
    container_registry = "registry.opensuse.org/systemsmanagement/uyuni/master/containerfile/uyuni"
    helm_chart_name    = "proxy-helm"
    helm_chart_url     = "oci://registry.opensuse.org/systemsmanagement/uyuni/master/charts/uyuni"
    use_devel_oci      = true
  }

  # Standard Minions
  tumbleweed_minion = {
    mac    = "aa:b2:93:01:00:16"
    name   = "suse-minion"
    memory = 2048
    vcpu   = 2
  }
  tumbleweed_sshminion = {
    mac    = "aa:b2:93:01:00:18"
    name   = "suse-sshminion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  rocky10_minion = {
    mac    = "aa:b2:93:01:00:1a"
    name   = "rhlike-minion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  ubuntu2404_minion = {
    mac    = "aa:b2:93:01:00:1b"
    name   = "deblike-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_buildhost = {
    mac                   = "aa:b2:93:01:00:1d"
    name                  = "build-host"
    terminal_private_name = "pxeboot"
    terminal_manufacturer = "Intel"
    terminal_product      = "Genuine"
    terminal_private_ip   = 4
  }
  product_version = "uyuni-master"
  name_prefix     = "uyuni-ci-master-rke2-"
  url_prefix      = "https://jenkins.mgr.suse.de/job/uyuni-master-dev-acceptance-tests-RKE2"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "ssd"
    bridge             = "br0"
    hypervisor         = "suma-01.mgr.suse.de"
    additional_network = "192.168.202.0/24"
    images             = ["tumbleweedo", "opensuse160o", "sles15sp7o", "rocky10o", "ubuntu2404o"]
  }
}
MAIL_SUBJECT          = "Results Uyuni-Master RKE2 $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results Uyuni-Master RKE2: Environment setup failed"
LOCATION              = "prg2"
