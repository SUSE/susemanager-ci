// Turns the functional_scopes job parameter (comma separated tags) into the TAGS export of a cucumber command.
//
// Usage, in run() of a pipeline:
//     def scopes = load('jenkins_pipelines/environments/common/helpers/scopes-to-tags.groovy')
//     sh cucumberCmd(task, scopes.toTags(params.functional_scopes, true))
//
// Returns '' when nothing is selected, else "export TAGS=...; " to put before the `cd` of the command.
// ignoreOnTimer: the Active Choices plugin (JENKINS-42568) always returns the first checkbox
// value instead of none on cron builds, so the parameter is ignored on timer builds. Pass false for a
// job whose functional_scopes is a plain string parameter.

def toTags(String scopes, boolean ignoreOnTimer) {
    def isTimerTriggered = currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause')
    def effectiveScopes = (isTimerTriggered && ignoreOnTimer) ? '' : scopes
    if (!effectiveScopes) {
        return ''
    }
    // Re-add the @ prefix stripped from the job parameters, then join as an OR expression.
    def transformed_scopes = effectiveScopes.split(',')
            .collect { it.trim() }
            .collect { it.startsWith('@') ? it : "@${it}" }
            .join(' or ')
    // --cucumber-cmd is single-quoted and rake re-splits TAGS through a shell,
    // so the value carries its own quotes rather than nesting single ones.
    return "export TAGS=\"\\\"${transformed_scopes}\\\"\"; "
}

return this
