# Security policy

Please report vulnerabilities privately, through GitHub's private vulnerability reporting on this repository (the "Report a
vulnerability" button under the Security tab). Do not open a public issue for a security problem.

In scope:
- The job runner: anything that lets an agent run tools it should not have, or read data it did not declare.
- The writer: anything that changes a note outside an approved proposal, bypasses the lock, or makes an undo unsafe.
- The Lookout: access to asks, runs or notes by anyone other than the user.
- Prompt injection through mail or transcripts: text in an input that steers a job to act outside its declared tools and folders.

Please include steps to reproduce, the version or commit, and the impact you expect. Use invented data in any example.
