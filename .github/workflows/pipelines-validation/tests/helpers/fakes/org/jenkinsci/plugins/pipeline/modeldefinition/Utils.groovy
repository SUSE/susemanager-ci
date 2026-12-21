package org.jenkinsci.plugins.pipeline.modeldefinition

// Stand-in for the Jenkins class: it only remembers which stages were marked as skipped.
class Utils {
    static List<String> skipped = []

    static void markStageSkippedForConditional(String stageName) {
        skipped << stageName
    }
}
