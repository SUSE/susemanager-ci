// Tests of the helpers of jenkins_pipelines/environments/common/helpers and of rke2/rke2.groovy (next to it), without
// Jenkins and without any library.
//
//   groovy -cp .github/workflows/pipelines-validation/tests/helpers/fakes \
//       .github/workflows/pipelines-validation/tests/helpers/run_helper_tests.groovy [HELPERS_DIR]
//
// Run from the root of the repository, with the Groovy 2.4 of Jenkins (validate.sh --helper-tests does it). The helpers
// are loaded as they are: the Jenkins steps they call (sh, writeJSON, error, currentBuild) are closures in the binding,
// and the FlowInterruptedException is the stand-in of fakes/. Exit code 1 when a test fails.
import org.jenkinsci.plugins.pipeline.modeldefinition.Utils
import org.jenkinsci.plugins.workflow.steps.FlowInterruptedException

class FakeCause { String shortDescription }

class FakeBuild {
    String result
    String description
    List causes = []   // not empty: the build was started by the timer

    def getBuildCauses(String type) { causes }
}

String helpersDir = args ? args[0] : 'jenkins_pipelines/environments/common/helpers'
int failures = 0
int count = 0

def test = { String name, Closure body ->
    count++
    try {
        body()
        println "ok   ${name}"
    } catch (Throwable t) {
        failures++
        println "FAIL ${name}: ${t.message?.readLines()?.find { it.trim() } ?: t.class.name}"
    }
}

// Loads a helper with a fake Jenkins around it. `env` adds or replaces what the helper can see.
def load = { String file, Map env = [:] ->
    def log = new StringWriter()
    def fake = [
            out         : new PrintWriter(log, true),
            currentBuild: new FakeBuild(),
            error       : { String message -> throw new RuntimeException(message) },
            writes      : [],
    ]
    fake.writeJSON = { Map m -> fake.writes << [file: m.file, json: m.json] }
    fake.putAll(env)
    // a script name with a dash (stage-status.groovy) is not a valid class name: Jenkins names it its own way
    def scriptName = file.replaceAll('[^A-Za-z0-9]', '_')
    def helper = new GroovyShell(this.class.classLoader, new Binding(fake)).evaluate(new File("${helpersDir}/${file}").text, scriptName)
    return [helper: helper, fake: fake, log: log]
}

def raised = { Closure body ->
    try {
        body()
    } catch (Throwable t) {
        return t
    }
    return null
}

def interrupted = { String why -> new FlowInterruptedException(why ? [new FakeCause(shortDescription: why)] : []) }

// ---- stage-status.groovy ----------------------------------------------------------------------------------------

def statusOf = { ctx ->
    def last = ctx.fake.writes.last().json
    last.stages.collectEntries { [(it.name): it] }
}

def newStages = { Map planned = ['A': 'task_a', 'B': 'task_b', 'C': 'task_c'] ->
    def ctx = load('stage-status.groovy')
    ctx.helper.plan('/results/7/stage_status.json', planned)
    return ctx
}

test('stage-status: a stage that never started is not_run, in the order of the plan') {
    def ctx = newStages()
    ctx.helper.settle()
    def doc = ctx.fake.writes.last()
    assert doc.file == '/results/7/stage_status.json'
    assert doc.json.schema == 1
    assert doc.json.stages*.name == ['A', 'B', 'C']
    assert doc.json.stages*.status == ['not_run', 'not_run', 'not_run']
    assert doc.json.stages*.rake_task == ['task_a', 'task_b', 'task_c']
}

test('stage-status: a stage that ran is ok, with its start and its duration') {
    def ctx = newStages()
    ctx.helper.run('A') { }
    ctx.helper.settle()
    def a = statusOf(ctx)['A']
    assert a.status == 'ok'
    assert a.started_at ==~ /\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ/
    assert a.duration_s instanceof Integer && a.duration_s >= 0
    assert statusOf(ctx)['B'].status == 'not_run'
}

test('stage-status: a failing stage is failed and its error goes on') {
    def ctx = newStages()
    def boom = new RuntimeException('rake failed')
    def thrown = raised { ctx.helper.run('A') { throw boom } }
    assert thrown.is(boom)
    assert statusOf(ctx)['A'].status == 'failed'
    assert statusOf(ctx)['A'].reason == 'rake failed'
}

