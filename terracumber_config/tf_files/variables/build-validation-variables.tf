variable "ENVIRONMENT_CONFIGURATION" {
  type        = any
  description = "Collection of values containing: mac addresses, hypervisor and additional network"
}

variable "PLATFORM_LOCATION_CONFIGURATION" {
  type        = any
  description = "Collection of values containing location specific information"
}

variable "LOCATION" {
  type        = string
  description = "Platform location"
}

variable "CUCUMBER_COMMAND" {
  type    = string
  default = "export PRODUCT='SUSE-Manager' && run-testsuite"
}

variable "CUCUMBER_GITREPO" {
  type        = string
  description = "Testsuite git repository"
  default     = "https://github.com/uyuni-project/uyuni.git"
}

variable "CUCUMBER_BRANCH" {
  type        = string
  description = "Testsuite git branch"
  default     = "master"
}

variable "GIT_USER" {
  type        = string
  description = "Git user to access git repository"
  default     = null // Not needed for master, as it is public
}

variable "GIT_PASSWORD" {
  type        = string
  description = "Git user password to access git repository"
  default     = null // Not needed for master, as it is public
}

variable "CUCUMBER_RESULTS" {
  type    = string
  default = "/root/spacewalk/testsuite"
}
variable "URL_PREFIX" {
  type    = string
  default = "Not Used for QE pipeline"
}

variable "MAIL_SUBJECT" {
  type    = string
  default = "Set in TFVARS"
}

variable "MAIL_TEMPLATE" {
  type    = string
  default = "../../mail_templates/mail-template-jenkins.txt"
}

variable "MAIL_SUBJECT_ENV_FAIL" {
  type    = string
  default = "Set in TFVARS"
}

variable "MAIL_TEMPLATE_ENV_FAIL" {
  type    = string
  default = "../../mail_templates/mail-template-jenkins-env-fail.txt"
}

variable "MAIL_FROM" {
  type    = string
  default = "galaxy-noise@suse.de"
}

variable "MAIL_TO" {
  type    = string
  default = "galaxy-noise@suse.de"
}

#################################################
## End mailer configuration ##
#################################################

// sumaform specific variables
variable "SCC_USER" {
  type        = string
  description = "SCC user used as product organization"
}

variable "SCC_PASSWORD" {
  type        = string
  description = "SCC password used as product organization"
}

variable "SCC_PTF_USER" {
  type        = string
  description = "SCC user used for PTF Feature testing, only available for 5.1"
  default     = null
}

variable "SCC_PTF_PASSWORD" {
  type        = string
  description = "SCC user used for PTF Feature testing, only available for 5.1"
  default     = null
}

variable "SERVER_CONTAINER_REGISTRY" {
  type        = string
  description = "Server container registry path"
  default     = ""
}

variable "SERVER_ADDITIONAL_REPOS" {
  type        = map(string)
  description = "extra server repositories in the form {label = \"url\"}"
  default     = {}
}

variable "SERVER_ADDITIONAL_REPOS_TRANSACTIONAL" {
  type        = map(string)
  description = "extra server repositories for transactional (SL Micro) hosts, in the form {label = \"url\"}"
  default     = {}
}

variable "SERVER_ADDITIONAL_REPOS_NON_TRANSACTIONAL" {
  type        = map(string)
  description = "extra server repositories for non-transactional (SLES) hosts, in the form {label = \"url\"}"
  default     = {}
}

variable "PROXY_CONTAINER_REGISTRY" {
  type        = string
  description = "Proxy container registry path"
  default     = ""
}

variable "PROXY_ADDITIONAL_REPOS" {
  type        = map(string)
  description = "extra proxy repositories in the form {label = \"url\"}"
  default     = {}
}

variable "PROXY_ADDITIONAL_REPOS_TRANSACTIONAL" {
  type        = map(string)
  description = "extra proxy repositories for transactional (SL Micro) hosts, in the form {label = \"url\"}"
  default     = {}
}

variable "PROXY_ADDITIONAL_REPOS_NON_TRANSACTIONAL" {
  type        = map(string)
  description = "extra proxy repositories for non-transactional (SLES) hosts, in the form {label = \"url\"}"
  default     = {}
}

variable "SERVER_CONTAINER_IMAGE" {
  type        = string
  description = "Server container image"
  default     = ""
}

variable "ZVM_ADMIN_TOKEN" {
  type        = string
  description = "Admin token for Feilong provider"
}

variable "BASE_OS" {
  type        = string
  description = "Optional override for the server base OS image"
  default     = null
}

variable "PRODUCT_VERSION" {
  type    = string
  default = null
}

variable "BASE_CONFIGURATIONS" {
  type = map(object({
    images             = optional(list(string))
    pool               = string
    bridge             = string
    additional_network = optional(string)
    hypervisor         = string
  }))
  description = "Describe the base configuration (default core for PRG2 and all bases for SLC1). A base without images gets the default list of the template"
}

variable "HYPERVISOR_PRIVATE_SSH_KEY_PATH" {
  type        = string
  default     = "~/.ssh/id_ed25519"
  description = "Path to private key used to access hypervisor (dhcp deployment)"
}

variable "CONTROLLER_PRIVATE_SSH_KEY_PATH" {
  type        = string
  default     = "./salt/controller/id_ed25519"
  description = "Path to private ssh key used for minion connection"
}

variable "CONTROLLER_PUBLIC_SSH_KEY_PATH" {
  type        = string
  default     = "./salt/controller/id_ed25519.pub"
  description = "Path to public ssh key used for minion connection"
}

variable "S390_LOCAL_USER" {
  type        = string
  default     = "jenkins@jenkins-worker.mgr.suse.de"
  description = "Jenkins worker from where the deployment is executed."
}
