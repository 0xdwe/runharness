# Security

RunHarness keeps health data and keys on your computer, and passes text from runs and documents to an AI. If you find a way to abuse
that, please report it privately.

**Don't open a public issue.** Use [Report a vulnerability](https://github.com/0xdwe/runharness/security/advisories/new). Say what an
attacker could do, what they would need first, and how to reproduce it. Leave out real keys and training data.

## In scope

- Reading keys or training data without permission, including from another device on the network
- Getting past phone pairing, or past the rule that only you can approve changes
- Text in a run name, note or document that makes the AI change data or reveal it
- Writing to a calendar without approval, or deleting something RunHarness didn't create
- Any way to switch off the medical stop

## Out of scope

- Attacks that need control of your computer account already
- Problems in the AI, Intervals.icu or COROS themselves

With `--phone`, traffic on your home network is not encrypted. That is known, and the app says so. Use it only on Wi-Fi you trust.

Only the latest version gets fixes.
