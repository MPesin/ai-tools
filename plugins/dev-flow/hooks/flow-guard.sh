#!/usr/bin/env bash
# PreToolUse guard. Active while <project>/.claude/flow/current or /planning exists
# and belongs to this session (lib.sh: another session's pointer counts as absent;
# a planning pointer left behind past draft/diagnosing is stale: named once, not enforced).
#   Bash, PowerShell  -> no push or new PR from a subagent, no force/delete push,
#                        no pull/discard, no commit from a subagent or --amend,
#                        no posting, no publishing (commands.sh)
#   mcp__*            -> no MCP tools that write to external systems, except a
#                        new PR from the main session
#   Edit/Write/NotebookEdit -> per-agent write allowances (case table below)
#   Agent (Task)      -> a stage agent is spawned only at its own plan status (stage_gate);
#                        checked even without a pointer, since a missing pointer is the finding
HERE=$(printf '%s' "$0" | sed 's|[/\\][^/\\]*$||'); [ "$HERE" = "$0" ] && HERE=.
[ -f "$HERE/lib.sh" ] || HERE="${CLAUDE_PLUGIN_ROOT}/hooks"
source "$HERE/lib.sh"
source "$HERE/commands.sh"
HOOK_EVENT=PreToolUse

deny() {
  echo "dev-flow guard: $1" >&2
  exit 2
}

# stage_gate SUBAGENT_TYPE: the main session may spawn a dev-implement stage agent only
# when plan.md's status names that stage. This is what keeps status (which the hooks
# and the status panel read) in step with what is actually running: the skill text
# alone was skipped when planning and implementing were asked for in one reply.
stage_gate() {
  local agent=${1##*:} want pointer planning folder status
  case $agent in
    dev-implementer)    want=implementing ;;
    dev-reviewer)       want=reviewing ;;
    dev-fixer)          want='reviewing|human-review' ;;
    dev-review-triager) want=human-review ;;
    # Not gated: dev-planner and dev-plan-critic run under the planning pointer or
    # before Intake (harden mode); dev-debugger (the dev-debug plugin) runs under the
    # planning pointer (status diagnosing) or standalone for a diagnosis without a fix; dev-qa-impact
    # also runs standalone, with no plan or with another task's pointer in place;
    # dev-orchestrator (the orchestrate skill) is consulted at every status, during
    # planning and implementing alike. All five are read-only (write guard above).
    *) return 0 ;;
  esac
  POINTER_NAMES="current planning"
  find_flow_pointer \
    || deny "$agent runs inside /dev-flow:dev-implement, whose Intake writes <project>/.claude/flow/current and whose stages set status in plan.md before spawning. Run /dev-flow:dev-implement <plan path> instead of spawning $agent directly."
  # Another session's flow is not this session's to run: its agents would work
  # unguarded here, and its own session would lose track of them.
  [ "$POINTER_MINE" = 1 ] \
    || deny "$(foreign_notice "$POINTER"), and this session has no flow of its own, so $agent cannot run here. A checkout runs one flow at a time: continue that one in its session, or run it from this session with /dev-flow:load-flow (or /dev-flow:dev-implement <plan path>; its Intake writes $POINTER again, which hands the flow to this session: the other session's run then loses its guards and cannot spawn further stage agents, while agents it already has running stay guarded until they stop)."
  pointer=$POINTER
  POINTER_NAME_HINT=${POINTER##*/}
  # planning is checked by name: find_flow_pointer prefers current when both exist.
  # Its plan's status decides whether it gates: a stale one is named, not obeyed.
  # Another session's planning pointer does not gate this session. A genuine one
  # gates only its own task: beside a current pointer naming another task (one
  # parked at human review while a second task is planned), the stage agents
  # belong to that other task and run.
  planning="$FLOW_DIR/planning"
  if [ -f "$planning" ] && pointer_mine "$planning"; then
    if planning_stale "$planning"; then
      [ -f "$FLOW_DIR/current" ] && pointer_mine "$FLOW_DIR/current" \
        || deny "$STALE_NOTICE $agent runs inside /dev-flow:dev-implement, whose Intake writes $FLOW_DIR/current and whose stages set status in plan.md before spawning; run /dev-flow:dev-implement <plan path>."
    elif [ "$POINTER_NAME_HINT" = current ] && [ "$(path_key "$STALE_FOLDER")" != "$(path_key "$(head -n 1 "$pointer" | tr -d '\r')")" ]; then
      :   # another task's planning: the stage agents are this task's
    elif [ "$STALE_STATUS" = diagnosing ]; then
      deny "the bug is still being diagnosed ($planning exists; $STALE_FOLDER/plan.md has status: diagnosing). Finish /dev-debug:dev-debug first: the user confirms the cause (reply fix), the skill writes the fix plan, sets status: approved, deletes the planning pointer, then invokes /dev-flow:dev-implement <plan path>. Never implement from dev-debug."
    else
      deny "the plan is still being planned ($planning exists; $STALE_FOLDER/plan.md has status: ${STALE_STATUS:-none yet}). Finish /dev-flow:dev-plan first: apply the requested plan changes, get the user's explicit approval, set status: approved, delete the planning pointer, then invoke /dev-flow:dev-implement <plan path>. Never implement from dev-plan."
    fi
  fi
  # A pointer whose folder is gone switches every other guard off silently
  # (load_task_folder exits 0); here that is the finding.
  folder=$(normalize_path "$(head -n 1 "$pointer" | tr -d '\r')")
  [ -n "$folder" ] && [ -d "$folder" ] \
    || deny "$pointer names '${folder:-nothing}', which is not a folder, so the flow's guards are off. Write the absolute task folder path as its only line, or delete it and run /dev-flow:dev-implement <plan path> again."
  [ -f "$folder/plan.md" ] \
    || deny "$folder has no plan.md; $agent needs the task's plan with status $want. Point $pointer at the task folder, or run /dev-flow:dev-implement <plan path>."
  load_task_folder
  status=$(frontmatter_value status)
  case "|$want|" in *"|$status|"*) exit 0 ;; esac
  deny "plan.md has status: ${status:-<none>}, but $agent runs at status $want. Set status in $TASK_FOLDER/plan.md frontmatter to the stage you are starting (the hooks and the status panel read it), then spawn again."
}

