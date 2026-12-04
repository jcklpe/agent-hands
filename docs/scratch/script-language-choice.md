---
status: captured
---
# Script language choice
Is there a faster, better or more structured language than Python for Agent Hands' scripts? Rust shows what is wanted: speed, strict typing and clear failure modes make it easier to build with agents. But a compiled language seems a poor fit for scripts run straight from the checkout, so look at other options.

Candidates worth comparing when this is picked up:
- TypeScript on Deno or Bun: strict types, runs from source without a build step, single-file scripts, and Deno's permission flags limit what a script can reach.
- Go: compiles fast enough that `go run` behaves like a script, has explicit error values and builds one static binary per platform.
- Rust after all: `cargo` can build on first run, and prebuilt release binaries would avoid compiling on each machine.
- Python with stricter checking: `pyright` or `mypy` in strict mode and typed data models, which keeps the current code and uv environments.

Questions to answer: setup cost on macOS, Linux and Windows; how a capability declares and locks its runtime, as uv does now; startup time for short commands; and how much existing code would move.
