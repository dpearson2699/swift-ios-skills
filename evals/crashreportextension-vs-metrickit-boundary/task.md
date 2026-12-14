# Production Crash and Hang Telemetry Architecture Decision

## Problem/Feature Description

An iOS 27 product engineering team wants daily production hang histograms, per-event hang call stacks, memory-exception diagnostics, and standard crash stack trees sent to their internal observability dashboard. They do not want to maintain Mach corpse-port parsing or add a new app extension target unless strictly necessary. They still support iOS 26 and Mac Catalyst customers. One engineer suggested building a `CrashReportExtension` to cover all of these signals.

Write a short architecture decision note recommending the right Apple framework, explaining what `CrashReportExtension` does outside the crashed process, and covering how to handle unsupported deployments like iOS 26 and Mac Catalyst.

## Output Specification

Save the result in `crash-telemetry-decision.md`.

- A clear recommendation for the team's telemetry requirements.
- Decision criteria separating `MetricKit` from `CrashReportExtension`, including out-of-process custom crash reporting scope and unsupported deployments.