test('stage-status: a stage cut by the timeout step is timeout, and the interruption goes on') {
    def ctx = newStages()
    def cut = interrupted('Timeout has been exceeded')
    def thrown = raised { ctx.helper.run('B') { throw cut } }
    assert thrown.is(cut)
    assert statusOf(ctx)['B'].status == 'timeout'
    assert statusOf(ctx)['B'].reason == 'Timeout has been exceeded'
}

test('stage-status: a stage cancelled by a person, or with no cause, is aborted') {
    def ctx = newStages()
    raised { ctx.helper.run('A') { throw interrupted('Aborted by someone') } }
    raised { ctx.helper.run('B') { throw interrupted(null) } }
    assert statusOf(ctx)['A'].status == 'aborted'
    assert statusOf(ctx)['A'].reason == 'Aborted by someone'
    assert statusOf(ctx)['B'].status == 'aborted'
    assert statusOf(ctx)['B'].reason == 'interrupted'
}

test('stage-status: a stage that is still running when the build dies becomes aborted') {
    def ctx = newStages()
    raised { ctx.helper.run('A') { throw new Error('the agent was killed') } }   // an Error is not an Exception
    assert statusOf(ctx)['A'].status == 'running'
    ctx.helper.settle()
    assert statusOf(ctx)['A'].status == 'aborted'
}

test('stage-status: the file says running while a stage runs, so a build that dies leaves a trace') {
    def ctx = newStages()
    def seen = null
    ctx.helper.run('A') { seen = statusOf(ctx)['A'].status }
    assert seen == 'running'
    assert ctx.fake.writes.size() >= 2
}

test('stage-status: a skipped stage says why, and settle leaves it and the finished ones alone') {
    def ctx = newStages()
    ctx.helper.run('A') { }
    ctx.helper.skip('B', 'must_run_hub=false')
    ctx.helper.settle()
    assert statusOf(ctx)['A'].status == 'ok'
    assert statusOf(ctx)['B'].status == 'skipped'
    assert statusOf(ctx)['B'].reason == 'must_run_hub=false'
    assert statusOf(ctx)['C'].status == 'not_run'
}

test('stage-status: a stage that was not planned still runs, and is not recorded') {
    def ctx = newStages()
    def ran = false
    ctx.helper.run('typo') { ran = true }
    ctx.helper.skip('typo', 'x')
    ctx.helper.settle()
    assert ran
    assert statusOf(ctx).keySet() == ['A', 'B', 'C'] as Set
    assert ctx.log.toString().contains("'typo' was not planned")
}

test('stage-status: a file that cannot be written never fails the build') {
    def ctx = load('stage-status.groovy', [writeJSON: { Map m -> throw new IOException('disk full') }])
    ctx.helper.plan('/results/7/stage_status.json', ['A': 'task_a'])
    ctx.helper.run('A') { }
    ctx.helper.settle()
    assert ctx.log.toString().contains('could not write')
}

test('stage-status: planning again forgets the previous plan') {
    def ctx = newStages()
    ctx.helper.run('A') { }
    ctx.helper.plan('/results/8/stage_status.json', ['Z': 'task_z'])
    ctx.helper.settle()
    assert ctx.fake.writes.last().file == '/results/8/stage_status.json'
    assert ctx.fake.writes.last().json.stages*.name == ['Z']
}

test('stage-status: the plan is written at once, so a build that dies before its first stage leaves a trace') {
    def ctx = newStages()
    assert ctx.fake.writes.size() == 1
    assert ctx.fake.writes.last().json.stages*.status == ['pending', 'pending', 'pending']
}

test('stage-status: an interruption while writing goes on, and the body of the stage does not run') {
    def ctx = load('stage-status.groovy', [writeJSON: { Map m -> throw interrupted('Aborted by someone') }])
    raised { ctx.helper.plan('/results/7/stage_status.json', ['A': 'task_a']) }   // the plan itself is cut too
    ctx.fake.writeJSON = { Map m -> }
    ctx.helper.plan('/results/7/stage_status.json', ['A': 'task_a'])
    def ran = false
    ctx.fake.writeJSON = { Map m -> throw interrupted('Aborted by someone') }
    assert raised { ctx.helper.run('A') { ran = true } } instanceof FlowInterruptedException
    assert !ran
    assert raised { ctx.helper.settle() } instanceof FlowInterruptedException
}

