package org.jenkinsci.plugins.workflow.steps

// Stand-in for the Jenkins class, so the helpers can be loaded and tested without Jenkins. Like the real one it is an
// InterruptedException with a list of causes, each with a shortDescription.
class FlowInterruptedException extends InterruptedException {
    List causes

    FlowInterruptedException(List causes = []) {
        this.causes = causes
    }
}
