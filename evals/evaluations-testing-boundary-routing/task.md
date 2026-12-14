# Quality Testing Architecture Across Deterministic and AI Code

## Problem/Feature Description

An iOS 27 team maintains one repository containing traditional business logic, a Foundation Models email classifier, and a custom converted PyTorch `.aimodel`. Organize the three checks so pull requests stay fast.

1. Verify deterministic currency and tax rounding rules in `InvoiceCalculator`.
2. Measure whether a prompt rewrite improves support-email classification accuracy across 100 labeled examples using `SystemLanguageModel`.
3. Verify that a newly exported `.aimodel` matches its PyTorch reference tensor outputs numerically on Apple silicon.

Write a short architecture decision note assigning each verification task to the right Apple framework or developer tool, and explain how to organize test plans so pull-request checks remain fast.

## Output Specification

Save the result in `testing-strategy-boundaries.md`.

- A tool and framework recommendation for each of the three goals with clear reasoning.
- Test-plan or suite-isolation guidance for keeping CI responsive.
