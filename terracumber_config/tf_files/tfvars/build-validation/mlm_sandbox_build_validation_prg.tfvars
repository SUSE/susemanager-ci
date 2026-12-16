ENVIRONMENT_CONFIGURATION = {
  # Core Infrastructure
  controller = {
    mac    = "aa:b2:93:01:02:80"
    name   = "controller"
    memory = 24576
  }
  server_containerized = {
    mac   = "aa:b2:93:01:02:81"
    name  = "server"
    image = "slmicro61o"
  }
  proxy_containerized = {
    mac   = "aa:b2:93:01:02:82"
    name  = "proxy"
    image = "slmicro61o"
  }
  monitoring_server = {
    mac   = "aa:b2:93:01:02:83"
    name  = "monitoring"
    image = "sles15sp7o"
  }
  sles15sp6_buildhost = {
    mac  = "aa:b2:93:01:02:86"
    name = "sles15sp6-build"
  }
  sles15sp7_buildhost = {
    mac  = "aa:b2:93:01:02:87"
    name = "sles15sp7-build"
  }

  # Standard Minions
  sles12sp5_minion = {
    mac  = "aa:b2:93:01:02:90"
    name = "sles12sp5-minion"
  }
  sles15sp4_minion = {
    mac  = "aa:b2:93:01:02:92"
    name = "sles15sp4-minion"
  }
  sles15sp5_minion = {
    mac  = "aa:b2:93:01:02:93"
    name = "sles15sp5-minion"
  }
  sles15sp6_minion = {
    mac  = "aa:b2:93:01:02:94"
    name = "sles15sp6-minion"
  }
  sles15sp7_minion = {
    mac  = "aa:b2:93:01:02:95"
    name = "sles15sp7-minion"
  }
  centos7_minion = {
    mac  = "aa:b2:93:01:02:97"
    name = "centos7-minion"
  }
  rocky8_minion = {
    mac  = "aa:b2:93:01:02:98"
    name = "rocky8-minion"
  }
  alma8_minion = {
    mac  = "aa:b2:93:01:02:99"
    name = "alma8-minion"
  }
  rocky9_minion = {
    mac  = "aa:b2:93:01:02:a1"
    name = "rocky9-minion"
  }
  rocky10_minion = {
    mac  = "aa:b2:93:01:02:9e"
    name = "rocky10-minion"
  }
  alma9_minion = {
    mac  = "aa:b2:93:01:02:a2"
    name = "alma9-minion"
  }
  alma10_minion = {
    mac  = "aa:b2:93:01:02:9a"
    name = "alma10-minion"
  }
  openeuler2403_minion = {
    mac  = "aa:b2:93:01:02:a0"
    name = "openeuler2403-minion"
  }
  oracle9_minion = {
    mac  = "aa:b2:93:01:02:a3"
    name = "oracle9-minion"
  }
  oracle10_minion = {
    mac  = "aa:b2:93:01:02:9f"
    name = "oracle10-minion"
  }
  amazon2023_minion = {
    mac  = "aa:b2:93:01:02:a4"
    name = "amazon2023-minion"
  }
  liberty9_minion = {
    mac  = "aa:b2:93:01:02:a5"
    name = "liberty9-minion"
  }
  rhel7_minion = {
    mac  = "aa:b2:93:01:02:b0"
    name = "rhel7-minion"
  }
  rhel8_minion = {
    mac  = "aa:b2:93:01:02:b1"
    name = "rhel8-minion"
  }
  rhel9_minion = {
    mac  = "aa:b2:93:01:02:b2"
    name = "rhel9-minion"
  }
  rhel10_minion = {
    mac  = "aa:b2:93:01:02:b3"
    name = "rhel10-minion"
  }
  ubuntu2204_minion = {
    mac  = "aa:b2:93:01:02:9b"
    name = "ubuntu2204-minion"
  }
  ubuntu2604_minion = {
    mac  = "aa:b2:93:01:02:9c"
    name = "ubuntu2604-minion"
  }
  debian13_minion = {
    mac  = "aa:b2:93:01:02:91"
    name = "debian13-minion"
  }
  raspios13_minion = {
    mac  = "aa:b2:93:01:02:a7"
    name = "raspios13-minion"
  }
  ubuntu2404_minion = {
    mac  = "aa:b2:93:01:02:9d"
    name = "ubuntu2404-minion"
  }
  opensuse161arm_minion = {
    mac  = "aa:b2:93:01:02:ae"
    name = "opensuse161arm-minion"
  }
  opensuse161ppc_minion = {
    mac  = "aa:b2:93:01:02:b4"
    name = "opensuse161ppc-minion"
  }
  sles160_minion = {
    mac  = "aa:b2:93:01:02:96"
    name = "sles160-minion"
  }
  sles161_minion = {
    mac  = "aa:b2:93:01:02:b5"
    name = "sles161-minion"
  }
  slesforsap15sp5_minion = {
    mac  = "aa:b2:93:01:02:b6"
    name = "slesforsap15sp5-minion"
  }
  slesforsap15sp6_minion = {
    mac  = "aa:b2:93:01:02:b7"
    name = "slesforsap15sp6-minion"
  }
  slesforsap15sp7_minion = {
    mac  = "aa:b2:93:01:02:b8"
    name = "slesforsap15sp7-minion"
  }
  slesforsap160_minion = {
    mac  = "aa:b2:93:01:02:b9"
    name = "slesforsap160-minion"
  }
  slesforsap161_minion = {
    mac  = "aa:b2:93:01:02:ba"
    name = "slesforsap161-minion"
  }
  salt_migration_minion = {
    mac  = "aa:b2:93:01:02:af"
    name = "salt-migration-minion"
  }
  sles15sp5s390_minion = {
    mac    = "02:00:00:42:00:2e"
    name   = "sles15sp5s390-minion"
    userid = "W51MIPRG"
  }

  # Micro Minions
  slemicro53_minion = {
    mac  = "aa:b2:93:01:02:a8"
    name = "slemicro53-minion"
  }
  slemicro54_minion = {
    mac  = "aa:b2:93:01:02:a9"
    name = "slemicro54-minion"
  }
  slemicro55_minion = {
    mac  = "aa:b2:93:01:02:aa"
    name = "slemicro55-minion"
  }
  slmicro60_minion = {
    mac  = "aa:b2:93:01:02:ab"
    name = "slmicro60-minion"
  }
  slmicro61_minion = {
    mac  = "aa:b2:93:01:02:ac"
    name = "slmicro61-minion"
  }
  slmicro62_minion = {
    mac  = "aa:b2:93:01:02:ad"
    name = "slmicro62-minion"
  }

  # SSH Minions
  sles12sp5_sshminion = {
    mac  = "aa:b2:93:01:02:c0"
    name = "sles12sp5-sshminion"
  }
  sles15sp4_sshminion = {
    mac  = "aa:b2:93:01:02:c2"
    name = "sles15sp4-sshminion"
  }
  sles15sp5_sshminion = {
    mac  = "aa:b2:93:01:02:c3"
    name = "sles15sp5-sshminion"
  }
  sles15sp6_sshminion = {
    mac  = "aa:b2:93:01:02:c4"
    name = "sles15sp6-sshminion"
  }
  sles15sp7_sshminion = {
    mac  = "aa:b2:93:01:02:c5"
    name = "sles15sp7-sshminion"
  }
  centos7_sshminion = {
    mac  = "aa:b2:93:01:02:c7"
    name = "centos7-sshminion"
  }
  rocky8_sshminion = {
    mac  = "aa:b2:93:01:02:c8"
    name = "rocky8-sshminion"
  }
  alma8_sshminion = {
    mac  = "aa:b2:93:01:02:c9"
    name = "alma8-sshminion"
  }
  rocky9_sshminion = {
    mac  = "aa:b2:93:01:02:d1"
    name = "rocky9-sshminion"
  }
  rocky10_sshminion = {
    mac  = "aa:b2:93:01:02:ce"
    name = "rocky10-sshminion"
  }
  alma9_sshminion = {
    mac  = "aa:b2:93:01:02:d2"
    name = "alma9-sshminion"
  }
  alma10_sshminion = {
    mac  = "aa:b2:93:01:02:ca"
    name = "alma10-sshminion"
  }
  openeuler2403_sshminion = {
    mac  = "aa:b2:93:01:02:d0"
    name = "openeuler2403-sshminion"
  }
  oracle9_sshminion = {
    mac  = "aa:b2:93:01:02:d3"
    name = "oracle9-sshminion"
  }
  oracle10_sshminion = {
    mac  = "aa:b2:93:01:02:cf"
    name = "oracle10-sshminion"
  }
  amazon2023_sshminion = {
    mac  = "aa:b2:93:01:02:d4"
    name = "amazon2023-sshminion"
  }
  liberty9_sshminion = {
    mac  = "aa:b2:93:01:02:d5"
    name = "liberty9-sshminion"
  }
  rhel7_sshminion = {
    mac  = "aa:b2:93:01:02:e0"
    name = "rhel7-sshminion"
  }
  rhel8_sshminion = {
    mac  = "aa:b2:93:01:02:e1"
    name = "rhel8-sshminion"
  }
  rhel9_sshminion = {
    mac  = "aa:b2:93:01:02:e2"
    name = "rhel9-sshminion"
  }
  rhel10_sshminion = {
    mac  = "aa:b2:93:01:02:e3"
    name = "rhel10-sshminion"
  }
  ubuntu2204_sshminion = {
    mac  = "aa:b2:93:01:02:cb"
    name = "ubuntu2204-sshminion"
  }
  ubuntu2604_sshminion = {
    mac  = "aa:b2:93:01:02:cc"
    name = "ubuntu2604-sshminion"
  }
  debian13_sshminion = {
    mac  = "aa:b2:93:01:02:c1"
    name = "debian13-sshminion"
  }
  raspios13_sshminion = {
    mac  = "aa:b2:93:01:02:d7"
    name = "raspios13-sshminion"
  }
  ubuntu2404_sshminion = {
    mac  = "aa:b2:93:01:02:cd"
    name = "ubuntu2404-sshminion"
  }
  opensuse161arm_sshminion = {
    mac  = "aa:b2:93:01:02:de"
    name = "opensuse161arm-sshminion"
  }
  opensuse161ppc_sshminion = {
    mac  = "aa:b2:93:01:02:e4"
    name = "opensuse161ppc-sshminion"
  }
  sles160_sshminion = {
    mac  = "aa:b2:93:01:02:c6"
    name = "sles160-sshminion"
  }
  sles161_sshminion = {
    mac  = "aa:b2:93:01:02:e5"
    name = "sles161-sshminion"
  }
  sles15sp5s390_sshminion = {
    mac    = "02:00:00:42:00:2f"
    name   = "sles15sp5s390-sshminion"
    userid = "W51SSPRG"
  }
  product_version = "5.1-released"
  name_prefix     = "mlm-bv-sandbox-"
  url_prefix      = "https://ci.suse.de/view/Manager/view/Manager-qe/job/manager-sandbox-qe-build-validation"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "ssd"
    bridge             = "br1"
    hypervisor         = "suma-10.mgr.suse.de"
    additional_network = "192.168.100.0/24"
  }
  base_arm = {
    images             = ["opensuse161armo", "raspios13o"]
    pool               = "ssd"
    bridge             = "br1"
    additional_network = null
    hypervisor         = "suma-arm.mgr.suse.de"
  }
  base_ppc = {
    images             = ["opensuse161ppco"]
    pool               = "ssd"
    bridge             = "br1"
    additional_network = null
    hypervisor         = "suma-ppc.mgr.suse.de"
  }
}
MAIL_SUBJECT          = "Results Continuous Build Validation $status: $tests scenarios ($failures failed, $errors errors, $skipped skipped, $passed passed)"
MAIL_SUBJECT_ENV_FAIL = "Results Continuous Build Validation: Environment setup failed"
LOCATION              = "prg2"
