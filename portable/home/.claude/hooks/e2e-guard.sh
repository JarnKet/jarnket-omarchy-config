#!/bin/bash
# PreToolUse hook (Bash, Monitor): local E2E runs must go through e2e-run, which allows one
# run on the machine at a time, caps its memory and stops what it leaves behind.
# Refuses `playwright test`, and `test:e2e` / `test:smoke` package scripts, unless the
# command uses e2e-run. Quoted text is ignored, so searching for these words is fine.
# A command that only mentions them (a heredoc writing docs) can end with
# `# e2e-guard: not a test run`.

input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)
[ -n "$cmd" ] || exit 0

case "$cmd" in
  *e2e-run* | *'e2e-guard: not a test run'*) exit 0 ;;
esac

# Drop quoted strings so `grep "playwright test"` and the like do not trip the guard.
bare=$(printf '%s' "$cmd" | sed -E "s/'[^']*'//g; s/\"([^\"\\\\]|\\\\.)*\"//g")

if printf '%s' "$bare" | grep -Eq '(^|[^[:alnum:]_.-])playwright[[:space:]]+test([[:space:]]|$)|(^|[[:space:]:])test:(e2e|smoke)([[:space:]]|$|[^[:alnum:]_-])'; then
  reason="Local E2E runs go through e2e-run: one run on this machine at a time, capped at 6G, and it stops the servers the run leaves behind. Re-run as: e2e-run <the same command>, e.g. e2e-run pnpm exec playwright test e2e/<file>.spec.ts. Run only the specs your change touches; CI runs the full suite on push. For a page check without a test suite, use agent-browser instead."
  jq -n --arg r "$reason" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
fi
exit 0
