# M2 — Local training data: generate, review, iterate

Status: draft for review (2026-11-23)
Related: `plans/roadmap.md` (M2 tickets T-02, T-03, T-04), `decisions.md` (M2 compute, M2 Phase 0 public data check)

## Goal

Build the training data for the router and the skill adapters on this laptop, with no paid API, in a loop of **generate → check → review → train → evaluate → fix the data**, without affecting the user's daily work.

## Fixed decisions (from `decisions.md`)

- Everything runs on the M1 Pro 16 GB.
- Teacher: local Qwen3-14B 4-bit, night window only (~10–11 GB cap). Never at the same time as training.
- Day profile: ~6 GB cap, background priority, training only.
- No outputs from Claude, OpenAI, Cursor or Gemini in the training data.
- Escape hatch: a few dollars of an open-model API, only for email drafts, only if spot-checks stay poor after filtering.

## Principles

1. **Code computes the label when it can.** The teacher writes text (requests, questions, emails); code computes the right answer (SQL result, free slot, date, route label). Only email labels depend on the teacher.
2. **Public data first, teacher for the gaps.** See the dataset table in `decisions.md`.
3. **Small batches, reviewed before they grow.** A pilot batch of ~200 per recipe is reviewed before the full batch is generated.
4. **Failures drive the next batch.** After each training round, the next data batch targets the dev-set failure buckets, not more of the same.
5. **Eval data never leaks in.** Training data must not overlap with the golden `dev` or `test` splits, or with the eval fixtures.

## Pipeline

```mermaid
flowchart LR
  subgraph sources[Sources]
    P[Public datasets<br/>MASSIVE, CLINC, gretel SQL,<br/>Nemotron calendar, Enron, xLAM]
    F[Training fixtures<br/>new personas, calendars,<br/>sheets, mailboxes]
    R[Recipes<br/>versioned prompt + spec<br/>per skill/job]
  end
  P --> CONV[Convert to our format]
  F --> GEN[Teacher generates<br/>nights, Qwen3-14B]
  R --> GEN
  CONV --> V
  GEN --> V[Verify<br/>schema, run SQL,<br/>recompute slot/date/label]
  V --> FL[Filter<br/>teacher-as-judge, rules,<br/>dedup, length]
  FL --> C[Contamination check<br/>vs golden dev/test + eval fixtures]
  C --> RV[Review<br/>sample per batch]
  RV -->|pass| DS[(Dataset version<br/>data/skill/vN + manifest)]
  RV -->|fail| R
  DS --> T[Train LoRA<br/>day or night]
  T --> E[Dev eval<br/>scorecard]
  E --> A[Failure analysis<br/>buckets]
  A -->|new / changed recipes| R
```

### Stages

| Stage | What it does | Output |
|---|---|---|
| Fixtures | Code builds **new** training fixtures (personas, calendars, sheets, mail threads), separate from `evals/fixtures` | `training/fixtures/` |
| Convert | Public rows → our tool-call format (E-02 schemas, typed slots) | `data/<skill>/raw/public-*.jsonl` |
| Generate | Teacher fills a recipe (one prompt + JSON schema per job). Runs at night through `llama-server` with JSON-schema output, several parallel slots | `data/<skill>/raw/gen-*.jsonl` |
| Verify | Schema validation; run SQL and compare results; recompute slots and dates with `donna-tools`; route label is the recipe's job | rows marked `verified: true/false` |
| Filter | Teacher-as-judge score (1–5) with a rubric per job; rule checks (length, no raw PII from Enron in outputs, English only); exact and near-duplicate removal | `data/<skill>/clean-*.jsonl` |
| Contamination | Near-duplicate check (normalised n-grams + embedding similarity) against golden `dev`, `test` and eval fixtures. **Build fails on overlap** (T-04) | report |
| Review | Sample review (see below) | review log + pass/fail |
| Version | Freeze as `data/<skill>/vN/` with a manifest: sources, recipe versions, counts, hashes, review result | committed manifest; data files git-ignored |

### Training record

One JSONL row = one chat in our serving format, plus provenance:

```json
{
  "id": "sheet-gen-000123",
  "skill": "sheet-qa",
  "job": "J8",
  "messages": [ ... system, user, assistant tool call, tool result, assistant ... ],
  "provenance": {
    "source": "gretel|massive|enron|gen",
    "recipe": "sheet/aggregate@v2",
    "teacher": "qwen3-14b-q4",
    "seed": 42,
    "fixture": "training/fixtures/sheets/t-017.xlsx"
  },
  "checks": { "verified": true, "judge": 4, "contamination": "clean" }
}
```

## Per-skill recipes

| Skill | Public share | Generated share | Who computes the label | Main recipes |
|---|---|---|---|---|
| Sheet-QA (J8, J9) | ~70 % (gretel SQL, sql-create-context) | ~30 % (our sheets: messy headers, ranges, dates) | Code: run SQL, compare | aggregate, filter, group/rank, date ranges, selected range, "can't answer" → escalate |
| Router (J1–J12) | ~60 % (MASSIVE, CLINC mapped to J labels) | ~40 % (our wording, ambiguous, multi-step → escalate, chit-chat) | Code: the job chosen by the recipe | one recipe per job + confusable pairs + out-of-scope |
| Calendar (J5–J7) | ~30 % (Nemotron constraints, SGD phrasing) | ~70 % (requests over our calendars) | Code: `find_free_slot`, date resolver | day/week view, free slot with constraints, create/move/cancel draft, DST edges |
| Email (J1–J4) | Enron thread bodies (input only) | ~100 % of labels | **Teacher** + judge + review | triage (needs reply / FYI / ignore), thread summary, unread summary, find email, draft reply with intent |
| Cross-cutting | xLAM (10–20 % mix) | safety negatives: prompt injection inside mail/sheets, approval required | Code + recipe | injection-in-content, refuse-to-send-without-approval |

