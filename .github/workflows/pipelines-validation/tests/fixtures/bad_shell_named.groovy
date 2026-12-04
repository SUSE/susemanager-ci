def run(params) {
    sh script: "if [ -f x ]; then echo y", returnStatus: true
}
