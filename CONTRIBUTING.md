# Contributing

Use Python 3.11+ and Node.js 20+. The offline suite has no third-party packages. Run these commands from the checkout.

```sh
python3 -IS scripts/check.py
python3 -IS scripts/demo.py
```

On a Mac with the desktop app already installed, run `python3 -IS scripts/smoke.py`. This starts the local app-server against a temporary Codex home. It does not send messages. Keep the fixture isolated. Never point the smoke test at a real profile.

Use synthetic records and temporary directories in regression tests. Include a failure or interruption case for every new write operation. Keep Python and JS checks independent of the current working directory. Update both quick starts and document any new permission or stored data. Before publishing, use a clean checkout and inspect every tracked file, the license attribution and the ZIP contents.

For a compatibility report, include OS and runtime versions, the event name and a minimal reproduction with invented identifiers. Do not attach local state or raw transcripts. See [security guidance](SECURITY.md).