Starting sizes (adjusted after the first round): router 5–8k, sheet 3–4k, calendar 2–3k, email 3–4k (split across J1–J4), general mix ~1k per adapter.

## Night schedule

```mermaid
sequenceDiagram
  participant L as launchd
  participant J as donna job runner
  participant T as Teacher (llama-server, 14B)
  participant Tr as Trainer (MLX)
  Note over J: Day profile: cap ~6 GB, background priority
  J->>Tr: train / resume (if a dataset is ready)
  L->>J: 23:00 night window opens
  J->>Tr: pause (checkpoint, free memory)
  J->>T: start teacher, cap ~10–11 GB
  J->>T: generate queued recipe batches
  T-->>J: rows (checkpointed per batch)
  J->>J: verify + filter (CPU, cheap)
  L->>J: 07:00 window closes
  J->>T: stop teacher, free memory
  J->>Tr: resume training under day cap
```

- Laptop must stay plugged in and awake; the runner holds `caffeinate` during the window.
- Generation is resumable per batch: a stopped night continues the next night.
- One CLI for both job types: `start`, `pause`, `resume`, `status`, `queue`. `status` shows the current job, progress, ETA, peak memory.

## Review process

Review happens on **every batch, on a sample**, before the batch is used for training.

| Batch type | Sample | Reviewer | Pass bar |
|---|---|---|---|
| Pilot (~200 rows) of a new recipe | 30 random | Claude (via a sampling script, short view) | ≤ 2 wrong; else fix recipe and regenerate pilot |
| Full batch, code-verified skills | 50 random + 20 lowest judge scores | Claude | label error ≤ 3 % |
| Full batch, email | 50 random + 20 lowest judge scores | Claude first, then **user reviews 20** (~20–30 min) | error ≤ 10 %, drafts sound natural |
| After each training round | dev failures (all) | Claude | failure buckets written down |

- Review tool: a small local HTML page (or CLI) that shows one row at a time with keep / drop / fix-note buttons and writes a review log. No full-file reads into the chat.
- A recipe fix always bumps the recipe version, so every row traces back to the prompt that made it.

## Iteration loop

```mermaid
flowchart TD
  S[Skill dataset vN] --> T[Train adapter]
  T --> E[Dev eval]
  E --> G{Threshold met<br/>on dev?}
  G -->|yes| D[Freeze; move to next skill]
  G -->|no| A[Bucket failures<br/>e.g. 'date range SQL', 'FYI vs ignore']
  A --> W{Data problem<br/>or code problem?}
  W -->|code| CF[Fix in donna-core/tools<br/>via crew]
  W -->|data| NR[New or changed recipe<br/>for the top 2–3 buckets]
  NR --> GN[Generate at night<br/>~300–800 rows]
  GN --> RV[Verify, filter, review]
  RV --> S2[Dataset vN+1]
  S2 --> T
  CF --> E
  E -.->|round 5 and still failing| ST[Stop and decide with user:<br/>escape hatch, bigger tier,<br/>or relax threshold]
```

- Max 5 rounds per skill before a decision with the user.
- Each round must improve its target bucket without dropping another skill by more than 2 points (cross-skill regression check).

## Order of work

1. **Setup (crew, Phase 1):** training `uv` project, weights (Qwen3.5-2B/4B, FunctionGemma, Qwen3-14B GGUF teacher), job runner with day/night profiles, adapter conversion test.
2. **Data tooling (crew):** fixture builder, converters, recipe runner, verify/filter, contamination check, review page.
3. **Sheet-QA slice:** convert gretel SQL, pilot recipes, first night of generation, review, train 2B, dev eval.
4. Router → calendar → email, same loop.
5. 4B tier reuses the frozen datasets.

## Time estimate

| Item | Estimate |
|---|---|
| Setup + data tooling (build) | ~4–6 days |
| Teacher generation | ~3–6 nights in total, spread across skills |
| Review | Claude per batch; user ~20–30 min per email batch (2–3 batches) |
| Training + eval rounds | as in the M2 estimate; mostly unattended |

## Risks

| Risk | Mitigation |
|---|---|
| 14B email drafts sound weak | Judge filter + user review; escape hatch for drafts only |
| Teacher too slow at night | Parallel slots in `llama-server`; smaller recipe batches; generate only for failure buckets after round 1 |
| Laptop sleeps or is unplugged | `caffeinate`; batches checkpoint; runner resumes next night |
| Public data licences (CC-BY-SA share-alike) | Use Apache/CC-BY sources first; SA sources only after a licence decision |
| Enron PII in outputs | Rule filter; outputs use synthetic names; Enron text only as input |
| Leakage into evals | Contamination check blocks the build |

## Open questions for the user

1. Night window: 23:00–07:00 OK, or other hours?
2. OK to review ~20 email rows per email batch (2–3 times)?
3. CC-BY-SA datasets (Spider, BIRD, SGD): allow them, or Apache/CC-BY only?
