
LivingFlow({
  prefix: 'ag',
  intro: 'Seven steps for “find 30 min with Sara next week”. Press play. Dashed paths are escalate or planned open loop.',
  rest: [
    { edges: ['in', 'route', 'slots', 'tool', 'draft'], delay: 400, gap: 5600 }
  ],
  steps: [
    { tags: ['input'], on: 'x-user l-req n-router', chains: [['in']],
      text: 'The user asks to find 30 minutes with Sara next week.' },
    { tags: ['router'], on: 'n-router n-skill', chains: [['route']],
      text: 'The router picks the calendar skill from token logprobs, not a self-reported score.' },
    { tags: ['slots'], on: 'n-skill n-slots', chains: [['slots']],
      text: 'The model fills simple typed slots. Code resolves dates, people and ids.' },
    { tags: ['tool'], on: 'n-slots n-tool', chains: [['tool']],
      text: 'Code calls find_free_slot with schema-checked arguments.' },
    { tags: ['draft'], on: 'n-tool n-draft', chains: [['draft']],
      text: 'The skill returns a draft. Nothing is sent yet.' },
    { k: 'write', tags: ['approve', 'write'], on: 'n-draft x-user p-appr', chains: [['approve']],
      text: 'The user approves. Only donna-core can mint an approval token.' },
    { tags: ['branch'], on: 'n-router n-esc n-open', chains: [['esc'], ['open']],
      text: 'Low confidence escalates. A bounded open loop is planned after v1 (dashed box).' }
  ]
});

