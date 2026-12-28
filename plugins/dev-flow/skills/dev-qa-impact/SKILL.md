---
name: dev-qa-impact
description: Use when the user wants a QA impact note for a branch, diff or PR ("/dev-qa-impact", "QA impact", "what should QA retest"). A fixed-template note for QA engineers who do not read code - what changed for users, which regression tests to run, what was built differently from the requirements. No plan file needed.
argument-hint: "[task folder, branch, or PR]"
---

# QA Impact

Produce `qa-impact.md` with the `dev-flow:dev-qa-impact` agent. The note always follows `${CLAUDE_PLUGIN_ROOT}/skills/dev-qa-impact/qa-impact-template.md`: same headings, same tables, same order, so QA can read every note the same way. Folder layout and **Specs intake** are in `${CLAUDE_PLUGIN_ROOT}/skills/dev-implement/plan-format.md`.

Never edit source, commit, push, or post. Never update work items or log in on the user's behalf.

## Inside a dev-flow run

First check whether the folder (or, with none given, the one `<project>/.claude/flow/current` names) is the task of this session's active dev-flow run: this conversation ran `/dev-flow:dev-implement` or `/dev-flow:load-flow` on it, or a dev-flow notice said the flow is this session's. The panel's QA impact button passes that folder.

- At `status: human-review` or `qa-impact`, this request means the review is done. Do not run the steps below: follow stage 6 and the **Final report** of `${CLAUDE_PLUGIN_ROOT}/skills/dev-implement/SKILL.md` (set `status: qa-impact`, spawn the agent, then `status: done` and the pointer rename), so the run finishes and its guards go off. If the user also asked to push or open the PR, do that first, as stage 4 says. Never suggest `/dev-flow:clear-flow` for this.
- At an earlier status (`implementing`, `reviewing`, `blocked`), say the run has not reached QA impact yet, and offer a standalone note (the steps below) that leaves the run as it is.
- Otherwise (no run, another session's run, or another folder) run the steps below. A standalone note beside a parked run is fine: the hooks let the agent write `qa-impact.md` in any folder.

## Steps

1. **Folder:** use the given task folder, or create `YYYY-MM-DD-<branch>` in the plans location (project guidance, otherwise `.claude/plans/`). No `plan.md` needed.
2. **Base:** the plan's `base`, else the merge-base with the default branch, else the range the user gave.
3. **Specs:** if none are known, ask once: "Paste PRD/HLD sections or give a work item ID (or say none)." Save them per Specs intake. For a PR, offer to pull its linked work items (read-only). Without specs the note still lists regression tests; its requirements table then says no specs were provided.
4. **Run:** spawn `dev-flow:dev-qa-impact` with only the folder path, project root, `base` and spec paths. Add "include test scenarios" only if the user asked for them.
5. **Report:** the file path, the overall risk, the top 3 regression tests, and the number of differences from the requirements.
