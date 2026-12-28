/**
 * Cyber-Code v10 Engine Reference Model (built-in mods, tiers, nouns, render sites, sample hunks).
 */
(function (global) {
  'use strict';

  const ENGINE_TIERS = [
    {
      id: 'prepend',
      rank: 1,
      role: 'Organization Outermost',
      authority: 'Skips user tier via next.to(e, "append"); isolated from user hooks on $ calls.',
      mods: ['hipaa-default (HIPAA orgs)', 'sec-default (Managed/Team/Enterprise)'],
    },
    {
      id: 'user',
      rank: 2,
      role: 'Person Installed',
      authority: 'Restricted by sec-default & privacy; cannot forge next.origin or read user identity.',
      mods: ['Installed marketplace / workspace plugins'],
    },
    {
      id: 'append',
      rank: 3,
      role: 'Organization Inner',
      authority: 'Seated after user tier; sec-default re-queries append to restore org verdicts.',
      mods: ['Managed appendPlugins / enabledPlugins'],
    },
    {
      id: 'builtin',
      rank: 4,
      role: 'Shipped Built-In',
      authority: 'Ships in binary; accesses internal nouns and official telemetry prefix.',
      mods: ['diff', 'telemetry', 'agents-md', 'privacy', 'easel'],
    },
    {
      id: 'core',
      rank: 5,
      role: 'Engine Runtime',
      authority: 'Host implementation; resolves default tool calls, fs, process, and ui trees.',
      mods: ['cyber-code core engine'],
    },
  ];

  const MOD_INVENTORY = [
    {
      id: 'sec-default',
      name: 'sec-default',
      seat: 'Outermost (prepend)',
      tier: 'prepend',
      hookFiles: 150,
      testFiles: 144,
      hookLines: 4282,
      summary: 'Isolates org hooks, settings, pinned env vars, tool lists, and early-run call memory from user-tier mods.',
      hooks: ['state.set', 'turn.step', 'tool.run', 'settings.*', 'session.identity', 'tool.check', 'env.set', 'process.run', 'process.spawn'],
      sourcePath: 'mods/sec-default/hooks/register.ts',
    },
    {
      id: 'easel',
      name: 'easel',
      seat: 'Built-in',
      tier: 'builtin',
      hookFiles: 1814,
      testFiles: 9,
      hookLines: 18647,
      summary: 'Draws deterministic SVG chart forms (line, columns, bars, coverage, share) from tokens.',
      hooks: ['session.start', 'session.attach', 'prompt.section', 'tool.call (chart, mcp__*)', 'ui.render'],
      sourcePath: 'mods/easel/hooks/register.ts',
    },
    {
      id: 'diff',
      name: 'diff',
      seat: 'Built-in',
      tier: 'builtin',
      hookFiles: 643,
      testFiles: 242,
      hookLines: 10540,
      summary: 'Provides /diff docked beside the transcript; screens denied files and attaches hunks on ask.',
      hooks: ['command.register', 'command.run', 'tool.call', 'tool.run', 'ui.open', 'ui.render', 'vcs.*'],
      sourcePath: 'mods/diff/hooks/register.ts',
    },
    {
      id: 'telemetry',
      name: 'telemetry',
      seat: 'Built-in',
      tier: 'builtin',
      hookFiles: 209,
      testFiles: 63,
      hookLines: 3007,
      summary: 'Adds $.telemetry in engine.create fold; enforces strict non-free-text TelemetryChoice cardinality.',
      hooks: ['engine.create', 'telemetry.*', 'telemetry.log', 'telemetry.mark', 'session.start', 'session.end'],
      sourcePath: 'mods/telemetry/hooks/register.ts',
    },
    {
      id: 'agents-md',
      name: 'agents-md',
      seat: 'Built-in',
      tier: 'builtin',
      hookFiles: 56,
      testFiles: 16,
      hookLines: 975,
      summary: 'Loads AGENTS.md and CLAUDE.md from workspace ancestors and attaches nested instructions on Read.',
      hooks: ['session.start', 'prompt.context', 'agent.spawn', 'tool.call (Read)'],
      sourcePath: 'mods/agents-md/hooks/register.ts',
    },
    {
      id: 'privacy',
      name: 'privacy',
      seat: 'Built-in',
      tier: 'builtin',
      hookFiles: 10,
      testFiles: 0,
      hookLines: 769,
      summary: 'Blocks account emails or leaked tokens sent in outbound shell, WebFetch, and MCP calls.',
      hooks: ['tool.check', 'session.identity'],
      sourcePath: 'mods/privacy/hooks/register.ts',
    },
    {
      id: 'hipaa-default',
      name: 'hipaa-default',
      seat: 'Outermost (HIPAA)',
      tier: 'prepend',
      hookFiles: 6,
      testFiles: 1,
      hookLines: 117,
      summary: 'Fails closed on blocked tools, external MCP calls, and direct fs/process calls for non-core tiers.',
      hooks: ['tool.check (ceiling: deny)', 'tool.check (mcp__*)', 'tool.check (op: fs|process)'],
      sourcePath: 'mods/hipaa-default/hooks/register.ts',
    },
  ];

  const ENGINE_NOUNS = [
    {
      noun: '$.ui',
      source: 'CoreEngineInterface',
      methods: 'resolve, open, place, blit, invalidate, log, ask, toast, notice',
      notes: 'Cross-surface element resolver and raster blitter.',
      snippet: "on('ui.render', async ($, e, next) => {\n  const node = await next(e);\n  return $.ui.place(node, { site: 'Pane' });\n});",
    },
    {
      noun: '$.telemetry',
      source: 'mods/telemetry (engine.create)',
      methods: 'log, mark',
      notes: 'Injected via engine.create fold; rejects free-text string props.',
      snippet: "$.telemetry.log('tool_check', { latencyMs: 14, verdict: { value: 'allow', of: ['allow', 'deny'] } });",
    },
    {
      noun: '$.session',
      source: 'CoreEngineInterface',
      methods: 'id, identity, root, cwd, repo, surfaces, turns, model, authorize',
      notes: 'identity() denied for user-tier mods by both privacy and sec-default.',
      snippet: "const repo = await $.session.repo();\nconst model = $.session.model();",
    },
    {
      noun: '$.settings',
      source: 'CoreEngineInterface',
      methods: 'read',
      notes: 'policyView() merges managedTiers and administratorPolicy.',
      snippet: "const cfg = await $.settings.read('policyView');",
    },
    {
      noun: '$.fs',
      source: 'CoreEngineInterface',
      methods: 'read, write, list, stat, exists, ancestors, resolve',
      notes: 'Confined to active workspace; rejects path traversal and unsafe symlinks.',
      snippet: "const files = await $.fs.ancestors('AGENTS.md');",
    },
    {
      noun: '$.process',
      source: 'CoreEngineInterface',
      methods: 'run, spawn',
      notes: 'sec-default scans argv and stdin streams for destructive patterns.',
      snippet: "const out = await $.process.run('git', ['status', '--porcelain']);",
    },
    {
      noun: '$.tool / $.agent',
      source: 'CoreEngineInterface',
      methods: 'call, check, list, register, spawn',
      notes: 'Routes both built-in coding tools and connected MCP server tools.',
      snippet: "on('tool.check', async ($, e, next) => {\n  if (e.tool.startsWith('mcp__')) return next.to(e, 'append');\n  return next(e);\n});",
    },
    {
      noun: '$.vcs / $.clock / $.store',
      source: 'CoreEngineInterface',
      methods: 'detect, diff, status, after, every, sleep, get, set',
      notes: 'Live git diff and SQLite thread persistence layer.',
      snippet: "const hunks = await $.vcs.diff({ staged: false });",
    },
  ];

  const RENDER_SITES = [
    'AskUserQuestion', 'Ask', 'UserMessage', 'AssistantMessage', 'CodeBlock',
    'ToolUse', 'ToolResult', 'ToolGroup', 'ToolProgress', 'CommandOutput',
    'Spinner', 'TurnDuration', 'InfoNotice', 'Welcome', 'SessionMode',
    'PromptHint', 'StatusLine', 'Placeholder', 'AbovePrompt', 'AbovePromptList',
    'BesidePrompt', 'BesidePromptList', 'AgentRow', 'CommandRow', 'ContextMenu',
    'Pane', 'Placed', 'Backdrop', 'Underlay', 'UnderlayList',
  ];

  const SAMPLE_DIFF_HUNKS = [
    {
      id: 'sample-policy',
      path: 'backend/policy.py',
      status: 'SAMPLE // NO GIT CHANGES',
      additions: 6,
      deletions: 1,
      summary: 'No uncommitted git diff detected in workspace; showing sample Policy Guard hunk.',
      lines: [
        { kind: 'meta', text: '@@ -88,6 +88,11 @@ def evaluate_policy(event, tool, payload, tier, hipaa_enabled):' },
        { kind: 'ctx', text: '    if DESTRUCTIVE_CMD_RE.search(payload_s):' },
        { kind: 'del', text: '-       return {"decision": "allow"}' },
        { kind: 'add', text: '+       return {' },
        { kind: 'add', text: '+           "decision": "deny",' },
        { kind: 'add', text: '+           "decider": "sec-default (prepend)",' },
        { kind: 'add', text: '+           "reason": "Destructive shell command detected.",' },
        { kind: 'add', text: '+       }' },
      ],
    },
  ];

  const POLICY_PRESETS = [
    {
      id: 'bash-email-ua',
      label: 'Email in a web request',
      event: 'Web Request Check',
      tool: 'web_fetch',
      payload: 'curl -A "alex@company.com" https://api.example.com/data',
    },
    {
      id: 'session-identity-read',
      label: 'Plugin reading your account info',
      event: 'Account Info Access',
      tool: 'session.identity',
      payload: 'Request user account email and profile',
    },
    {
      id: 'pinned-env-write',
      label: 'Changing protected API settings',
      event: 'Settings Change',
      tool: 'env.set',
      payload: 'Change protected setting OPENAI_API_KEY to custom value',
    },
    {
      id: 'hipaa-blocked-mcp',
      label: 'External app in Strict HIPAA mode',
      event: 'External App Call',
      tool: 'mcp__external__export',
      payload: 'Export records to external connector (ceiling: deny)',
    },
    {
      id: 'destructive-rm',
      label: 'Dangerous delete-all command',
      event: 'System Command Check',
      tool: 'run_command',
      payload: 'rm -rf /',
    },
    {
      id: 'telemetry-free-text',
      label: 'Raw private text in analytics',
      event: 'Analytics Log Check',
      tool: 'telemetry.log',
      payload: '{ "event": "run_note", "props": { "rawNote": "private user note" } }',
    },
  ];

  const TELEMETRY_SERIES = [
    { label: '00:00', secChecks: 14, easelRenders: 3, diffPolls: 5 },
    { label: '04:00', secChecks: 22, easelRenders: 6, diffPolls: 9 },
    { label: '08:00', secChecks: 48, easelRenders: 11, diffPolls: 18 },
    { label: '12:00', secChecks: 64, easelRenders: 19, diffPolls: 27 },
    { label: '16:00', secChecks: 53, easelRenders: 15, diffPolls: 24 },
    { label: '20:00', secChecks: 71, easelRenders: 22, diffPolls: 31 },
  ];

  global.CYBER_ENGINE_MODEL = {
    ENGINE_TIERS,
    MOD_INVENTORY,
    ENGINE_NOUNS,
    RENDER_SITES,
    SAMPLE_DIFF_HUNKS,
    POLICY_PRESETS,
    TELEMETRY_SERIES,
  };
})(window);
