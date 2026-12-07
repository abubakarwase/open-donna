
LivingFlow({
  prefix: 'bn',
  intro: 'Seven models by peak RSS. Press play. The dashed line is the 3.5 GB budget on 8 GB machines.',
  rest: [
    { edges: ['bar0', 'bar2'], delay: 500, gap: 4500 }
  ],
  steps: [
    { tags: ['rss'], on: 'n-axis n-bar0 l-n0 l-v0 l-budget', chains: [['bar0']], text: 'FunctionGemma peaks at 0.46 GB (190.4 tok/s). Router candidate; fine-tune planned.' },
    { tags: ['rss'], on: 'n-axis n-bar1 l-n1 l-budget', chains: [['bar1']], text: 'Qwen3.5-0.8B peaks at 1.05 GB (134.6 tok/s).' },
    { tags: ['rss'], on: 'n-axis n-bar2 l-n2 l-budget', chains: [['bar2']], text: 'Qwen3.5-2B peaks at 1.70 GB (81.5 tok/s). Chosen default.' },
    { tags: ['rss'], on: 'n-axis n-bar3 l-n3 l-budget', chains: [['bar3']], text: 'Gemma 4 E2B peaks at 2.93 GB (60.3 tok/s).' },
    { tags: ['rss'], on: 'n-axis n-bar4 l-n4 l-budget', chains: [['bar4']], text: 'Phi-4-mini peaks at 3.16 GB (43.7 tok/s).' },
    { tags: ['rss'], on: 'n-axis n-bar5 l-n5 l-budget', chains: [['bar5']], text: 'Qwen3.5-4B peaks at 3.48 GB (37.6 tok/s).' },
    { tags: ['rss'], on: 'n-axis n-bar6 l-n6 l-budget', chains: [['bar6']], text: 'Gemma 4 E4B peaks at 4.04 GB (34.7 tok/s). Over budget; dropped.' }
  ]
});