# Another session's flow is active in this working tree and this command switches
# branches, discards or rewrites changes: that would also move or lose the other
# session's uncommitted work. Said once per session, as context and a terminal
# line; nothing is blocked, since sessions are kept apart on purpose.
cross_session_warning() {
  local re ro marker folder msg cmd
  re='(^|[^a-z0-9_])git([[:space:]]+[^[:space:]]+){0,3}[[:space:]]+(checkout|switch|restore|clean|rebase|merge|cherry-pick|revert|pull|stash|worktree|reset)([[:space:]]|$)'
  # The read-only forms of those subcommands, and `reset <path>` (an unstage):
  # they move nothing.
  ro='(stash[[:space:]]+(list|show)|worktree[[:space:]]+(list|lock|unlock)|reset([[:space:]]+-q)?[[:space:]]+[^-])'
  cmd=$(lower "${1:0:4000}")
  [[ $cmd =~ $re ]] || return 0
  [[ $cmd =~ $ro ]] && return 0
  AGENT_ID=$(json_field agent_id)
  POINTER_NAMES="current planning"
  find_flow_pointer || return 0
  [ "$POINTER_MINE" = 1 ] && return 0
  marker="$FLOW_DIR/cross-notified"
  grep -q -x -F "$SESSION_ID" "$marker" 2>/dev/null && return 0
  printf '%s\n' "$SESSION_ID" >> "$marker"
  folder=$(normalize_path "$(head -n 1 "$POINTER" | tr -d '\r')")
  msg="dev-flow: $(foreign_notice "$POINTER"): its task $folder (status: $(frontmatter_value status "$folder/plan.md")) is being worked on in this working tree, and a git command that switches branches, discards or rewrites changes here would also move or lose that session's uncommitted work. Nothing is blocked (sessions are kept apart on purpose); for unrelated work prefer a git worktree. Said once per session."
  printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"%s"}}\n' "$(json_escape "$msg")" "$(json_escape "$msg")"
}

tool=$(json_field tool_name)
case $tool in
  Agent|Task) stage_gate "$(tool_input_field subagent_type)"; exit 0 ;;
  Bash|PowerShell) cross_session_warning "$(tool_input_field command)" ;;
esac
load_task_folder

case $tool in
  Bash|PowerShell) check_command "$(tool_input_field command)" 0; exit 0 ;;
  mcp__*)          check_mcp_tool "$tool"; exit 0 ;;
  Edit|Write)      target=$(tool_input_field file_path) ;;
  NotebookEdit)    target=$(tool_input_field notebook_path) ;;
  *) exit 0 ;;
esac
[ -n "$target" ] || exit 0
target=$(normalize_path "$target")
base=${target##*/}

in_task() { path_under "$target" "$TASK_FOLDER"; }
in_flow() { path_under "$target" "$FLOW_DIR"; }

# only_file PATTERN: the agent may write nothing but $TASK_FOLDER/PATTERN
only_file() {
  if in_task; then case $base in $1) exit 0 ;; esac; fi
  deny "$AGENT_TYPE may only write $TASK_FOLDER/$1 (attempted: $target)."
}

# Files other agents or the main session own; implementer and fixer never edit them.
deny_flow_outputs() {
  in_task || return 0
  case $base in
    verify.log|review-*.md|plan-critique.md|qa-impact.md|human-review.md|needs-decision.md|violations.md)
      deny "$AGENT_TYPE may not edit $base with Edit/Write (append to verify.log with a shell command, >>; the other files belong to another stage)." ;;
  esac
}

# In the flow dir a subagent writes its own claim file and nothing else: the
# pointers and the other markers there are what the guards read.
own_claim() {
  in_flow || return 1
  case $base in
    "claim-${AGENT_ID:-*}") exit 0 ;;
  esac
  deny "$AGENT_TYPE may only write its own claim file in $FLOW_DIR (claim-${AGENT_ID:-<agent id>}; attempted: $target). The pointer files belong to the main session."
}

