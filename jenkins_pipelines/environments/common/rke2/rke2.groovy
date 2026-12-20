import org.jenkinsci.plugins.pipeline.modeldefinition.Utils

// RKE2 specifics of pipeline-ci.groovy, kept out of the main pipeline.
//
// An RKE2 job is a CI job whose name ends in -RKE2, or one run with runtime=rke2 (personal jobs). Its VMs are deployed with runtime = "rke2" in the tfvars,
// then the testsuite installs RKE2, the server and the proxy on them.
//
// Usage, in run() of pipeline-ci.groovy:
//     def rke2 = load('jenkins_pipelines/environments/common/rke2/rke2.groovy')
//     def isRke2 = rke2.isRke2Job(env.JOB_BASE_NAME, params.runtime)

// runtime may be null (CPS ignores default parameter values, so it is passed explicitly).
def isRke2Job(String jobName, String runtime) {
    return runtime == 'rke2' || jobName.endsWith('-RKE2')
}

// Defaults of the former pipeline-rke2.groovy: shorter Capybara timeouts, and a long idle timeout because
// the installs (image pulls, helm) stay silent for long stretches.
def defaults() {
    return [capybara_timeout: 10, default_timeout: 250, idle_timeout_minutes: 600]
}

// Install RKE2, then the server and the proxy on it. Run after Deploy; skipped with it (must_deploy=false).
// cucumberCmd: (String rakeTarget) -> shell command, withIdleTimeout: Closure wrapper, both from pipeline-ci.groovy.
def installStages(boolean mustDeploy, Closure cucumberCmd, Closure withIdleTimeout) {
    [['Install RKE2', 'kubernetes_install_rke2'],
     ['Install Server on RKE2', 'kubernetes_install_mlm_server_on_rke2'],
     ['Install Proxy on RKE2', 'kubernetes_install_mlm_proxy_on_rke2']].each { st ->
        stage(st[0]) {
            if (mustDeploy) {
                withIdleTimeout {
                    sh cucumberCmd("cucumber:${st[1]}")
                }
            } else {
                Utils.markStageSkippedForConditional(STAGE_NAME)
            }
        }
    }
}

return this
