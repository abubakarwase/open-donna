
LivingFlow({
  prefix: 'mcp',
  intro: 'Four steps of the planned MCP layout. Press play. Dashed boxes are not built yet.',
  rest: [
    { edges: ['mail', 'cal', 'sheet'], delay: 600, gap: 4800 }
  ],
  steps: [
    { k: 'read', tags: ['mail', 'read'], on: 'x-mail p-mail n-core', chains: [['mail']],
      text: 'Mail connectors run as local MCP stdio servers (Gmail, Outlook). Planned.' },
    { k: 'read', tags: ['calendar', 'read'], on: 'x-cal p-cal n-core', chains: [['cal']],
      text: 'Calendar MCP serves Google Calendar; Apple EventKit comes later. Planned.' },
    { k: 'read', tags: ['sheets', 'read'], on: 'x-sheet p-sheet n-core', chains: [['sheet']],
      text: 'Sheets and files also sit behind MCP. Tool JSON schemas from evals stay the contract.' },
    { k: 'write', tags: ['approve', 'write'], on: 'n-core n-appr x-write p-write', chains: [['appr', 'write']],
      text: 'Write tools pass the approval gate in core. No MCP tool can send without a token.' }
  ]
});

