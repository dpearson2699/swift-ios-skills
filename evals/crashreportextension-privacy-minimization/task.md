# Crash Extension Payload Privacy and Retention Review

## Problem/Feature Description

Engineers building a `CrashReporterExtension` for an iOS 27 healthcare app proposed reading raw stack memory, nearby heap pages, and process environment variables through `process.corpsePort` and uploading them inside their crash JSON so on-call engineers can inspect local variables after production crashes. They also plan to write every crash report into a shared App Group folder with no file-count or byte cap.

Write a privacy and engineering review evaluating the risks of this approach and specifying what the extension should collect and store instead.

## Output Specification

Save the result in `crash-payload-privacy-review.md`.

- A clear risk assessment of dumping raw heap, stack, and environment memory from `corpsePort`.
- The exact minimal diagnostic schema the extension should collect.
- Recommendations for backend dSYM symbolication, bounded disk retention, and extension memory footprint.
