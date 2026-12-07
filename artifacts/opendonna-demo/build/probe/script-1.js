
LivingFlow({
  prefix: 'rt',
  intro: 'Five steps from install to a local run. Press play. Orange is a write to local stores; dashed is frontier behind consent.',
  always: ['c-idle'],
  rest: [
    { edges: ['inst', 'ui-core', 'core-llama'], delay: 500, gap: 5000 },
    { edges: ['llama-store'], delay: 2200, gap: 4800 }
  ],
  steps: [
    { tags: ['install'], on: 'x-inst n-ui', chains: [['inst']],
      text: 'The installer drops a Mac app. Signed and notarized .dmg shipping is planned (R-01).' },
    { tags: ['shell'], on: 'n-ui n-core', chains: [['ui-core'], ['core-ui']],
      text: 'Tauri UI talks to the Rust core. One language on both sides of the IPC.' },
    { tags: ['inference'], on: 'n-core n-llama c-idle', chains: [['core-llama']],
      text: 'The core starts llama-server as a child: one base model plus LoRA adapters, unloaded after idle.' },
    { k: 'write', tags: ['store', 'write'], on: 'n-llama n-store p-store', chains: [['llama-store']],
      text: 'Models and user data stay in local stores: mail, calendar and sheets on disk.' },
    { tags: ['consent'], on: 'n-core x-front l-consent', chains: [['core-front']],
      text: 'Hard tasks can call a frontier API. The path is dashed and waits on consent (ask each time by default).' }
  ]
});

