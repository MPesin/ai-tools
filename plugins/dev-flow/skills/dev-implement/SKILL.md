---
name: dev-implement
description: Use when the user wants to implement an approved plan and take it through review in any project — Implement, Claude code review, fix findings, human code review, fix human findings, QA impact — with each Claude stage run by a subagent. Starts from an approved plan path produced by /dev-flow:dev-plan or by the dev-debug plugin's /dev-debug:dev-debug, or written by hand. Trigger on "/dev-implement", "implement this plan", "run the dev flow", "implement and review this plan".
argument-hint: "<plan.md or task folder>"
---

# Dev Implement

Orchestrate from the main session. Each Claude stage runs in its own subagent; the human gates are you stopping and waiting for the user. Subagents cannot ask the user questions or spawn subagents, so the main session owns coordination.

State between stages is files in the task folder, never chat summaries. Plan structure, folder layout, pointer files, lite criteria and work packages are defined in `${CLAUDE_PLUGIN_ROOT}/skills/dev-implement/plan-format.md`.

## Rules

- Work in the current project. Do not assume a language, framework, repo layout, or hosting platform; discover them.
- Commit as the work goes, from the main session (see **Commits** below). Push the branch and open the PR from the main session when the user asks, at any stage (usually at the human-review gate); never on your own initiative, never from a subagent, never a force push. Never comment, reply, review, merge or update work items: the user does that.
- Hard rules live in the agent files. Spawn agents by their plugin-scoped names: `dev-flow:dev-implementer`, `dev-flow:dev-reviewer`, `dev-flow:dev-fixer`, `dev-flow:dev-review-triager`, `dev-flow:dev-planner`, `dev-flow:dev-qa-impact`. Prompts carry only task data and paths. If an agent is missing, fall back to `general-purpose` and paste that agent's rules into the prompt, and tell the user that the hooks then treat it as a subagent of no known kind: it cannot commit, push or post, but gets no per-agent write limits and no working-tree check. Do not use a review tool tied to a different hosting platform than the project uses.
- Update `status` (and `review_round`) in `plan.md` frontmatter at every stage transition, before spawning the stage's agent. The hooks and the status panel read them, and the guard refuses to spawn an agent at the wrong status: `dev-implementer` needs `implementing`, `dev-reviewer` `reviewing`, `dev-fixer` `reviewing` or `human-review`, `dev-review-triager` `human-review`. None of these four can be spawned while a `.claude/flow/planning` of this session names this task (or exists with no `current` beside it), while this session has no pointer (another session's does not count), or while `current` points at a missing folder or one without `plan.md`. A `planning` pointer for another task (one being planned while this one waits at human review) does not gate them. `dev-qa-impact` is not gated (it also runs standalone).
- Do not advance past a human gate without an explicit user reply. Under `/dev-flow:orchestrate` (`plan.md` has `orchestrate: on`), the `dev-orchestrator` agent's ruling stands in for that reply at the gates `${CLAUDE_PLUGIN_ROOT}/skills/orchestrate/gates.md` lists; the push and the PR still need the user's word, given at that run's kickoff; nothing else here changes.
- Never run subagents with `isolation: "worktree"`: a subagent worktree starts from the default branch without the work of earlier waves, and nothing merges it back. All work happens in the one working tree.
- After every subagent returns, check `violations.md` in the task folder. If it gained lines, show them to the user and stop before committing; the user decides whether to keep or revert those changes.
- The hooks: while `<project>/.claude/flow/current` exists and belongs to this session (the hooks stamp it with the session that wrote it, as `session: <id>` on its second line; another Claude Code session on the same checkout is neither guarded nor notified by it), the plugin blocks a push, pull, merge, branch change, restore or new PR from any subagent, a force, delete or tag push and a rebase from anyone, `git clean` and branch switches, a commit from any subagent, `git commit --amend`, commenting, merging, work items and publishing (Bash, PowerShell and MCP tools); the main session runs the rest on request (push, pull, merge, a new branch, a restore of named files, stash), limits what each agent may write, refuses to let an implementer or fixer finish without this run's build/test output in `verify.log`, compares the working tree before and after each read-only agent, and notifies the user at the gates. A refused command is not a reason to clear the flow: say what was refused and give the user the command to run themselves. `/dev-flow:clear-flow` (or deleting the pointer file) abandons the run: the guards go off and the stage agents cannot be spawned until Intake writes the pointer again. Suggest it only when the user wants to stop the run, never to push, open the PR or finish (stage 6 and the final report finish the run).

## Commits

The flow commits each stage's work so the branch carries the history of the run; the user reviews the commits, and the branch is pushed (by the user, or by the main session when the user asks) to keep the remote up to date. Skip them only when `commits: off` (below).

