---
name: dev-plan
description: Use when the user wants to plan a task, bug, or work item before implementing it — "/dev-plan", "plan this task", "let's plan X together" — or to continue a plan still at draft ("/dev-plan <task folder>"). Produces an approved plan in the standard format (interactive with the user, or drafted by a planner subagent), reviewed by a plan critic before approval. Never implements; hand the approved plan path to /dev-flow:dev-implement.
argument-hint: "[task, work item, or task folder to continue]"
---

# Dev Plan

Produce a plan that satisfies `${CLAUDE_PLUGIN_ROOT}/skills/dev-implement/plan-format.md` (read it first; it defines the task folder, frontmatter, pointer files, work packages and required headings). End by setting `status: approved` and printing the plan path. This skill never implements anything.

## Hard rules

- Never edit source code. The only files you write are in the task folder and `.claude/flow/planning`. While the `planning` pointer exists and belongs to this session (the hooks stamp it with the session that wrote it, as `session: <id>` on its second line) they refuse every other write from the main session; another Claude Code session on the same checkout is not affected by it.
- Never commit, push, or post anywhere.
- Read the project's own guidance (CLAUDE.md, AGENTS.md, README, instruction files) first; project rules override this skill. Check the project's plans/handoffs/notes locations for existing work on the task ID.
- A bug whose cause is not yet known is not planned here: suggest `/dev-debug:dev-debug` (the dev-debug plugin), which finds and verifies the cause first and then writes the fix plan. Plan a bug here only when the cause is already confirmed.
- Approval must be an explicit user reply. Set `status: approved` only then. Under `/dev-flow:orchestrate` (`plan.md` has `orchestrate: on`), the `dev-orchestrator` agent's ruling stands in for that reply at the gates `${CLAUDE_PLUGIN_ROOT}/skills/orchestrate/gates.md` lists (open questions, the critique, approval); nothing else in this skill changes.

## Start

1. If `<project>/.claude/flow/planning` already exists, read it first: another plan or diagnosis is in progress, in this session or in another one on this checkout (its second line names the session). Ask whether to continue that one (`/dev-flow:dev-plan`, or `/dev-debug:dev-debug <its folder>`), abandon it (delete the pointer), or plan the new task in a git worktree; never overwrite it unasked. Then create the task folder and write its absolute path as the only line of `<project>/.claude/flow/planning` (create the directory); the hooks add the session line. To continue a plan started in an earlier session, write the pointer again the same way: one stamped by another session guards nothing here.
2. Ask once: "Paste the relevant PRD/HLD sections, or give a work item / ticket reference (or say none)." Save them per **Specs intake** in `plan-format.md` and list them in `specs:`. The user can add specs at any point; append them the same way.
3. Choose the mode.

## Choosing the mode

- **Interactive** if the user says "together", "discuss", or "back and forth", or the task is ambiguous.
- **Draft** if the user wants it done for them.
- Otherwise ask once: "Plan interactively with you, or have a planner subagent draft it?"

## Design for parallel subagents

Prefer plans that `dev-implement` can run in parallel subagents. Split the work into work packages as defined in `plan-format.md` (one-line comma-separated `Owns`, explicit `Depends on`, shared touchpoints in an early or final package, parallel-safe package-scoped verification). Say in the summary which packages form each wave. If the task is small or tightly coupled, write one sequential package and say why. Ask the user only when the split is a real design choice.

## Interactive mode

Main session only; no planner subagent.

1. Write `plan.md` early with `source: dev-plan-interactive`, `status: draft`, `review_round: 0`.
2. Explore the code yourself (use `Explore` for broad searches) and record verified facts with evidence.
3. Ask the user one or two questions at a time. Update `plan.md` as decisions are made; keep unresolved items under `## Open questions` in the file.

## Draft mode

1. Spawn `dev-flow:dev-planner` with only the task, the project root, the task folder path, and `specs:` (it designs work packages per `plan-format.md`). Tell it `source: dev-plan-draft`.
2. Show the user the returned summary and open questions.
3. If they want changes, continue the same planner via SendMessage, or spawn a fresh one pointed at the existing `plan.md`, and show the result again.

## Before approval

Unless the plan qualifies as lite (or the user forced lite), spawn a fresh `dev-flow:dev-plan-critic` with only the plan path, the project root, and `specs:`. Show the user the counts from `plan-critique.md` and its Blocking items. The user decides what to change; re-run the critic only if they ask.

## Approval and implementation in one reply

A reply such as "fix the critique and start implementing" approves the plan as it will be after the fixes. Handle it in this order, all in the same turn:

1. Apply the requested changes to `plan.md` (yourself, or via the planner in draft mode). If a change needs a decision the user has not made (an open question, a Blocking item with alternatives), ask that first instead of deciding for them.
2. Show the changes in a few lines.
3. Run **On explicit approval** below in full: `status: approved`, `mode`, delete the `planning` pointer.
4. Invoke the `dev-flow:dev-implement` skill with the plan path. Its Intake writes `.claude/flow/current` and its Implement stage sets `status: implementing` before spawning anything.

Never spawn `dev-implementer` or edit source from this skill. The hooks refuse to spawn a stage agent while the `planning` pointer exists, while no pointer exists, or while `status` is not that stage's own, so skipping steps 3 and 4 fails loudly instead of leaving the status panel on "Planning".

## On explicit approval

1. Set `status: approved` and `mode` (lite criteria are in `plan-format.md`; the user can force either).
2. Delete `<project>/.claude/flow/planning`.
3. Print the absolute path of `plan.md` and tell the user to run `/dev-flow:dev-implement <plan path>`.

## Resuming

`/dev-flow:dev-plan <task folder or plan path>` continues a plan at `status: draft` (started in an earlier session, parked while another task ran, or dropped with `/dev-flow:clear-flow`; `/dev-flow:load-flow` hands over this way). Write `<project>/.claude/flow/planning` again with the folder's path (the hooks stamp it for this session), read `plan.md`, `plan-critique.md` and the specs, show in a few lines where the plan stands (open questions, Blocking items from the critique), and go on in the plan's mode (`source: dev-plan-interactive` or `dev-plan-draft`) from **Before approval** or wherever it left off. A plan at a later status is not planned again: `approved` and beyond belongs to `/dev-flow:dev-implement`, `diagnosing` to `/dev-debug:dev-debug`.

## Already done on the branch

When exploring shows that a commit after `base` (or an uncommitted change) already does what the task asks, there is nothing to plan. Say so with the commit, record it under `## Context` in `plan.md`, set `status: done`, delete `<project>/.claude/flow/planning`, and point at `/dev-flow:dev-qa-impact <task folder>` for the QA note on that change. If only part of the task is done, plan the rest and list the existing commit under `## Verified facts`.

## Exits: the pointer checklist

`<project>/.claude/flow/planning` belongs to `status: draft` only. Every exit of this skill ends with its deletion; a pointer left behind at a later status makes the hooks report it as stale (they stop enforcing it, and the Stop hook removes it), but the skill does not rely on that. The terminal states, each with the pointer step spelled out:

1. Approved: `status: approved`, **delete the pointer**, print the plan path (or invoke `dev-flow:dev-implement` when approval and implementation came in one reply).
2. Already done on the branch: `status: done`, **delete the pointer**.
3. Abandoned (the user drops the task): leave `status: draft`, **delete the pointer**.
