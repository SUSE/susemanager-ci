// Version profiles of the personal CI jobs: one `version` choice picks everything that differs between
// 5.1, 5.2, head and uyuni, so swapping version (or runtime, or base OS) is a job parameter, not a new file.
//
// Usage, in a personal job file:
//     def profile = load('jenkins_pipelines/environments/common/helpers/personal-profile.groovy')
//     mutableParams << profile.resolve(params, 'maxime')
//
// A job parameter left empty takes the profile default; a filled one overrides it. The deployment tfvars is the
// nightly file of the version, with tfvars/ci/personal/<user>.tfvars deep-merged over it (MACs, hypervisor).

def resolve(Map params, String user) {
    def sles = 'sles15sp7_minion,sles15sp7_sshminion,rocky10_minion,ubuntu2404_minion'
    def tumbleweed = 'tumbleweed_minion,tumbleweed_sshminion,rocky10_minion,ubuntu2404_minion'
    def suse = [repo: 'https://github.com/SUSE/spacewalk.git', registry: 'registry.suse.de']
    def uyuni = 'https://github.com/uyuni-project/uyuni.git'
    def profiles = [
        '5.1'  : [product_version: '5.1-nightly', base_os: 'slmicro61o', cucumber_gitrepo: suse.repo, cucumber_ref: 'Manager-5.1',
                  registry: suse.registry, minions: sles, tfvars: [podman: 'mlm51_ci_prg']],
        '5.2'  : [product_version: '5.2-nightly', base_os: 'slmicro62o', cucumber_gitrepo: suse.repo, cucumber_ref: 'Manager-5.2',
                  registry: suse.registry, minions: sles, tfvars: [podman: 'mlm52_podman_ci_prg', rke2: 'mlm52_rke2_ci_prg']],
        'head' : [product_version: 'head', base_os: 'slmicro62o', cucumber_gitrepo: uyuni, cucumber_ref: 'master',
                  registry: suse.registry, minions: sles, tfvars: [podman: 'mlmhead_podman_ci_prg', rke2: 'mlmhead_rke2_ci_prg']],
        'uyuni': [product_version: 'uyuni-master', base_os: 'tumbleweedo', cucumber_gitrepo: uyuni, cucumber_ref: 'master',
                  registry: 'registry.opensuse.org/systemsmanagement/uyuni/master/containerfile', minions: tumbleweed,
                  tfvars: [podman: 'uyuni_master_podman_ci_prg', rke2: 'uyuni_master_rke2_ci_prg']],
    ]
    def p = profiles[params.version]
    if (!p) {
        error("Unknown version '${params.version}', expected one of ${profiles.keySet()}")
    }
    def runtime = params.runtime ?: 'podman'
    def tfvars = p.tfvars[runtime]
    if (!tfvars) {
        error("Version ${params.version} has no ${runtime} deployment")
    }
    // The list ends up unquoted in a shell command: accept resource ids only
    def minions = (params.minions_to_run ?: p.minions).toString().trim()
    if (!(minions ==~ /[a-z0-9_]+([ \t]*,[ \t]*[a-z0-9_]+)*/)) {
        error("Invalid minions_to_run '${minions}': comma separated resource ids expected, e.g. sles15sp7_minion,rocky10_minion")
    }
    // RKE2 tfvars set registries per resource, which sumaform prefers over the injected top-level ones
    if (runtime == 'rke2' && params.container_registry) {
        error("container_registry is not supported with runtime=rke2: the RKE2 tfvars set their own registries")
    }
    def dir = 'susemanager-ci/terracumber_config/tf_files/tfvars/ci'
    return [
        runtime            : runtime,
        product_version    : params.product_version ?: p.product_version,
        base_os            : params.base_os ?: p.base_os,
        cucumber_gitrepo   : params.cucumber_gitrepo ?: p.cucumber_gitrepo,
        cucumber_ref       : params.cucumber_ref ?: p.cucumber_ref,
        // RKE2 tfvars carry their own registries and charts: only podman gets the profile registry
        container_registry : params.container_registry ?: (runtime == 'rke2' ? '' : p.registry),
        minions_to_run     : minions,
        // Hub Testing needs a peripheral (server2_containerized), which no RKE2 deployment provisions
        must_run_hub       : runtime == 'rke2' ? false : params.must_run_hub,
        deployment_tfvars  : "${dir}/${tfvars}.tfvars".toString(),
        overlay_tfvars     : "${dir}/personal/${user}.tfvars".toString(),
    ]
}

return this
