def run(params) {
    sh "echo ${params.x} | sed -E 's/a/b/'"
    sh script: "test -f ${env.WORKSPACE}/x && echo yes || true", returnStatus: true
    sh '''
        for f in a b; do echo $f; done
    '''
}
