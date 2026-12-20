ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac  = "aa:b2:93:02:03:d0"
    name = "controller"
  }
  server_containerized = {
    mac   = "aa:b2:93:02:03:d1"
    name  = "server"
    image = "slmicro62o"
  }
  proxy_containerized = {
    mac   = "aa:b2:93:02:03:d2"
    name  = "proxy"
    image = "slmicro62o"
  }

  # Standard Minions
  sles15sp7_minion = {
    mac  = "aa:b2:93:02:03:d3"
    name = "sles15sp7-minion"
  }
  product_version = "5.2-released"
  name_prefix     = "mlm-upg-52-micro-"
  url_prefix      = "https://ci.suse.de/view/Manager/view/Manager-5.2/job/manager-5.2-micro-qe-mini-upgrade-validation"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "ssd"
    bridge             = "br1"
    hypervisor         = "suma-11.mgr.suse.de"
    additional_network = null
    images             = ["sles15sp7o", "opensuse160o", "slmicro62o"]
  }
}
MAIL_SUBJECT          = "Results 5.2 Upgrade Validation $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results 5.2 Upgrade Validation: Environment setup failed"
LOCATION              = "prg2"
