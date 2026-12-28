import { expect, mock, test } from 'claude-code/testing'

const BAND = {
  plugin: 'dev-flow-panel',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 12,
    bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 11 },
    view: {},
  },
} as const

const PLAN = '---\ntask: login fix\nstatus: human-review\nreview_round: 2\nmode: full\n---\n## Steps\n'
const FILES: Record<string, string> = {
  '/p/.claude/flow/current': '/p/.claude/plans/t\n',
  '/p/.claude/plans/t/plan.md': PLAN,
}

test('without an active task the band yields to the engine until /dev-flow-panel expands it', async ($, on) => {
  // Nothing sits beneath the plugin: each hook here stands for the engine.
  const pressed: string[] = []
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', () => ({ value: false }))
  // The dev-flow skills are slash commands of another plugin; this hook stands for them.
  on('command.run', (_, e) => {
    pressed.push(`/${e.command} ${e.args ?? ''}`.trim())
    return { text: 'ran' }
  })
  // The engine's own band, drawn when the plugin has nothing to show.
  on('ui.render', { component: 'AbovePrompt' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const quiet = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await quiet.find({ type: 'Text' }))?.text).toBe('engine')
  expect(await quiet.findAll({ type: 'Button' })).toHaveLength(0)
  await quiet.unmount()

  const ran = await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  expect(ran.text).toMatch(/expanded/)

  for (const surface of ['terminal', 'desktop'] as const) {
    const band = await $.ui.mount({ ...BAND, surface })
    expect(await band.find({ type: 'Text', text: /No active task/ })).toBeDefined()
    expect(await band.find({ type: 'Text', text: /○ Planning/ })).toBeDefined()
    // Plan, Debug, Implement, QA impact, Load, refresh, less: Clear only with a task.
    expect(await band.findAll({ type: 'Button' })).toHaveLength(7)
    expect(await band.find({ type: 'Button', key: 'clear' })).toBeUndefined()
    await band.unmount()
  }

  // Load lists the plans folder and hands the chosen task to its stage's skill.
  const band = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await band.press({ key: 'load' })
  expect(pressed).toEqual(['/dev-flow:load-flow'])
  await band.unmount()
})

test('an active task draws two rows, and the buttons run the skills on that task', async ($, on) => {
  const ran: string[] = []
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in FILES }))
  on('fs.read', (_, e) => ({ value: FILES[e.path] ?? '' }))
  on('fs.stat', (_, e) => ({
    value: { kind: 'file', size: e.path.endsWith('needs-decision.md') ? 12 : 0, mtimeMs: 0, isLink: false },
  }))
  // The dev-flow skills are slash commands of another plugin; this hook stands for them.
  on('command.run', (_, e) => {
    ran.push(`/${e.command} ${e.args}`.trim())
    return { text: 'ran' }
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const band = await $.ui.mount({ ...BAND, surface: 'terminal' })
  // A rule the width of the column sits above the rows, apart from the transcript.
  expect((await band.find({ type: 'Text', text: /^─+$/ }))?.text).toHaveLength(BAND.props.bodyColumns)
  expect(await band.find({ type: 'Text', text: /Your review/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /login fix/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /needs decision/ })).toBeDefined()
  // Compact: the stage list is not drawn.
  expect(await band.find({ type: 'Text', text: /✓ Planning/ })).toBeUndefined()
  await band.press({ key: 'implement' })
  expect(ran).toEqual(['/dev-flow:dev-implement /p/.claude/plans/t/plan.md'])
  await band.press({ key: 'qa' })
  expect(ran[1]).toBe('/dev-flow:dev-qa-impact /p/.claude/plans/t')
  // With a task, Clear takes Load's place: it switches this session's flow off.
  expect(await band.find({ type: 'Button', key: 'load' })).toBeUndefined()
  await band.press({ key: 'clear' })
  expect(ran[2]).toBe('/dev-flow:clear-flow')
  await band.unmount()
})