test('stage-status: a timeout while the stage is being recorded is a timeout, and the body does not run') {
    def ctx = newStages()
    def calls = 0
    ctx.fake.writeJSON = { Map m ->
        calls++
        if (calls == 1) { throw interrupted('Timeout has been exceeded') }   // the first write of run()
        ctx.fake.writes << [file: m.file, json: m.json]
    }
    def ran = false
    assert raised { ctx.helper.run('A') { ran = true } } instanceof FlowInterruptedException
    assert !ran
    assert statusOf(ctx)['A'].status == 'timeout'
}

test('stage-status: an interruption of the write that ends a finished stage goes on, and the stage stays ok') {
    def ctx = newStages()
    def calls = 0
    ctx.fake.writeJSON = { Map m ->
        calls++
        if (calls == 2) { throw interrupted('Timeout has been exceeded') }   // the write of the end of run(), after the body
        ctx.fake.writes << [file: m.file, json: m.json]
    }
    def ran = false
    assert raised { ctx.helper.run('A') { ran = true } } instanceof FlowInterruptedException
    assert ran
    ctx.helper.settle()
    def a = statusOf(ctx)['A']
    assert a.status == 'ok' && a.duration_s != null   // its results exist: not timeout
    assert statusOf(ctx)['B'].status == 'not_run'     // what did not start is not_run
}

test('stage-status: parallel branches never write at the same time, and the file ends with the newest state') {
    def ctx = newStages()
    int active = 0
    int most = 0
    boolean injected = false
    ctx.fake.writeJSON = { Map m ->
        active++
        most = Math.max(most, active)
        if (!injected) {
            injected = true
            ctx.helper.skip('B', 'other branch')   // the other branch changes the state while this write goes on
        }
        ctx.fake.writes << [file: m.file, json: m.json]
        active--
    }
    ctx.helper.skip('A', 'this branch')
    assert most == 1
    assert statusOf(ctx)['A'].status == 'skipped' && statusOf(ctx)['B'].status == 'skipped'
}

test('stage-status: nothing is written before a plan') {
    def ctx = load('stage-status.groovy')
    ctx.helper.settle()
    assert ctx.fake.writes.isEmpty()
}

test('stage-status: build 255 of 5.1 (salt ok, misc cut by the 14 h timeout, the rest never started)') {
    def families = ['salt', 'actions', 'misc', 'cobbler', 'diskcheck']
    def ctx = load('stage-status.groovy')
    ctx.helper.plan('/results/255/stage_status.json',
            families.collectEntries { ["Sequential - ${it}".toString(), "cucumber:secondary_seq_${it}".toString()] })
    ctx.helper.run('Sequential - salt') { }
    ctx.helper.run('Sequential - actions') { }
    raised { ctx.helper.run('Sequential - misc') { throw interrupted('Timeout has been exceeded') } }
    ctx.helper.settle()
    def s = statusOf(ctx)
    assert s.collectEntries { k, v -> [(k): v.status] } == [
            'Sequential - salt'     : 'ok', 'Sequential - actions': 'ok', 'Sequential - misc': 'timeout',
            'Sequential - cobbler'  : 'not_run', 'Sequential - diskcheck': 'not_run']
}

// ---- safe-step.groovy -------------------------------------------------------------------------------------------

test('safe-step: a step that works says true and leaves the build alone') {
    def ctx = load('safe-step.groovy')
    assert ctx.helper.run('ok') { } == true
    assert ctx.fake.currentBuild.result == null
}

test('safe-step: a step that fails says false, fails the build, and never throws') {
    def ctx = load('safe-step.groovy')
    assert ctx.helper.run('mail') { throw new RuntimeException('smtp down') } == false
    assert ctx.fake.currentBuild.result == 'FAILURE'
    assert ctx.log.toString().contains("'mail' failed")
}

test('safe-step: an interrupted step says false, aborts the build, and never throws') {
    def ctx = load('safe-step.groovy')
    assert ctx.helper.run('getresults') { throw interrupted('Aborted by someone') } == false
    assert ctx.fake.currentBuild.result == 'ABORTED'
    assert ctx.log.toString().contains('ABORTED during')
}

// ---- scopes-to-tags.groovy --------------------------------------------------------------------------------------