- **Who.** Only the main session commits. Subagents leave their changes uncommitted and the hooks refuse a commit from one: parallel implementers share one index, so one's `git add` would sweep in another's half-done files.
- **When.** After each implementation package (one commit per package, wave by wave, the `Integration` package last) or after the single implementer; after each `dev-fixer` run in stage 3 and in stage 5. Review, triage and QA change no source and commit nothing. Only while no dev-flow agent is running (wait for the whole wave, and for any agent running in the background), never before a stage's `violations.md` lines are settled with the user, and never a stage that changed nothing.
- **What.** Only the files the stage changed, named twice: `git add -- <paths>` (so new files are known to git), then `git commit -m "<message>" -- <paths>`. The paths after `--` make the commit hold exactly those files, whatever else is staged (by the user before the run, or by an agent's `git add`); a plain `git commit` would take the whole index. Never `git add -A`, `git add .` or `git commit -a`, which would take in the user's own uncommitted work. For a package, its changed files are the ones matching its `Owns`; otherwise `git status --porcelain` now, minus the paths listed under `## Context` as left out (Intake). Never the task folder or `.claude/flow/` (Intake excludes `.claude/plans/` and `.claude/flow/` from git status).
- **Message.** The project's convention (`git log --oneline -20`, and CLAUDE.md or contributing guidance); otherwise `<task>: <package or step title>` for implementation, `<task>: fix review-<N> F1, F3` for a fix round, `<task>: address review comments` for stage 5.
- **Never** `--amend` or `git reset --soft` (the hooks refuse both), `--no-verify`, a force push, or a push the user did not ask for. When the user asked for the branch to be kept pushed, push after each commit (`git push`, with `-u origin HEAD` the first time). When the commit fails (a pre-commit hook, a signing prompt), show its output and stop; the user decides.

## Stages

### 1. Intake

Input is a plan path or task folder, or a PR/review reference (which jumps to stage 5, and still needs the task folder, the `current` pointer and `status: human-review`; otherwise run Intake on the task's plan first). Run Intake in full every time, including when `/dev-flow:dev-plan` hands over in the same turn because the user approved and asked to implement in one reply.

- A bare task description: ask once whether to run `/dev-flow:dev-plan` in draft mode first; otherwise tell the user to run it.
- Validate `plan.md` against `plan-format.md`. If `source: manual` has gaps, list them, then either ask the user to fill them or, if they agree, spawn `dev-planner` in harden mode (adds paths, verification, and facts without changing decisions). Write `<project>/.claude/flow/current` (below) before spawning it, so the hooks confine it to the task folder and compare the working tree; if the user then does not re-approve, delete `current` again. The user re-approves.
- Require `status: approved` (or a later status when resuming). At `status: draft`, or while `<project>/.claude/flow/planning` exists, never set `approved` yourself, whatever started this skill (the panel's Implement button included): approval is an explicit user reply inside `/dev-flow:dev-plan`. Say the plan is not approved, point at the open findings in `plan-critique.md` if it exists, and stop.
- Set `mode` from the lite criteria unless the user forced one. Set `base` to the merge-base with the default branch if it is empty.
- Branch: say which branch the run will commit to (`git symbolic-ref --short HEAD`). When it is the default branch, or HEAD is detached, ask once whether to create a branch for the task first (`git switch -c <name>`; the hooks allow a new branch at HEAD from the main session) or commit where it is. Never switch to an existing branch: the user does that.
- Commits: unless `commits:` is already set, set `commits: on`, or `off` when the user asked for no commits. With `on`, run `git status --porcelain`; when it lists anything outside the task folder and `.claude/flow/`, that is the user's own uncommitted work: ask once whether to commit it first as their own commit (then commit exactly those paths with their message), leave it out of the flow's commits, or set `commits: off`. Left-out paths go under `## Context` in `plan.md` as `Uncommitted before the flow, left out of its commits: <paths>`. If a stage later changes one of them, ask before committing it.
- If `<project>/.claude/flow/current` already exists, read it: its second line, `session: <id>`, names the session that runs that flow. When it points at this task's folder, writing it again resumes the run in this session (and ends it in the session that had it, if that was another). When it points at another task, stop and ask: a checkout runs one flow at a time, so the user either finishes or abandons that one (in its own session, or by deleting the pointer) or runs this task in a git worktree. Never overwrite it unasked.
- Create missing folder files (`notes.md`) and write the absolute task folder path as the only line of `<project>/.claude/flow/current` (create the directory). The plugin's PostToolUse hook adds `session: <this session>` right after that write. From here on the hooks are active, in this session and its subagents only.
- Resume: continue from the frontmatter's `status` and `review_round`. At `blocked`, stop and let the user decide: more fix rounds, fixing by hand, or ending the run. To continue, set `status: reviewing` first (the guard refuses reviewer and fixer at `blocked`) and count fix rounds from the allowance the user gave.

### 2. Implement (`dev-implementer`)

Set `status: implementing` in `plan.md` before the first Agent call; the guard refuses to spawn `dev-implementer` at any other status.

If the plan has work packages, run them in waves: all packages whose dependencies are done start together as parallel `dev-implementer` subagents (several Agent calls in one message). Each prompt contains only the task folder path, project root, plan path, and its package id. The hooks hand each implementer the path of its claim file at start and refuse edits outside its package's `Owns`; you pass nothing else. Wait for the whole wave before starting the next. After each wave read the `[Pn]` lines in `notes.md`, tick the matching `- [x]` boxes in `plan.md` yourself, check `violations.md`, and stop on any package that reported a blocked step or a file it does not own. Then commit each finished package of the wave on its own (**Commits**), before the next wave starts. The `Integration` package runs last, alone.

Plans without packages run as one implementer whose prompt contains only the task folder path, project root and plan path. It ticks `plan.md` itself; commit its changes when it returns. A bug-fix plan (`source: dev-debug`) is always sequential: the implementer writes the regression test first and appends its failing run to `verify.log` before fixing; if it reports that the test passed before the fix, stop and show the user, since the diagnosis or the test is wrong.

The implementer takes a test baseline first, implements, runs the project's build and test commands and appends them with their raw output to `verify.log`, and writes discrepancies to `notes.md`.

### 3. Review/fix loop (`dev-reviewer`, `dev-fixer`)

Set `status: reviewing`. Rounds alternate review → fix → review; the loop always ends on a review, never on an unreviewed fix.

1. Increment `review_round` to N and spawn a brand-new `dev-reviewer`; never resume one. Give it only the task description, the task folder path, and the file path `review-N.md`. Do not pass implementer output, changed-file lists, results, or previous findings. It writes `review-N.md` (findings F1, F2, ... with severity and file:line) and returns only the path and counts.
2. Read `review-N.md`. A finding is *previously disputed* when `notes.md` holds a `DISPUTED` line from the fixer for the same file within a few lines, or for the same issue, from an earlier round. Append those to `needs-decision.md` in the task folder (the notify hook alerts the user) and leave them out of the fix list.
3. If no Critical/Major/Mid findings remain to fix, go to stage 4.
4. If the number of fix rounds so far equals the cap (3 in full mode, 1 in lite mode), set `status: blocked`, report the open findings, and stop.
5. Spawn `dev-fixer` with the `review-N.md` path and the IDs to fix. It fixes them, or disputes them with evidence in `notes.md`, and returns per-ID outcomes. Commit the fixes (`<task>: fix review-N F1, F3`, the fixed IDs). Go to 1.
6. Low findings are listed for the user, not fixed.

### 4. Human review (gate)

Set `status: human-review`. Report the run's commits (`git log --oneline <base>..HEAD`) and anything left uncommitted, the `verify.log` tail, the round count, Low findings, and disputed findings. Offer a PR description drafted from `plan.md` and `git diff <base>...HEAD`, and offer to push the branch and open the PR with it. Stop. The notify hook alerts the user.

The user's reply decides what follows:
- **Push / open the PR.** Push (`git push -u origin HEAD`) and open the PR with the project's hosting tool (`gh pr create`, `glab mr create`, `az repos pr create`, or the MCP `create_pull_request` tool) using the drafted description. The hooks allow both from the main session. A push rejected as non-fast-forward (a reviewer committed a suggestion on the PR branch) is followed by `git pull --no-rebase` (or `--ff-only`), the conflicts shown to the user if any, then pushed again; never `--force`. Then report the PR link and wait at this gate for review comments, unless the same reply also says the review is done.
- **Review comments or a PR reference.** Stage 5.
- **The review is done** ("everything works", "looks good", "QA impact", the panel's QA impact button, `/dev-flow:dev-qa-impact` on this task). Stage 6, after the push and PR if those were asked for too.

Never clear the flow to push, open the PR or reach stage 6.

### 5. Fix human findings (`dev-review-triager`, then `dev-fixer`)

1. `dev-review-triager` fetches unresolved comments (PR reference) with the session's read-only tools for the project's hosting platform, or uses pasted comments, and writes `human-review.md`: each item `fix` or `reply-only` with reasons, draft replies, and a `## Proposed checklist additions` section. It never posts.
2. `dev-fixer` gets the `human-review.md` path and applies the `fix` items. Commit them (`<task>: address review comments`).
3. Show the proposed checklist additions and append only the ones the user confirms to the project's `review-checklist.md` (the location named in project guidance, otherwise `.claude/review-checklist.md`).

Report the fixes, their commit and the draft replies, and offer to push the fix commit (push when the user asks). The user posts the replies. Then wait at the gate (`status: human-review`) for further comments, or go to stage 6 when the user says the review is done.

### 6. QA impact (`dev-qa-impact`)

The last stage that writes, so it describes the final code. Set `status: qa-impact`. Spawn `dev-qa-impact` with the task folder path, project root, `base`, and `specs:`. It fills the fixed template in `${CLAUDE_PLUGIN_ROOT}/skills/dev-qa-impact/qa-impact-template.md`. Show its overall risk, the top regression tests and the number of differences from the requirements, then the path to `qa-impact.md`. If code changes after this point, re-run it.

## Final report

Show the task folder path, a per-stage summary, the run's commits (`git log --oneline <base>..HEAD`), the evidence quoted from `verify.log`, unresolved items, and the next human action (push and open the PR, when not done yet: offer to do both). Set `status: done` and rename `<project>/.claude/flow/current` to `<project>/.claude/flow/finished` (the Stop hook sends the "done" notification and removes it together with the run's marker files).