test('more expands the band to the stage list, the hint and the flags; less folds it', async ($, on) => {
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in FILES }))
  on('fs.read', (_, e) => ({ value: FILES[e.path] ?? '' }))
  on('fs.stat', (_, e) => ({
    value: { kind: 'file', size: e.path.endsWith('needs-decision.md') ? 12 : 0, mtimeMs: 0, isLink: false },
  }))

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  // A press writes the view; the surface redraws its readers after, so each
  // state is read from a fresh drawing.
  const compact = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await compact.press({ key: 'view' })
  await compact.unmount()

  const full = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await full.find({ type: 'Text', text: /✓ Planning/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /◉ Your review/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /○ Done/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /needs-decision\.md/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /Waiting for you/ })).toBeDefined()
  expect((await full.find({ type: 'Button', key: 'view' }))?.text).toMatch(/less/)
  await full.press({ key: 'view' })
  await full.unmount()

  const folded = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await folded.find({ type: 'Text', text: /✓ Planning/ })).toBeUndefined()
  expect((await folded.find({ type: 'Button', key: 'view' }))?.text).toMatch(/more/)
  await folded.unmount()
})

test('without a task, less folds the expanded band to its two rows instead of closing it; the command puts it away', async ($, on) => {
  const pressed: string[] = []
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', () => ({ value: false }))
  on('command.run', (_, e) => {
    pressed.push(`/${e.command} ${e.args ?? ''}`.trim())
    return { text: 'ran' }
  })
  // The engine's own band, drawn when the plugin has nothing to show.
  on('ui.render', { component: 'AbovePrompt' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })

  const full = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await full.find({ type: 'Button', key: 'view' }))?.text).toMatch(/less/)
  await full.press({ key: 'view' })
  await full.unmount()

  // Folded, not gone: the two rows, with Load still at hand. (The band is one row
  // per plugin, so the engine's own row beside it says nothing about this one.)
  const folded = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await folded.find({ type: 'Text', text: /No active task/ })).toBeDefined()
  expect(await folded.find({ type: 'Text', text: /○ Planning/ })).toBeUndefined()
  expect((await folded.find({ type: 'Button', key: 'view' }))?.text).toMatch(/more/)
  await folded.press({ key: 'load' })
  expect(pressed).toEqual(['/dev-flow:load-flow'])
  // more expands it again.
  await folded.press({ key: 'view' })
  await folded.unmount()

  const again = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await again.find({ type: 'Text', text: /○ Planning/ })).toBeDefined()
  await again.unmount()

  // The command folds back to the default, which draws nothing without a task.
  const ran = await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  expect(ran.text).toMatch(/folded/)
  const away = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await away.find({ type: 'Text' }))?.text).toBe('engine')
  await away.unmount()
})

