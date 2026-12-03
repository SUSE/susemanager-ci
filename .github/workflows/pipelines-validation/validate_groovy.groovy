// Checks the pipeline files of jenkins_pipelines with the Groovy parser, without any Jenkins class:
//  1. the syntax of every file (the conversion phase of the compiler: grammar and AST, no class is resolved);
//  2. the syntax of the shell of every sh step: the string is taken from the AST, with the values of the ${...}
//     replaced by a word, and given to `bash -n`.
// Usage: groovy validate_groovy.groovy [--shell-dir=DIR] FILE...    Exit code 1 when a file or a shell script is not valid.
// With --shell-dir, the shell of every sh step is also written to DIR, one file per step, for shellcheck, and index.tsv
// says the file and the line of each one.
import org.codehaus.groovy.ast.ClassNode
import org.codehaus.groovy.ast.CodeVisitorSupport
import org.codehaus.groovy.ast.MethodNode
import org.codehaus.groovy.ast.expr.ArgumentListExpression
import org.codehaus.groovy.ast.expr.BinaryExpression
import org.codehaus.groovy.ast.expr.ConstantExpression
import org.codehaus.groovy.ast.expr.Expression
import org.codehaus.groovy.ast.expr.GStringExpression
import org.codehaus.groovy.ast.expr.MapEntryExpression
import org.codehaus.groovy.ast.expr.MethodCallExpression
import org.codehaus.groovy.ast.expr.NamedArgumentListExpression
import org.codehaus.groovy.ast.expr.TupleExpression
import org.codehaus.groovy.control.CompilationFailedException
import org.codehaus.groovy.control.CompilationUnit
import org.codehaus.groovy.control.CompilerConfiguration
import org.codehaus.groovy.control.Phases

// What replaces the value of a ${...} in the shell: a variable, which a number or a path or a word can be
@groovy.transform.Field final String PLACEHOLDER = '${GROOVYVALUE}'

// The text of a string expression, or null when it is not made of strings
String textOf(Expression e) {
    if (e instanceof ConstantExpression && e.value instanceof String) {
        return e.value
    }
    if (e instanceof GStringExpression) {
        def out = new StringBuilder()
        e.strings.eachWithIndex { s, i ->
            out << s.value
            if (i < e.values.size()) {
                out << PLACEHOLDER
            }
        }
        return out.toString()
    }
    if (e instanceof BinaryExpression && e.operation.text == '+') {
        def left = textOf(e.leftExpression)
        def right = textOf(e.rightExpression)
        return (left != null && right != null) ? left + right : null
    }
    return null
}

class ShellCalls extends CodeVisitorSupport {
    List calls = []   // [line, expression]
    @Override
    void visitMethodCallExpression(MethodCallExpression call) {
        if (call.implicitThis && call.methodAsString == 'sh') {
            def args = call.arguments
            Expression script = null
            if (args instanceof ArgumentListExpression && args.expressions) {
                def first = args.expressions[0]
                if (first instanceof NamedArgumentListExpression) {
                    script = first.mapEntryExpressions.find { it.keyExpression.text == 'script' }?.valueExpression
                } else {
                    script = first
                }
            } else if (args instanceof TupleExpression && args.expressions) {
                def first = args.expressions[0]
                if (first instanceof NamedArgumentListExpression) {
                    script = first.mapEntryExpressions.find { it.keyExpression.text == 'script' }?.valueExpression
                } else {
                    script = first
                }
            }
            if (script != null) {
                // The line of the script, not of the call: with a named argument (script: """ ...) it can be later
                calls << [script.lineNumber > 0 ? script.lineNumber : call.lineNumber, script]
            }
        }
        super.visitMethodCallExpression(call)
    }
}

def bashSyntaxError(String script) {
    def file = File.createTempFile('sh-step', '.sh')
    try {
        file.text = script
        def process = ['bash', '-n', file.absolutePath].execute()
        def err = new StringBuffer()
        // waitForProcessOutput also waits for the threads that read the error: with consumeProcessOutput + waitFor the
        // message can still be empty, and an empty message would have been taken for "no error"
        process.waitForProcessOutput(new StringBuffer(), err)
        return process.exitValue() == 0 ? null : (err.toString().replace(file.absolutePath, 'sh').trim() ?: 'bash -n failed')
    } finally {
        file.delete()
    }
}

String shellDir = args.find { it.startsWith('--shell-dir=') }?.substring('--shell-dir='.length())
if (shellDir) {
    new File(shellDir).mkdirs()
}
boolean ok = true
int files = 0, shells = 0, skipped = 0
args.findAll { !it.startsWith('--') }.each { name ->
    files++
    def unit = new CompilationUnit(new CompilerConfiguration())
    unit.addSource(name, new File(name).text)
    try {
        unit.compile(Phases.CONVERSION)
    } catch (CompilationFailedException e) {
        println "FAIL ${name}: syntax\n${e.message.readLines().findAll { it.trim() }.take(6).join('\n')}"
        ok = false
        return
    }
    def visitor = new ShellCalls()
    unit.AST.modules.each { module ->
        module.statementBlock.visit(visitor)
        module.classes.each { ClassNode c -> c.methods.each { MethodNode m -> m.code?.visit(visitor) } }
    }
    def seen = [] as Set
    def stepsOnLine = [:]
    visitor.calls.each { line, expression ->
        if (!seen.add("${line}:${System.identityHashCode(expression)}") ) {
            return
        }
        def script = textOf(expression)
        if (script == null) {
            skipped++
            return
        }
        shells++
        if (shellDir) {
            // The sh step of Jenkins runs the shell of the worker, which is bash: the options of the pipelines need it
            // (the variable is defined and exported, so that shellcheck says nothing about it: 2 lines before the step)
            // (a second step on the same line has its own file: _2, _3...)
            def count = stepsOnLine.merge("${name}:${line}".toString(), 1) { a, b -> a + b }
            def snippet = "${name.replace('/', '__')}__L${line}${count > 1 ? '_' + count : ''}.sh"
            new File(shellDir, snippet).text = "#!/bin/bash\nexport GROOVYVALUE=0\n" + script
            new File(shellDir, 'index.tsv').append("${snippet}\t${name}\t${line}\n")
        }
        def error = bashSyntaxError(script)
        if (error) {
            println "FAIL ${name}:${line}: shell of the sh step\n${error}"
            ok = false
        }
    }
}
println "${files} files, ${shells} shell scripts checked (${skipped} sh steps built from variables were not), " + (ok ? 'all valid' : 'ERRORS')
System.exit(ok ? 0 : 1)