# While /dev-plan or /dev-debug runs, only the task folder and the flow dir are
# writable (never implement from the planning skill): for the main session, and
# for any subagent that is not one of the flow's own.
planning_limit() {
  [ "$POINTER_NAME" = planning ] || return 0
  in_task && return 0
  if [ -z "$AGENT_TYPE" ]; then in_flow && return 0; else in_flow && own_claim; fi
  if [ "$(frontmatter_value source)" = dev-debug ]; then
    deny "while /dev-debug:dev-debug runs ($POINTER names $TASK_FOLDER, status: $(frontmatter_value status)), writes are limited to that task folder (attempted: $target); the fix goes through the plan and /dev-flow:dev-implement. Continue with /dev-debug:dev-debug $TASK_FOLDER and confirm the cause, or, if the user has dropped it, /dev-flow:clear-flow switches this off (the task folder stays)."
  else
    deny "while /dev-flow:dev-plan runs ($POINTER names $TASK_FOLDER, status: $(frontmatter_value status)), writes are limited to that task folder (attempted: $target); nothing is implemented from the planning skill. Continue with /dev-flow:dev-plan and approve the plan, or, if the user has dropped it, /dev-flow:clear-flow switches this off (the task folder and plan.md stay; /dev-flow:load-flow brings it back)."
  fi
}

implementer_check() {
  own_claim
  deny_flow_outputs
  plan_has_packages || exit 0            # one implementer: plan.md, notes.md and any source file
  local claim_file="$FLOW_DIR/claim-$AGENT_ID" claim owns rel
  [ -f "$claim_file" ] \
    || deny "this plan has work packages: before editing, write your package id (P2, or 'all' when you run the whole plan) to $claim_file, then retry."
  claim=$(head -n 1 "$claim_file" | tr -d '\r[:space:]')
  [ "$claim" = all ] && exit 0
  if in_task; then
    case $base in
      plan.md)  deny "parallel implementers do not edit plan.md; report finished steps as [$claim] lines in notes.md (the main session ticks the boxes)." ;;
      notes.md) deny "parallel implementers append to notes.md with a shell command (>>), not Edit/Write, so concurrent appends do not overwrite each other." ;;
    esac
    exit 0
  fi
  owns=$(package_owns "$claim")
  [ -n "$owns" ] || exit 0               # no Owns line: nothing to enforce (the plan critic flags this)
  rel=$(rel_to_root "$target")
  printf '%s\n' "$owns" | matches_any_pattern "$rel" \
    || deny "package $claim does not own $rel (Owns: $(printf '%s' "$owns" | tr '\n' ' ')). Stop and report the step instead of editing outside your package."
  exit 0
}

case $AGENT_TYPE in
  dev-reviewer)       only_file 'review-*.md' ;;
  dev-plan-critic)    only_file 'plan-critique.md' ;;
  dev-qa-impact)
    # Not gated: it also runs standalone on another folder while this session's
    # task is parked, so the file name is the allowance, not the folder.
    [ "$base" = qa-impact.md ] && exit 0
    deny "dev-qa-impact may only write a file named qa-impact.md, in the task folder its prompt names (attempted: $target)." ;;
  dev-review-triager) only_file 'human-review.md' ;;
  dev-orchestrator)
    # Its two files, in the task folder its prompt names (one holding a plan.md):
    # like dev-qa-impact it may be consulted about a task that is not the one the
    # pointer names (a second task planned beside a parked one). It rules; the
    # main session applies the ruling to plan.md and the rest.
    case $base in
      orchestration.md|conformance.md) [ -f "${target%/*}/plan.md" ] && exit 0 ;;
    esac
    deny "dev-orchestrator may only write orchestration.md and conformance.md in a task folder (one holding plan.md; attempted: $target). It rules; the main session acts on the ruling." ;;
  dev-debugger)
    # diagnosis.md (or diagnosis-2.md for a second opinion) plus reproduction
    # scripts and captured output under debug/; never the source tree.
    if in_task; then
      case $base in diagnosis*.md) exit 0 ;; esac
      path_under "$target" "$TASK_FOLDER/debug" && exit 0
    fi
    deny "dev-debugger may only write $TASK_FOLDER/diagnosis*.md and files under $TASK_FOLDER/debug/ (attempted: $target). Never edit source, not even to instrument it: record what you would add under Open questions." ;;
  dev-planner)
    in_task || deny "dev-planner may only write inside $TASK_FOLDER (attempted: $target)."
    exit 0 ;;
  dev-fixer)
    own_claim
    deny_flow_outputs
    in_task && [ "$base" = plan.md ] && deny "dev-fixer does not edit plan.md; it appends to notes.md."
    exit 0 ;;
  dev-implementer) implementer_check ;;
  '')
    # Main session. The way out is named in the refusal: this is the one where
    # clearing the flow is right, when the user has dropped the plan.
    planning_limit
    exit 0 ;;
  *)
    # Any other subagent (general-purpose, Explore, another plugin's): the same
    # limit as the session that spawned it, and never the pointer files.
    planning_limit
    in_flow && own_claim
    exit 0 ;;
esac
exit 0
