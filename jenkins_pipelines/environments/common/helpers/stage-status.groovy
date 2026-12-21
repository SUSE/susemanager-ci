// Stage status of a pipeline: what happened to each planned stage, written as JSON for the QE hub (RRTG).
//
// A stage that timed out, was cancelled or never started leaves no cucumber report, so the hub cannot tell it from a
// stage that was never meant to run. The pipeline can: it plans its stages at the start and records each outcome.
//
// Usage, in run() of a pipeline:
//     def st = load('jenkins_pipelines/environments/common/helpers/stage-status.groovy')
//     st.plan("${resultdirbuild}/stage_status.json", ['Sanity Check': 'cucumber:sanity_check', ...])   // in order
//     stage('Sanity Check') { st.run('Sanity Check') { sh ... } }          // ok / failed / timeout / aborted
//     st.skip('Hub Testing', 'must_run_hub=false')                         // left out on purpose
//     st.settle()     // first statement of the `finally`: pending -> not_run, running -> aborted, then writes the file
//
// The file is written by plan() and rewritten at each change, so a build that dies, even before its first stage,
// leaves the last known state. run() rethrows what the body throws: it only records, so the stage and the build still
// fail or abort as before. A write that fails is only logged, but an interruption (abort, timeout) always goes on.
//
// Statuses: ok, failed, skipped, not_run, timeout, aborted. While the build goes on the file also says pending (not
// started) and running; settle() turns them into not_run and aborted. A file left with them means the build died before
// settle(): the hub reads them the same way.
import groovy.transform.Field
import org.jenkinsci.plugins.workflow.steps.FlowInterruptedException

@Field String statusFile = ''
@Field Map stages = [:]
@Field boolean writing = false   // a write is going on: the parallel branches share this file
@Field int version = 0           // counts the changes; a writer writes again until it has written the last one

def plan(String file, Map planned) {
    statusFile = file
    stages = [:]
    planned.each { name, task ->
        stages[name] = [name: name, status: 'pending', rake_task: task, started_at: null, duration_s: null, reason: null,
                        started_ms: null]
    }
    write()
}

def run(String name, Closure body) {
    def stage = stages[name]
    if (stage == null) {
        // not planned: no entry, so a typo in a name cannot hide a stage, and the body still runs
        println("stage-status: '${name}' was not planned, not recorded")
        body()
        return
    }
    stage.status = 'running'
    stage.started_ms = System.currentTimeMillis()
    stage.started_at = new Date(stage.started_ms).format("yyyy-MM-dd'T'HH:mm:ss'Z'", TimeZone.getTimeZone('UTC'))
    try {
        // inside the try: an interruption of this write is classified like one of the body (timeout, aborted), and the
        // body does not run
        write()
        body()
        stage.status = 'ok'
    } catch (FlowInterruptedException e) {
        // the `timeout` step says "Timeout has been exceeded"; anything else is a cancel
        def cause = e.causes*.shortDescription.join(', ') ?: 'interrupted'
        stage.status = cause.toLowerCase().contains('timeout') ? 'timeout' : 'aborted'
        stage.reason = cause
        throw e
    } catch (Exception e) {
        stage.status = 'failed'
        stage.reason = e.getMessage()
        throw e
    } finally {
        // An interruption of this write is not caught above, on purpose: when the body succeeded, the stage did finish and
        // its results exist, so it stays ok (calling it timeout would report missing results). The interruption goes on,
        // and settle() marks the stages that did not start.
        stage.duration_s = ((System.currentTimeMillis() - stage.started_ms) / 1000) as int
        write()
    }
}

def skip(String name, String reason) {
    def stage = stages[name]
    if (stage != null) {
        stage.status = 'skipped'
        stage.reason = reason
        write()
    }
}

def settle() {
    stages.each { name, stage ->
        if (stage.status == 'pending') {
            stage.status = 'not_run'
        } else if (stage.status == 'running') {
            stage.status = 'aborted'
        }
    }
    write()
}

// One writer at a time: the parallel families call this at once, and two writeJSON on the same file could leave an old
// snapshot over a newer one. A call that finds a write going on only counts its change and returns: the writer writes
// again until it has written the last change. The script runs one step at a time (CPS), so the flag needs no lock.
def write() {
    if (!statusFile) {
        return
    }
    version++
    if (writing) {
        return
    }
    writing = true
    try {
        int written = -1
        while (written != version) {
            written = version
            save()
        }
    } finally {
        writing = false
    }
}

// Never fails the build: a status file that cannot be written is only a missing report on the hub. An interruption is
// not a write failure: it must reach the pipeline, or a cancelled build would go on into the next step.
def save() {
    try {
        def list = stages.values().collect { s ->
            [name: s.name, status: s.status, rake_task: s.rake_task, started_at: s.started_at, duration_s: s.duration_s,
             reason: s.reason]
        }
        writeJSON file: statusFile, json: [schema: 1, stages: list], pretty: 2
    } catch (FlowInterruptedException e) {
        throw e
    } catch (Exception e) {
        println("stage-status: could not write ${statusFile}: ${e}")
    }
}

return this
