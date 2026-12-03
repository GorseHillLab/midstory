# Modules

A module is a folder with:

- `module.toml`: the manifest (id, folders it may write and how, jobs with their schedule, inputs and model, and settings). The
  format is in CONTRACTS.md section 4, and [writing a module](../docs/writing-a-module.md) explains it step by step.
- `prompts/`: the prompt file for each job.
- `README.md`: what it does, in plain words.

No code of a module's own runs: a community module is a manifest, prompts and tests, and the kernel does the rest. Tests use
invented data only.

Each job declares the data it reads (its `inputs`, from which the kernel works out the kinds of data and whether they are
untrusted) and the folders it writes. The kernel refuses anything outside that declaration.
