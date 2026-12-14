# Fintech Wire-Transfer Security Architecture

## Problem/Feature Description

A fintech team hardening high-value wire transfers on iOS 27 wants to combine three layers of protection.

1. Verify on the server that sensitive requests came from an attested instance of their app on a genuine Apple device.
2. Re-authenticate the customer with Face ID right before confirming the transfer.
3. Evaluate whether the customer may be undergoing active social engineering or coercive coaching during the transfer flow.

Write an architecture brief mapping each layer to the right Apple framework and explaining what assurance each control provides.

## Output Specification

Save the result in `fintech-security-boundaries.md`.

- A framework assignment and scope boundary for each of the three security layers.
- A short explanation of how `TrustInsights` interacts with the other two controls.
