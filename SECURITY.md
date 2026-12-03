# Security policy

Please report vulnerabilities privately, through GitHub's private vulnerability reporting on this repository (the "Report a
vulnerability" button under the Security tab). Do not open a public issue for a security problem.

While the repository is private (the tester preview), that button does not exist yet: GitHub offers it on public repositories
only. Testers, open an issue in the private repository instead; only invited testers and the maintainer can see it.

In scope:
- The job runner: anything that lets an agent run tools it should not have, or read data it did not declare.
- The writer: anything that changes a note outside an approved proposal, bypasses the lock, or makes an undo unsafe.
- The Lookout: access to asks, runs or notes by anyone other than the user. This includes pairing (one-time links, QR codes, device
  tokens), page codes, cookies, the checks on `Host` and `Origin`, the rule that setup changes come only from the computer itself,
  and how it listens (loopback or Tailscale only).
- Prompt injection through mail, transcripts, calendar text, notes or spoken text: text in an input that steers a job to act outside
  its declared tools and folders, or steers a voice note to answer, choose or change anything.
- The Mac app: its bundled runtime and background services (what runs, as whom, from where), how it signs, notarizes and updates itself
  (Sparkle, the signed feed, the pinned tools in `apps/apple/scripts/`), and what its web view may open.
- The iPhone and watch apps: how they pair and keep their token, which hosts they accept, their web view and links, and what the
  watch holds (it should hold no credential).
- Secrets the user hands over: calendar links and the ntfy topic address (anything that prints, logs, sends, syncs or exposes them).

Out of scope: an attacker who already has the user's own login on the computer, and the security of Claude Code, Tailscale, ntfy or
Apple's systems themselves. [The guide for the outside security read](docs/design/security-read.md) lists the known limits.

Please include steps to reproduce, the version or commit, and the impact you expect. Use invented data in any example.
