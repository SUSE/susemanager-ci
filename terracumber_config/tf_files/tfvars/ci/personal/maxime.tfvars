# Personal overlay for the maxime-personal-ci job, deep-merged over a nightly CI tfvars (--deep-merge).
# Only host-specific fields live here: MACs (names stay those of the nightly files, so DHCP/DNS match),
# hypervisor and prefixes. Resources the chosen version does not define (sles vs tumbleweed minions) are skipped.
ENVIRONMENT_CONFIGURATION = {
  controller            = { mac = "aa:b2:93:01:01:8c" }
  server_containerized  = { mac = "aa:b2:93:01:01:8d" }
  server2_containerized = { mac = "aa:b2:93:01:01:98" }
  proxy_containerized   = { mac = "aa:b2:93:01:01:8e" }
  sles15sp7_minion      = { mac = "aa:b2:93:01:01:90" }
  sles15sp7_sshminion   = { mac = "aa:b2:93:01:01:91" }
  tumbleweed_minion     = { mac = "aa:b2:93:01:01:90" }
  tumbleweed_sshminion  = { mac = "aa:b2:93:01:01:91" }
  rocky10_minion        = { mac = "aa:b2:93:01:01:92" }
  ubuntu2404_minion     = { mac = "aa:b2:93:01:01:93" }
  sles15sp7_buildhost   = { mac = "aa:b2:93:01:01:94" }
  name_prefix           = "maxime-"
  url_prefix            = "https://jenkins.mgr.suse.de/job/maxime-personal-pipeline"
}
BASE_CONFIGURATIONS = {
  base_core = {
    pool               = "mnoel_disks"
    bridge             = "br0"
    hypervisor         = "suma-05.mgr.suse.de"
    additional_network = "192.168.17.0/24"
  }
}
