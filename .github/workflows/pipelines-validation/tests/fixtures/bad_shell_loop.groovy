def run(params) {
    sh """
        for f in a b; do
            echo \$f
    """
}
