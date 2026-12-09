ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac    = "aa:b2:93:01:00:e0"
    name   = "controller"
    memory = 4096
    vcpu   = 4
  }
  server_containerized = {
    mac                       = "aa:b2:93:01:00:e1"
    name                      = "server"
    image                     = "tumbleweedo"
    string_registry           = true
    memory                    = 32768
    vcpu                      = 8
    main_disk_size            = 40
    repository_disk_size      = 500
    database_disk_size        = 60
    disable_auto_bootstrap    = false
    disable_auto_channel_sync = false
    use_os_released_updates   = false
    server_mounted_mirror     = ""
  }
  server2_containerized = {
    mac                 = "aa:b2:93:01:00:e3"
    name                = "prh1"
    image               = "tumbleweedo"
    string_registry     = true
    deploy_hub_api      = false
    skip_server_install = true
    use_mirror          = false
  }
  proxy_containerized = {
    mac             = "aa:b2:93:01:00:e2"
    name            = "proxy"
    image           = "tumbleweedo"
    string_registry = true
    memory          = 2048
    vcpu            = 2
    main_disk_size  = 200
  }

  # Standard Minions
  tumbleweed_minion = {
    mac    = "aa:b2:93:01:00:e6"
    name   = "suse-minion"
    memory = 2048
    vcpu   = 2
  }
  tumbleweed_sshminion = {
    mac    = "aa:b2:93:01:00:e8"
    name   = "suse-sshminion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  rocky10_minion = {
    mac    = "aa:b2:93:01:00:ea"
    name   = "rhlike-minion"
    memory = 2048
    vcpu   = 2
  }

  # Standard Minions
  ubuntu2404_minion = {
    mac    = "aa:b2:93:01:00:eb"
    name   = "deblike-minion"
    memory = 2048
    vcpu   = 2
  }
  sles15sp7_buildhost = {
    mac                   = "aa:b2:93:01:00:ed"
    name                  = "build-host"
    terminal_private_name = "pxeboot"
    terminal_manufacturer = "Intel"
    terminal_product      = "Genuine"
    terminal_private_ip   = 4
  }
  product_version = "uyuni-master"
  name_prefix     = "uyuni-ref-master-"
  url_prefix      = "https://jenkins.mgr.suse.de/job/uyuni-master-infra-reference"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "ssd"
    bridge             = "br0"
    hypervisor         = "suma-02.mgr.suse.de"
    additional_network = "192.168.155.0/24"
    images             = ["tumbleweedo", "opensuse160o", "sles15sp7o", "rocky10o", "ubuntu2404o"]
  }
}
MAIL_SUBJECT          = "Results Uyuni-Master-PRG reference $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results Uyuni-Master-PRG reference: Environment setup failed"
LOCATION              = "prg2"