test('while the plan is a draft, Implement is dim and a press explains instead of running the skill', async ($, on) => {
  const files: Record<string, string> = {
    '/p/.claude/flow/planning': '/p/.claude/plans/t\n',
    '/p/.claude/plans/t/plan.md': '---\ntask: login fix\nstatus: draft\n---\n',
  }
  const ran: string[] = []
  const toasts: string[] = []
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', (_, e) => { toasts.push(e.text); return { value: undefined } })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))
  on('command.run', (_, e) => {
    ran.push(`/${e.command} ${e.args}`.trim())
    return { text: 'ran' }
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  for (const surface of ['terminal', 'desktop'] as const) {
    const band = await $.ui.mount({ ...BAND, surface })
    expect(await band.find({ type: 'Text', text: /Planning/ })).toBeDefined()
    await band.press({ key: 'implement' })
    expect(ran).toEqual([])
    expect(toasts.at(-1)).toMatch(/approve/)
    await band.unmount()
  }

  // Approved in chat: the planning pointer gives way to current and the button runs the skill.
  delete files['/p/.claude/flow/planning']
  files['/p/.claude/flow/current'] = '/p/.claude/plans/t\n'
  files['/p/.claude/plans/t/plan.md'] = '---\ntask: login fix\nstatus: approved\nmode: full\n---\n'
  await clock.advance(4000)

  const approved = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await approved.press({ key: 'implement' })
  expect(ran).toEqual(['/dev-flow:dev-implement /p/.claude/plans/t/plan.md'])
  await approved.unmount()
})

test('a bug task has its own stages: Diagnosing, then Confirm cause once diagnosis.md exists; Debug resumes the gate and Implement explains', async ($, on) => {
  const files: Record<string, string> = {
    '/p/.claude/flow/planning': '/p/.claude/plans/b\n',
    '/p/.claude/plans/b/plan.md': '---\ntask: crash on save\nsource: dev-debug\nstatus: diagnosing\n---\n',
  }
  let diagnosed = false
  const ran: string[] = []
  const toasts: string[] = []
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', (_, e) => { toasts.push(e.text); return { value: undefined } })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', (_, e) => ({
    value: { kind: 'file', size: diagnosed && e.path.endsWith('diagnosis.md') ? 40 : 0, mtimeMs: 0, isLink: false },
  }))
  on('command.run', (_, e) => {
    ran.push(`/${e.command} ${e.args}`.trim())
    return { text: 'ran' }
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  // The debugger is working: Diagnosing, first slot of the bug's own track.
  const compact = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await compact.find({ type: 'Text', text: /Diagnosing/ })).toBeDefined()
  expect(await compact.find({ type: 'Text', text: /crash on save/ })).toBeDefined()
  await compact.press({ key: 'implement' })
  expect(ran).toEqual([])
  expect(toasts.at(-1)).toMatch(/diagnosis/)
  await compact.press({ key: 'debug' })
  expect(ran).toEqual(['/dev-debug:dev-debug /p/.claude/plans/b'])
  await compact.press({ key: 'view' })
  await compact.unmount()

  // Expanded: the bug's list, Planning nowhere in it.
  const full = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await full.find({ type: 'Text', text: /◉ Diagnosing/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /○ Confirm cause/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /Planning/ })).toBeUndefined()
  expect(await full.find({ type: 'Text', text: /○ Approved/ })).toBeDefined()
  await full.unmount()

  // diagnosis.md written: the gate waits for the user.
  diagnosed = true
  await clock.advance(4000)
  const gate = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await gate.find({ type: 'Text', text: /✓ Diagnosing/ })).toBeDefined()
  expect(await gate.find({ type: 'Text', text: /◉ Confirm cause/ })).toBeDefined()
  expect(await gate.find({ type: 'Text', text: /Waiting for you: confirm the root cause/ })).toBeDefined()
  await gate.unmount()

  // Approved in chat (reply fix): the planning pointer gives way to current, and
  // the bug's list keeps its first two steps ticked.
  delete files['/p/.claude/flow/planning']
  files['/p/.claude/flow/current'] = '/p/.claude/plans/b\n'
  files['/p/.claude/plans/b/plan.md'] = '---\ntask: crash on save\nsource: dev-debug\nstatus: implementing\nmode: full\n---\n'
  await clock.advance(4000)
  const fixing = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await fixing.find({ type: 'Text', text: /✓ Confirm cause/ })).toBeDefined()
  expect(await fixing.find({ type: 'Text', text: /◉ Implementing/ })).toBeDefined()
  expect(await fixing.find({ type: 'Text', text: /Planning/ })).toBeUndefined()
  expect((await fixing.find({ type: 'Button', key: 'implement' }))?.text).toMatch(/Resume/)
  await fixing.press({ key: 'view' })
  await fixing.unmount()
})

