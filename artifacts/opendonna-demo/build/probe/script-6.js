
LivingFlow({
  prefix: 'st',
  intro: 'Five steps of the planned on-device style LoRA. Press play. Everything stays on the device.',
  rest: [
    { edges: ['mail', 'clean', 'train'], delay: 500, gap: 5000 }
  ],
  steps: [
    { k: 'read', tags: ['mail', 'read'], on: 'x-mail p-mail n-clean', chains: [['mail']],
      text: 'Sent mail on the device is the only training source. It never leaves the machine.' },
    { tags: ['clean'], on: 'n-clean n-train', chains: [['clean']],
      text: 'Clean, dedupe and strip PII from prompts before training.' },
    { tags: ['train'], on: 'n-train n-eval', chains: [['train']],
      text: 'Train a small style LoRA with MLX-LM on Mac (T-01 measures time).' },
    { k: 'write', tags: ['swap', 'write'], on: 'n-eval n-swap p-swap', chains: [['swap']],
      text: 'If pairwise style eval wins ≥ 70%, hot-swap the adapter in llama-server.' },
    { tags: ['fail'], on: 'n-eval n-keep', chains: [['fail']],
      text: 'If eval fails, keep the old adapter and try again later.' }
  ]
});

