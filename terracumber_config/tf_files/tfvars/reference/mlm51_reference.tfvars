ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac    = "aa:b2:93:01:01:20"
    name   = "controller"
    memory = 4096
    vcpu   = 4
  }
  server_containerized = {
    mac                       = "aa:b2:93:01:01:21"
    name                      = "server"
    image                     = "slmicro61o"
    string_registry           = true
    memory                    = 32768
    vcpu                      = 8
    main_disk_size            = 500
    repository_disk_size      = 0
    database_disk_size        = 0
    disable_auto_bootstrap    = false
    disable_auto_channel_sync = false
    use_os_released_updates   = false
    server_mounted_mirror     = ""
  }
  server2_containerized = {
    mac                 = "aa:b2:93:01:01:23"
    name                = "prh1"
    image               = "slmicro61o"
    string_registry     = true
    deploy_hub_api      = false
    skip_server_install = true
    use_mirror          = false
  }
  proxy_containerized = {
    mac             = "aa:b2:93:01:01:22"
    name            = "proxy"
    image           = "slmicro61o"
    string_registry = true
    memory          = 2048
    vcpu            = 2
    main_disk_size  = 200
  }

  # Standard Minions
  sles15sp7_minion = {
    mac    = "aa:b2:93:01:01:26"
    name   = "suse-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_sshminion = {
    mac    = "aa:b2:93:01:01:28"
    name   = "suse-sshminion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  rocky10_minion = {
    mac    = "aa:b2:93:01:01:2a"
    name   = "rhlike-minion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  ubuntu2404_minion = {
    mac    = "aa:b2:93:01:01:2b"
    name   = "deblike-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_buildhost = {
    mac                   = "aa:b2:93:01:01:2d"
    name                  = "build-host"
    terminal_private_name = "pxeboot"
    terminal_manufacturer = "Intel"
    terminal_product      = "Genuine"
    terminal_private_ip   = 4
  }
  product_version = "5.1-nightly"
  name_prefix     = "mlm-ref-51-"
  url_prefix      = "https://jenkins.mgr.suse.de/job/manager-5.1-infra-reference"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "ssd"
    bridge             = "br0"
    hypervisor         = "suma-02.mgr.suse.de"
    additional_network = "192.168.151.0/24"
  }
}
MAIL_SUBJECT          = "Results 5.1-PRG reference $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results 5.1-PRG reference: Environment setup failed"
LOCATION              = "prg2"