test('scopes-to-tags: nothing selected gives no export') {
    def h = load('scopes-to-tags.groovy').helper
    assert h.toTags('', true) == ''
    assert h.toTags(null, true) == ''
}

test('scopes-to-tags: scopes become an OR expression, the @ is added once, spaces are dropped') {
    def h = load('scopes-to-tags.groovy').helper
    assert h.toTags('core,@reposync, salt', false) == 'export TAGS="\\"@core or @reposync or @salt\\""; '
}

test('scopes-to-tags: the scopes of a timer build are ignored when the job says so') {
    def ctx = load('scopes-to-tags.groovy')
    ctx.fake.currentBuild.causes = ['timer']
    assert ctx.helper.toTags('core', true) == ''
    assert ctx.helper.toTags('core', false) == 'export TAGS="\\"@core\\""; '
}

// ---- quiet-window.groovy ----------------------------------------------------------------------------------------

// `date +'%u %H %M'` of the moment: day of the week (1 = Monday), hour, minute
def quiet = { String now, boolean timer = true ->
    def ctx = load('quiet-window.groovy', [sh: { Map m -> now }])
    if (timer) {
        ctx.fake.currentBuild.causes = ['timer']
    }
    return ctx
}
test('quiet-window: the frozen night of the weekend is skipped and the build is marked NOT_BUILT') {
    def ctx = quiet('7 19 00')
    assert ctx.helper.skipIfQuiet() == true
    assert ctx.fake.currentBuild.result == 'NOT_BUILT'
    assert ctx.fake.currentBuild.description.contains('SUN 18:00-MON 05:00')
}

test('quiet-window: the edges of the default window') {
    assert quiet('7 17 59').helper.skipIfQuiet() == false
    assert quiet('7 18 00').helper.skipIfQuiet() == true
    assert quiet('1 04 59').helper.skipIfQuiet() == true
    assert quiet('1 05 00').helper.skipIfQuiet() == false
    assert quiet('3 12 00').helper.skipIfQuiet() == false
}

test('quiet-window: a build started by hand is never gated by default, a manual window can gate it') {
    assert quiet('7 19 00', false).helper.skipIfQuiet() == false
    assert quiet('7 19 00', false).helper.skipIfQuiet(manualWindow: 'SUN 18:00-MON 05:00') == true
}

test('quiet-window: a window that does not wrap, and an empty one') {
    assert quiet('1 08 30').helper.skipIfQuiet(window: 'MON 08:00-MON 09:00') == true
    assert quiet('1 09 00').helper.skipIfQuiet(window: 'MON 08:00-MON 09:00') == false
    assert quiet('7 19 00').helper.skipIfQuiet(window: '') == false
}

test('quiet-window: a window that cannot be read fails open, with a warning') {
    def ctx = quiet('7 19 00')
    assert ctx.helper.skipIfQuiet(window: 'FOO 99:00-MON 05:00') == false
    assert ctx.log.toString().contains("invalid quiet window 'FOO 99:00-MON 05:00'")
    assert ctx.fake.currentBuild.result == null
}

test('quiet-window: an interruption while reading the clock is not swallowed') {
    def ctx = load('quiet-window.groovy', [sh: { Map m -> throw interrupted('Aborted by someone') }])
    ctx.fake.currentBuild.causes = ['timer']
    assert raised { ctx.helper.skipIfQuiet() } instanceof FlowInterruptedException
}

// ---- personal-profile.groovy ------------------------------------------------------------------------------------

def resolve = { Map params, String user = 'maxime' -> load('personal-profile.groovy').helper.resolve(params, user) }

test('personal-profile: a version gives its defaults and the nightly tfvars') {
    def p = resolve([version: '5.1'])
    assert p.runtime == 'podman'
    assert p.product_version == '5.1-nightly'
    assert p.cucumber_ref == 'Manager-5.1'
    assert p.deployment_tfvars == 'susemanager-ci/terracumber_config/tf_files/tfvars/ci/mlm51_ci_prg.tfvars'
    assert p.overlay_tfvars == 'susemanager-ci/terracumber_config/tf_files/tfvars/ci/personal/maxime.tfvars'
    assert p.minions_to_run.startsWith('sles15sp7_minion')
}

