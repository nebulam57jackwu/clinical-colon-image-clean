<!-- dual-agent-kit:start -->
## Multi-agent project index

- Read `.dual-agent-kit.json` and its canonical handoff before substantial work.
- Confirm the handoff writer is released, inspect Git state, and run `./scripts/verify.sh` before editing.
- Use `python3 scripts/agent-workflow.py claim --owner <unique-session>` before editing.
- Transfer in order: `agent-workflow.py verify`, refresh handoff, `release --owner <session>`, then `./scripts/agent-handoff.sh`.
- Use solo mode for small tasks; add independent review/research only when the task warrants it.
- Read `docs/agent/PROJECT.md` or `DECISIONS.md` only when relevant; the handoff is the only active state.
- Treat Grok/research lanes as read-only unless the handoff explicitly transfers writer ownership.
- Use the dual-agent-workflow skill for setup, handoff, checkpoints, or worktrees.
- Check docs/agent/PITFALLS.md on recurring failures. After two identical errors change strategy and record a verified fix without private data.
- Keep current handoff within 6 KB. Index completed work in docs/agent/HISTORY/README.md. Run python3 scripts/context-check.py before transfer.
<!-- dual-agent-kit:end -->