test('Debug shows the bug\'s stages from the press: a planning pointer whose plan.md is not written yet is Diagnosing, not Planning', async ($, on) => {
  // dev-debug writes the planning pointer first, plan.md (source: dev-debug) after.
  const files: Record<string, string> = {}
  const ran: string[] = []
  const toasts: string[] = []
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', (_, e) => { toasts.push(e.text); return { value: undefined } })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))
  on('command.run', (_, e) => {
    ran.push(`/${e.command} ${e.args ?? ''}`.trim())
    return { text: 'ran' }
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })

  // No task yet: the press alone turns the previewed list into the bug's.
  const idle = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await idle.press({ key: 'debug' })
  expect(ran).toEqual(['/dev-debug:dev-debug'])
  await idle.unmount()
  const pressed = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await pressed.find({ type: 'Text', text: /No active task/ })).toBeDefined()
  expect(await pressed.find({ type: 'Text', text: /○ Diagnosing/ })).toBeDefined()
  expect(await pressed.find({ type: 'Text', text: /Planning/ })).toBeUndefined()
  await pressed.unmount()

  // The skill writes the pointer; plan.md is not there yet.
  files['/p/.claude/flow/planning'] = '/p/.claude/plans/2026-11-04-crash\n'
  await clock.advance(4000)
  const pointer = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await pointer.find({ type: 'Text', text: /◉ Diagnosing/ })).toBeDefined()
  expect(await pointer.find({ type: 'Text', text: /○ Confirm cause/ })).toBeDefined()
  expect(await pointer.find({ type: 'Text', text: /Planning/ })).toBeUndefined()
  expect(await pointer.find({ type: 'Text', text: /2026-11-04-crash/ })).toBeDefined()
  await pointer.press({ key: 'implement' })
  expect(toasts.at(-1)).toMatch(/diagnosis/)
  await pointer.unmount()

  // plan.md written: the same stage, now from the file, with its task.
  files['/p/.claude/plans/2026-11-04-crash/plan.md'] = '---\ntask: crash on save\nsource: dev-debug\nstatus: diagnosing\n---\n'
  await clock.advance(4000)
  const written = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await written.find({ type: 'Text', text: /◉ Diagnosing/ })).toBeDefined()
  expect(await written.find({ type: 'Text', text: /crash on save/ })).toBeDefined()
  await written.unmount()
})

test('a flow skill typed or run by the model picks the stage list too: dev-debug a bug, dev-plan a feature', async ($, on) => {
  const files: Record<string, string> = { '/p/.claude/flow/planning': '/p/.claude/plans/t\n' }
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))
  // The engine's expansion of the skill's prompt, beneath the plugin.
  on('skill.prompt', (_, e) => ({ text: e.text }))

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  // A pointer with no plan.md and no skill seen: a plan being written, as before.
  const before = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await before.find({ type: 'Text', text: /Planning/ })).toBeDefined()
  await before.unmount()

  const prompt = await $.skill.prompt({ skill: 'dev-debug:dev-debug', pluginName: 'dev-debug', text: '# Dev Debug' })
  expect(prompt.text).toBe('# Dev Debug')
  await clock.advance(4000)
  const bug = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await bug.find({ type: 'Text', text: /Diagnosing/ })).toBeDefined()
  expect(await bug.find({ type: 'Text', text: /Planning/ })).toBeUndefined()
  await bug.unmount()

  await $.skill.prompt({ skill: 'dev-plan', pluginName: 'dev-flow', text: '# Dev Plan' })
  await clock.advance(4000)
  const feature = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await feature.find({ type: 'Text', text: /Planning/ })).toBeDefined()
  expect(await feature.find({ type: 'Text', text: /Diagnosing/ })).toBeUndefined()
  await feature.unmount()

  // plan.md's own source wins over the skill seen last.
  files['/p/.claude/plans/t/plan.md'] = '---\ntask: crash on save\nsource: dev-debug\nstatus: diagnosing\n---\n'
  await clock.advance(4000)
  const own = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await own.find({ type: 'Text', text: /Diagnosing/ })).toBeDefined()
  await own.unmount()
})