test('personal-profile: a filled parameter wins over the profile, an empty one does not') {
    def p = resolve([version: '5.2', cucumber_ref: 'my-branch', product_version: '', minions_to_run: 'rocky10_minion'])
    assert p.cucumber_ref == 'my-branch'
    assert p.product_version == '5.2-nightly'
    assert p.minions_to_run == 'rocky10_minion'
}

test('personal-profile: the deployment tfvars of every version and runtime exist in the repository') {
    def missing = []
    [['5.1', 'podman'], ['5.2', 'podman'], ['5.2', 'rke2'], ['head', 'podman'], ['head', 'rke2'],
     ['uyuni', 'podman'], ['uyuni', 'rke2']].each { version, runtime ->
        def p = resolve([version: version, runtime: runtime])
        def path = p.deployment_tfvars.replaceFirst('^susemanager-ci/', '')
        if (!new File(path).exists()) { missing << "${version}/${runtime}: ${path}" }
    }
    assert missing == []
}

test('personal-profile: RKE2 keeps its own registries and runs no hub testing') {
    def p = resolve([version: 'head', runtime: 'rke2', must_run_hub: true])
    assert p.must_run_hub == false
    assert p.container_registry == ''
}

test('personal-profile: what cannot work is refused') {
    assert raised { resolve([version: '6.0']) }.message.contains("Unknown version '6.0'")
    assert raised { resolve([version: '5.1', runtime: 'rke2']) }.message.contains('no rke2 deployment')
    assert raised { resolve([version: '5.2', runtime: 'rke2', container_registry: 'r.example.com']) }
            .message.contains('not supported with runtime=rke2')
    assert raised { resolve([version: '5.1', minions_to_run: 'rocky10_minion; rm -rf /']) }
            .message.contains('Invalid minions_to_run')
}

// ---- rke2/rke2.groovy (a sibling folder of helpers/) --------------------------------------------------------------

def rke2 = { load('../rke2/rke2.groovy') }

test('rke2: a job is an RKE2 job by its runtime or by the end of its name') {
    def h = rke2().helper
    assert h.isRke2Job('manager-5.2-dev-acceptance-tests-RKE2', null)
    assert h.isRke2Job('maxime-personal-ci', 'rke2')
    assert h.isRke2Job('maxime-personal-ci-RKE2', 'podman')
    assert !h.isRke2Job('manager-5.2-dev-acceptance-tests-podman', null)
    assert !h.isRke2Job('maxime-personal-ci', 'podman')
    assert !h.isRke2Job('manager-5.2-RKE2-dev', null)   // the end of the name, not any part of it
}

test('rke2: the defaults are the short Capybara timeouts and a long idle timeout') {
    assert rke2().helper.defaults() == [capybara_timeout: 10, default_timeout: 250, idle_timeout_minutes: 600]
}

// Runs installStages with a fake `stage`; returns what it did.
def installed = { boolean mustDeploy ->
    def ctx = rke2()
    def stages = []
    def commands = []
    def idle = 0
    Utils.skipped.clear()
    ctx.fake.stage = { String name, Closure body -> ctx.fake.STAGE_NAME = name; stages << name; body() }
    ctx.fake.sh = { String command -> commands << command }
    ctx.helper.installStages(mustDeploy, { String task -> "rake ${task}".toString() },
            { Closure body -> idle++; body() })
    return [stages: stages, commands: commands, idle: idle, skipped: new ArrayList(Utils.skipped)]
}

test('rke2: it installs RKE2, then the server, then the proxy, each under the idle timeout') {
    def r = installed(true)
    assert r.stages == ['Install RKE2', 'Install Server on RKE2', 'Install Proxy on RKE2']
    assert r.commands == ['rake cucumber:kubernetes_install_rke2',
                          'rake cucumber:kubernetes_install_mlm_server_on_rke2',
                          'rake cucumber:kubernetes_install_mlm_proxy_on_rke2']
    assert r.idle == 3
    assert r.skipped == []
}

test('rke2: without a deployment the three stages are marked skipped and nothing runs') {
    def r = installed(false)
    assert r.stages == ['Install RKE2', 'Install Server on RKE2', 'Install Proxy on RKE2']
    assert r.commands == []
    assert r.idle == 0
    assert r.skipped == r.stages
}

println "\n${count - failures} of ${count} tests passed"
System.exit(failures ? 1 : 0)
