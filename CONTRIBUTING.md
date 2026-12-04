# Contributing

Thanks for looking. Midstory is early, so please open an issue to talk through a change before you write a large one.

Send changes as a pull request from your own fork. `main` and the release tags are protected: changes reach `main` only through
a reviewed pull request, and only the maintainer makes release tags.

Ground rules:

- **Modules declare what they touch.** Every module declares the data it reads and the folders it writes, in its manifest
  (CONTRACTS.md sections 3 and 4). A job that reads untrusted text (mail, transcripts, web pages) never gets shell, write, send
  or network tools.
- **Invented data only.** Tests, fixtures, examples and docs use invented people, places and accounts such as "Pat Example",
  "Example Corp" and `example.com`. No real names, addresses, hosts, accounts or paths from anyone's machine.
- **Prompt-injection tests.** Every new input path gets a prompt-injection test with invented data.
- **Leak scanner.** Run `tools/dev-setup.sh` once, which installs the pre-push hook. The leak scanner must pass on every push.
  Do not bypass it, and do not weaken its patterns to get a push through.
- **No employer or client material.** Do not contribute code or content from any employer or client, or from anyone's private
  notes, mail or messages.
- **Tests.** Run `uv run pytest` before you push. Tests never touch the network, your real home folder or a real notes folder.
- **Finding your way.** [The code map](docs/design/code-map.md) lists every source file (a new one needs a line there; a test checks), and
  [the security-read guide](docs/design/security-read.md) explains the trust boundaries.
- **Demo video and README pictures.** [How to make them](docs/demo-video-and-pictures.md): the demo video, its voiceover and the
  pictures in the README and the guides.

Commits:

- Keep each commit to one change, with tests passing.
- If an AI tool helped write the change, end the commit message with a `Co-Authored-By:` line.
- Never add a session link to a commit, pull request, code or docs.