test('the poll picks up a stage change in plan.md and a pointer at the git root above the session', async ($, on) => {
  // The session starts in a subfolder; the pointer sits at the repository root.
  const files: Record<string, string> = {
    '/repo/.claude/flow/planning': '/repo/.claude/plans/t\n',
    '/repo/.claude/plans/t/plan.md': '---\ntask: login fix\nstatus: draft\n---\n',
  }
  let invalidated = 0
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => { invalidated += 1; return { value: undefined } })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/repo/apps/web' }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))

  await $.session.start({ cwd: '/repo/apps/web', surface: 'desktop', isInteractive: true })

  const planning = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await planning.find({ type: 'Text', text: /Planning/ })).toBeDefined()
  await planning.unmount()

  // The plan is approved and the planning pointer gives way to current.
  delete files['/repo/.claude/flow/planning']
  files['/repo/.claude/flow/current'] = '/repo/.claude/plans/t\n'
  files['/repo/.claude/plans/t/plan.md'] = '---\ntask: login fix\nstatus: approved\nmode: lite\n---\n'
  // One poll period passes; the refresh it runs settles with the advance.
  await clock.advance(4000)

  const approved = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await approved.find({ type: 'Text', text: /Approved/ })).toBeDefined()
  expect(await approved.find({ type: 'Text', text: /lite/ })).toBeDefined()
  expect(invalidated).toBeGreaterThan(0)
  await approved.unmount()
})

test('a session in a worktree under .claude/worktrees does not show the main checkout\'s task', async ($, on) => {
  // Claude Code puts a worktree at <repo>/.claude/worktrees/<name>, below the main
  // checkout's .claude/flow; its root holds a .git file, where the lookup stops.
  const files: Record<string, string> = {
    '/repo/.claude/flow/current': '/repo/.claude/plans/t\n',
    '/repo/.claude/plans/t/plan.md': PLAN,
    '/repo/.claude/worktrees/bug/.git': 'gitdir: /repo/.git/worktrees/bug\n',
  }
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/repo/.claude/worktrees/bug' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))
  on('ui.render', { component: 'AbovePrompt' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })

  await $.session.start({ cwd: '/repo/.claude/worktrees/bug', surface: 'desktop', isInteractive: true })

  const band = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await band.find({ type: 'Text' }))?.text).toBe('engine')
  await band.unmount()

  // A flow started in the worktree itself is the one it shows.
  files['/repo/.claude/worktrees/bug/.claude/flow/current'] = '/repo/.claude/worktrees/bug/task\n'
  files['/repo/.claude/worktrees/bug/task/plan.md'] = '---\ntask: crash on save\nstatus: reviewing\nmode: lite\n---\n'
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  const own = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await own.find({ type: 'Text', text: /crash on save/ })).toBeDefined()
  await own.unmount()
})

test('a task of another session on the same checkout is not this band\'s: it yields, and the expanded band only notes it', async ($, on) => {
  // The dev-flow hooks stamp a pointer with the session that wrote it. Two
  // sessions in the same folder on the same branch each see their own task.
  const files: Record<string, string> = {
    '/p/.claude/flow/current': '/p/.claude/plans/t\nsession: other-session\n',
    '/p/.claude/plans/t/plan.md': PLAN,
  }
  on('command.register', () => ({ value: { command: 'dev-flow-panel' } }))
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/p' }))
  on('session.id', () => ({ value: 'this-session' }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.read', (_, e) => ({ value: files[e.path] ?? '' }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 0, mtimeMs: 0, isLink: false } }))
  on('ui.render', { component: 'AbovePrompt' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })

  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const band = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await band.find({ type: 'Text' }))?.text).toBe('engine')
  await band.unmount()

  // Expanded: no task of this session, the other session's named in a dim line.
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  const full = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await full.find({ type: 'Text', text: /No active task/ })).toBeDefined()
  expect(await full.find({ type: 'Text', text: /login fix · Your review · another session/ })).toBeDefined()
  await full.unmount()

  // The pointer stamped for this session is this band's task.
  files['/p/.claude/flow/current'] = '/p/.claude/plans/t\nsession: this-session\n'
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  const own = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await own.find({ type: 'Text', text: /login fix/ })).toBeDefined()
  expect(await own.find({ type: 'Text', text: /another session/ })).toBeUndefined()
  await own.unmount()

  // One the hooks have not stamped yet (just written by a skill) belongs to no session: shown.
  files['/p/.claude/flow/current'] = '/p/.claude/plans/t\n'
  await $.command.run({ command: 'dev-flow-panel', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } })
  const fresh = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await fresh.find({ type: 'Text', text: /login fix/ })).toBeDefined()
  await fresh.unmount()
})
