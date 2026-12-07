
LivingFlow({
  prefix: 'ev',
  intro: 'Six steps through the eval loop. Press play. Safety gates can block a release.',
  rest: [
    { edges: ['spec', 'run', 'score', 'card'], delay: 400, gap: 5200 }
  ],
  steps: [
    { tags: ['data'], on: 'n-spec n-run', chains: [['spec']],
      text: 'Spec and golden sets (dev/test) feed the runner. Test is used only at gates.' },
    { tags: ['sut'], on: 'n-run n-trace', chains: [['run']],
      text: 'The runner drives donna-sut over the SUT protocol and records a trace per case.' },
    { tags: ['score'], on: 'n-trace n-score', chains: [['score']],
      text: 'Scorers apply golden match, rubric judge, trajectory and safety checks.' },
    { tags: ['card'], on: 'n-score n-card', chains: [['card']],
      text: 'Results land in a scorecard compared to thresholds.yaml.' },
    { k: 'write', tags: ['gate', 'write'], on: 'n-card n-gate p-gate', chains: [['gate']],
      text: 'Layer 4 safety must pass 100%. A fail blocks release in CI.' },
    { tags: ['loop'], on: 'n-run n-change', chains: [['back']],
      text: 'Misses send the team back to change the model, prompt or code, then re-run.' }
  ]
});

