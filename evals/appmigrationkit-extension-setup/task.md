# Document Migration Setup Review

## Problem/Feature Description

A document editor team maintains a multi-target Apple app for iPhone, iPad, and Mac Catalyst and is preparing a migration path for users moving from the Android version of the app. The Android app can provide a directory of user documents and metadata during device setup. The Apple team needs a concise implementation brief before they create the migration target.

The brief should cover the shape of the extension, how it participates in import and optional export, what entitlement, OS version, and target coverage rules apply across iPhone, iPad, and Mac Catalyst, how the extension reaches the containing app's files, and what the installed app should do when it launches after migration.

## Output Specification

Create `document-migration-setup.md` with a source-grounded setup brief. Include Swift or entitlement snippets only where they make the setup unambiguous.
