# Modules

A module is a folder with:

- `module.toml`: the manifest (id, folders it may write and how, jobs with their schedule, inputs, data kinds and model, and
  settings). The format is in CONTRACTS.md section 4.
- `prompts/`: the prompt file for each job.
- code and tests: any code the module needs, with tests that use invented data only.

Each job declares the data it reads and the folders it writes. The kernel refuses anything outside that declaration.
