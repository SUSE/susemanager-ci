// Valid for Groovy and for bash -n, but shellcheck says it is an error (a variable name cannot start with a number).
// Two steps on one line: the second must not overwrite the first.
def run(params) {
    sh '2a=1'; sh 'echo ok'
}
