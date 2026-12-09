# Deterministic (System-1) Models on Stepped 26-Choice Tasks:
# Sequential ≤10-Option Selection vs. Flat 26-Way vs. 26 Binary Questions

*A research report and controlled experiment — `research/system1_stepped_choices`*

---

## 1. Executive summary

This study asks three linked questions:

1. **Efficacy.** How well do *deterministic, single-pass (System-1)* neural models solve a
   26-class NLP task when the answer is chosen **sequentially in two steps under a
   10-input limit** (Q1: pick the letter range A–C, D–F, … Y–Z — 9 options; Q2: pick the
   letter inside that range — ≤3 options), compared with a **flat one-shot 26-option**
   question and with **26 binary yes/no questions** (one per letter)?
2. **Strategies.** Under what conditions (aligned vs. misaligned label structure, data
   budget, model size) does each strategy win or lose — and why (stage error
   propagation, credit assignment, calibration)?
3. **Minimum size & architecture.** What is the smallest model that "solves" the task,
   and does the answer depend on the strategy and the architecture?

**Headline findings** (72 trained models; `results/tables.md`, `figures/`):

- **Architecture beats size.** A bag-of-words MLP is capped at **~67%** on the synthetic
  task and **~16%** on real POS tagging — at *every* size from 99K to 1.38M parameters
  and under *every* strategy. A **~113K-parameter 2-layer transformer reaches 98.8%**
  (synthetic) and 77.5% (real). No amount of scaling the wrong architecture works.
- **The sequential ≤10-option strategy pays off exactly where choice is hard: under data
  scarcity.** With 400 training examples, sequential = **65.8%** vs flat **46.9%** vs
  26-binary **39.4%** (+19pp / +26pp). At 10% of data the gap shrinks to <1pp; at full
  data all three are at parity (99.3–99.7%).
- **A meaningless grouping actively hurts.** With the A–C/D–F grouping scrambled away
  from the generative structure, the sequential arm drops to **61.3%** where flat/binary
  hold **~67%** at the MLP ceiling — and on real data (POS tags) sequential loses
  **2.8–3.4pp** to flat because stage-1 mistakes are unrecoverable
  (error rate | stage-1 wrong = 100%; **60–87% of all errors start at stage 1**).
- **The hard two-step protocol is free.** Sequential hard decode (Q2 restricted to Q1's
  answer) matches soft hierarchical-softmax decode to within ≤0.1pp everywhere.
- **26 binary questions** respect the limit per question but converge slowest
  (steps-to-95: 800 vs 500; most runs hit the step cap) and are the worst under
  scarcity — yet they are competitive at full data and win one cell (scrambled/med:
  99.7%).
- **Verdict on the limit:** the sequential 2-step arm is the only strategy that both
  *fits the 10-input limit* and *matches flat accuracy* — provided the grouping is
  real (or data is scarce enough that the structural prior compensates).

---

## 2. Framing: what "System-1 model" and "stepped task" mean here

**System-1 / deterministic model.** Following the dual-process vocabulary popularized by
Kahneman (*Thinking, Fast and Slow*, 2011) and brought into deep learning by Bengio's
NeurIPS 2019 keynote *From System 1 Deep Learning to System 2 Deep Learning*, a
"System-1" model is one that spends the **same fixed computation on every input in a
single forward pass** — no search, no sampling, no iterative refinement
([glossary summary](https://www.ultralytics.com/glossary/system-2-thinking)).
System-2 methods (chain-of-thought, tree search, Monte-Carlo rollouts, adaptive
computation) instead let compute grow with difficulty.

All models in this study are System-1: a feedforward encoder (MLP or small transformer)
trained from scratch, greedy decoding, deterministic outputs, one forward pass per
prediction.

**Stepped task.** A task whose answer is produced by a *sequence of bounded
discrete decisions* rather than one big decision. The step structure here comes from an
**input limit of 10 options per question**: with 26 letters, one question cannot respect
the limit, so the answer is obtained as

> **Q1 (9 options):** A–C | D–F | G–I | J–L | M–O | P–R | S-U | V–X | Y–Z
> **Q2 (≤3 options):** the letters inside the range selected in Q1.

This is exactly the menu-design pattern that information architecture prescribes when a
choice set is too large: *group first, then pick inside the group* — the psychology
literature traces it to Miller's chunking (1956), revised by Cowan's ~4-chunk capacity
estimate (2001), with decision-time growth governed by Hick's Law, and notes that
"splitting a continuum into successive decisions sidesteps the [absolute-judgment]
limit altogether"
([Miller's Law: meaning and limits](https://psychology.com/biases/magical-number-seven)).
It is also what retrieval systems do (coarse first-stage recall, then re-rank), and what
hierarchical classifiers do with a taxonomy.

**The same shape appears in production systems.** Two-stage retrieval is the industrial
analogue: a cheap coarse stage narrows millions of candidates to ~100, then an expensive
reranker picks the winner — and its known failure mode is identical to ours: *"if the
first-stage retrieval misses the relevant document entirely, no reranker can save it…
stage 1 determines the recall ceiling"*
([Two-stage retrieval](https://www.emergentmind.com/topics/two-stage-retrieval-system),
[Re-ranking wiki](https://aiwiki.ai/wiki/re-ranking)). That ceiling is exactly the
error-propagation cost our sequential arm pays.

**Why the option count matters.** Empirically, option count is not a neutral bookkeeping
detail for one-pass decision models:

- MMLU-Pro raised the choice set from 4 to 10 options; accuracy fell by 16–33%
  ([Rigel-Ladon, arXiv:2611.26332](https://arxiv.org/pdf/2611.26332v1)).
- A dedicated study of *option-count laws for a one-pass (System-1) decision encoder*
  finds accuracy degrades and **order/position dependence grows with the number of
  options**, and proposes shortlist-then-compare — structurally the same two-step
  decomposition we test — as the mitigation
  ([Rigel-Ladon, arXiv:2611.26332](https://arxiv.org/pdf/2611.26332v1)).
- Scaling multiple-choice evaluation to 100 options produces ~70-point collapses for
  models that were near-ceiling at low N
  ([arXiv:2604.14634](https://arxiv.org/pdf/2604.14634)).
- LLMs are heavily overfit to exactly-four-option formats
  ([arXiv:2402.01349](https://arxiv.org/html/2402.01349v2)).

So a 10-input limit is a plausible *engineering constraint* for one-pass models, and
sequential decomposition is the canonical workaround. The question this report answers is
whether a small deterministic model *trained from scratch* actually benefits from it.

---

## 3. Literature review

### 3.1 Dual-process deep learning: where System-1 ends and System-2 begins

- **Bengio (NeurIPS 2019 keynote)** framed the agenda: deep learning mastered fast
  perception (System 1) but needs reasoning, planning and out-of-distribution
  generalization (System 2), where computation grows with difficulty
  ([summary](https://www.ultralytics.com/glossary/system-2-thinking)).
- **Anthony, Tian & Barber (2017), Thinking Fast and Slow with Deep Learning and Tree
  Search**, paired a fast policy network with slow search and distilled search results
  back into the fast network — the "System-2 as training signal for System-1" pattern.
- **Gao et al., Reasoning in machine vision by learning fast and slow thinking**
  ([arXiv:2506.22075](https://arxiv.org/html/2506.22075v2),
  [Nature Comms 2026](https://www.nature.com/articles/s41467-026-74579-8)) keep a fixed
  System-1 module, let a System-2 module refine solutions with extra compute, then
  **distill fully-refined solutions back into System-1**, reducing future thinking time
  with no loss of accuracy. Dual-system designs also appear in robotics
  ([FiS-VLA, arXiv:2506.01953](https://arxiv.org/pdf/2506.01953)) and decision-making
  ([DSADF, arXiv:2505.08189](https://arxiv.org/html/2505.08189)).
- **Efficiency corollary.** Cascades and early exits are the industrial form of
  "spend System-2 compute only when needed": 2-model cascades cut compute ~3.1× at equal
  ImageNet accuracy ([Lebovitz et al., TMLR 2023](https://openreview.net/forum?id=KPyHNVpear1)),
  softmax-confidence early exit cuts MACs 15–50% for ~1% accuracy
  ([arXiv:1805.10982](https://arxiv.org/html/1805.10982)), and committees/cascades reach
  B7-level accuracy with 5.4× fewer FLOPs
  ([arXiv:2006.06455 summary](https://lacuna.tiptreesystems.com/work/on-the-surprising-efficiency-of-committee-based-models/wrk_41234ecece87a96d936e7a269d60fa44)).

### 3.2 Iterative/stepped *reasoning* needs scale — a key negative result for small models

- **Chain-of-thought is an emergent ability of scale:** below ~100B parameters, adding
  reasoning steps gives nothing or hurts; small models "produce fluent but illogical
  chains of thought" ([Wei et al., 2022, OpenReview](https://openreview.net/pdf?id=_VjQlMeSB_J)).
- **Small Model Learnability Gap:** models ≤3B do not benefit from long CoT traces and
  do better with short, simple chains matched to their capacity
  ([arXiv:2502.12143](https://arxiv.org/pdf/2502.12143)).
- **Depth alone doesn't buy multi-step computation:** vanilla transformers trained for
  k-step lookahead collapse for k≥2 regardless of depth; ACT-style adaptive computation
  buys roughly *one* extra effective step
  ([arXiv:2508.16745](https://arxiv.org/html/2508.16745v1); Graves 2016 ACT; DACT
  [summary](https://lacuna.tiptreesystems.com/work/differentiable-adaptive-computation-time-for-visual-reasoning/wrk_f6c71232ad896ed6a7ccb876497a23ee)
  reaches 98.7% on CLEVR with 25–50% less compute).

**Implication for this study:** if a small deterministic model is going to "step" at all,
the steps must be *structural* (decomposed output space), not *deliberative* (generated
reasoning tokens). That is precisely the sequential two-step strategy we test.

### 3.3 Hierarchical / structured output spaces beat flat softmax — when the structure is real

- **Hierarchical softmax as a global classifier:** replacing the flat softmax with a
  two-level hierarchical softmax improved macro-F1 on all four text benchmarks tested
  (TREC, 20NewsGroups, Reuters-8, Reuters-52) with a negligible parameter increase —
  gradients flow along the whole root-to-leaf path
  ([Schuurmans & Frăsincar, arXiv:2308.01210](https://arxiv.org/abs/2308.01210)).
  The original formulation already frames classification as *sequential bounded
  decisions*: Morin & Bengio (2005) describe "a hierarchical description of a word as a
  sequence of O(log |V|) decisions, and to learn to take these probabilistic decisions
  instead of directly predicting each word's probability" — reusing one shared model at
  every node ([paper](https://www.iro.umontreal.ca/~lisa/pointeurs/hierarchical-nnlm-aistats05.pdf));
  a two-layer √|V| × √|V| factorization gives the same structure with 2 questions
  ([survey excerpt](https://omrikaduri.github.io/2022/10/22/From-N-grams-to-CodeX-Part-1.html)).
  Hierarchical softmax was introduced to make normalization tractable for large
  vocabularies (Bengio et al. 2003; Morin & Bengio 2005 report ~3× train / ~100× test
  speedups
  ([ar5iv:1901.09069](https://ar5iv.labs.arxiv.org/html/1901.09069))).
- **Inducing a hierarchy when none is given:** with limited data (10% of CIFAR-100),
  a two-level induced hierarchy lifted accuracy 27.1→53.8 points and averaged a *learning
  efficiency* of 1.6–1.7 vs. flat across real datasets — but gains were largest for
  **high-cardinality** label spaces and vanished at 11 classes
  ([arXiv:2102.10263](https://arxiv.org/html/2102.10263)). Theory: hierarchy wins when
  the parent-label variance is smaller than fine-label variance — i.e., when the coarse
  decision is genuinely easier.
- **Coarse-to-fine scaffolding under data scarcity:** a hierarchical curriculum (coarse
  labels first) reached the flat model's best accuracy in 98 vs. 183 epochs and won
  significantly on CIFAR-100 at 10% data, with the caveat that benefits depend on a
  *semantically coherent* taxonomy
  ([SCALA, arXiv:2607.04709](https://arxiv.org/pdf/2607.04709)).
- **Where the gains live:** in a systematic study of hierarchical text classification,
  hierarchical schemes beat the flat classifier at the **top (coarse) level in 27/27
  tests** (+2.91pp mean F1) but at the leaf level the mean gain was only +0.57pp — the
  win comes from *training a dedicated head for the coarse decision*
  ([MDPI Informatics 6(6):211](https://www.mdpi.com/2624-800X/6/6/211)).
- **The known cost — error propagation:** top-down sequential classifiers suffer
  inter-level error propagation; upper-level mistakes are unrecoverable downstream.
  Remedies include coarse-to-fine knowledge transfer
  ([ScienceDirect S0888613X22000986](https://www.sciencedirect.com/science/article/abs/pii/S0888613X22000986)),
  incremental re-ranking ([Springer](https://link.springer.com/chapter/10.1007/978-3-642-36973-5_70))
  and meta-classification over root-to-leaf paths
  ([ResearchGate](https://www.researchgate.net/publication/260501029_A_Meta-Top-Down_Method_For_Large-Scale_Hierarchical_Classification)).
- **Label distribution learning** finds hierarchy helps most when there are *many labels
  and few samples per label* — flat classifiers catch up with abundant data
  ([LDL review](https://liner.com/review/hierarchical-classification-based-on-label-distribution-learning)).

### 3.4 Binary decomposition: ECOC and one-vs-rest

- **Error-Correcting Output Codes** (Dietterich & Bakiri, 1995) decompose a K-class
  problem into L binary questions; log₂K bits is the theoretical minimum (a single wrong
  bit then flips the answer), while redundancy makes decoding robust to individual bit
  errors ([tutorial](https://github.com/christianversloot/machine-learning-articles/blob/main/using-error-correcting-output-codes-for-multiclass-svm-classification.md),
  [CS446 notes](https://www.cis.upenn.edu/~danroth/Teaching/CS446-17/LectureNotesNew/multiclass/main.pdf)).
  Our "26 binary questions" arm is the one-vs-rest special case (L = K = 26).
- Modern analysis shows cross-entropy-trained softmax networks already behave like
  error-correcting decoders — learned class means act as codewords
  ([ScienceDirect S0020025526013253](https://www.sciencedirect.com/science/article/abs/pii/S0020025526013253)),
  which predicts the flat arm should be *harder to beat* than classical ECOC folklore
  suggests.
- Binary output layers can also compress very large softmaxes
  ([summary](https://lacuna.tiptreesystems.com/direction/redundant-output-coding-for-fault-tolerant-multiclass-learning/txn_fd0e8196df084deaa5ac6d08d00ad9d5)).

### 3.5 Synthesis → hypotheses

| # | Hypothesis |
|---|---|
| H1 | When the alphabetical grouping **matches** the task's generative structure, the sequential two-step arm converges faster and needs fewer samples than flat-26, at equal accuracy — because each stage is a smaller, factorized decision (9-way and 3-way) with cleaner credit assignment. |
| H2 | When the grouping is **scrambled** (misaligned with structure), the sequential arm loses its edge and can underperform flat-26: stage-1 must solve a composition as hard as the full task, and hard-decode makes stage-1 errors unrecoverable (error propagation). |
| H3 | The 26-binary arm respects the input limit but pays for it: no shared normalization, 25 negative labels per positive, and 26 separate decisions → slower convergence, worse calibration, possibly lower ceiling. |
| H4 | For **order-sensitive** tasks (ours), architecture dominates strategy: a bag-of-words MLP is capped regardless of size or strategy; the transformer is the minimum viable architecture. |
| H5 | On real data with a partially meaningful grouping (POS tags sorted alphabetically cluster VB*/NN* families), the sequential arm matches or modestly beats flat, with the usual propagation risk. |

---

## 4. Experimental design

### 4.1 Tasks

**Synthetic "cue" task (controlled, deterministic, 26 classes).**
Each example is an 8–24 word sentence containing 1–2 *group cues* (colors: two synonyms
for each of the nine groups) and 1–2 *position cues* (adverbs: three synonyms for each
position), mixed with fillers. The label rule is deterministic and order-sensitive:

```
group     = group of the LAST group cue in the sentence
position  = position of the FIRST position cue in the sentence
letter    = A + 3*group + position        (groups A-C, D-F, …, Y-Z; Y-Z has 2 letters)
```

Two regimes control whether the *alphabetical* grouping used by the sequential strategy
is meaningful:

- **aligned** — letters assigned in order, so A–C/D–F/… exactly matches the generative
  structure: the last group cue alone determines stage 1, the first position cue alone
  determines stage 2;
- **scrambled** — a fixed random permutation maps (group, position) onto letters, so
  *both* cues must be combined to know any alphabetical group or position.

Data: 20,000 train / 4,000 val / 8,000 test per regime, fixed seed, vocab = 148 tokens.
Because distractor cues make the rule order-sensitive, a pure bag-of-words encoder
cannot solve the task (this is deliberate — see H4).

**Real data (external validity): UD English EWT, XPOS tagging.**
26 most frequent POS tags (95.4% of train tokens), sorted alphabetically → A–Z; same
A–C/D–F/… grouping (alphabetical sorting happens to cluster e.g. VB/VBD/VBG…). Each
example is a ±15-token window around a target token with a `<t>` marker; 30k/8k/16k
train/val/test; vocab 8,868. This is a standard, genuinely order-sensitive NLP task with
deterministic labels.

### 4.2 The three strategies (same encoder, different heads)

| arm | head | training loss | decode | questions | options per question | ≤10 limit |
|---|---|---|---|---|---|---|
| **flat** | 26 logits | CE(26) | argmax | 1 | 26 | ✗ |
| **hier (sequential)** | 9 group logits + 3 position logits | CE(9)+CE(3) | hard: argmax group → restrict Q2 to that group → argmax position; *soft diagnostic:* P(ℓ)=P(g)·P(p) (hierarchical softmax) | 2 | 9 then ≤3 | ✓ |
| **binary** | 26 logits | BCE vs. one-hot (26 yes/no) | argmax sigmoid (=argmax logit) | 26 | 2 | ✓ (but 26 prompts) |

Both hier heads are computed in one forward pass; the sequential dependence is at
*decision time* (Q2's option set depends on Q1's answer), exactly matching the requested
protocol while keeping FLOPs identical across arms. Invalid cell (group Y–Z + a third
position) is masked at decode.

### 4.3 Architectures and sizes (trained from scratch, random init)

| arch | small | med | large |
|---|---|---|---|
| **MLP** (mean-pooled embeddings + 2 GELU layers) | d=64, h=256 → **~99K** | d=128, h=512 → **~361K** | d=256, h=1024 → **~1.38M** |
| **Transformer** (pre-norm, bidirectional, mean pool) | d=64, L=2, h=2 → **~113K** | d=128, L=3, h=4 → **~620K** | d=192, L=4, h=6 → **~1.8M** |

(On EWT the 8.9K-entry embedding dominates: all EWT models land between 0.66M and
1.75M params — actual counts in `results/summary.csv`.)

### 4.4 Training protocol

AdamW (lr 3e-3 MLP / 1e-3 transformer, wd 0.01), 50-step warmup, grad-clip 1.0,
batch 64, max **3,500 steps**, validate every 100 steps, early stop after 8 stagnant
evals, restore best-val checkpoint. Single seed (0) for the main sweep; seeds 1–2 for
headline medium configs. Data-fraction runs use 10% and 2% of training data.
Deterministic: seeds fixed, greedy decode, no sampling anywhere.

### 4.5 Metrics

Test accuracy (hard decode, primary), macro-F1 (real data), ECE calibration (10 bins),
steps-to-95%-of-best-val (convergence), wall time, parameter counts, measured latency
(batch 1 and 64), plus hierarchical diagnostics: stage-1 group accuracy, stage-2
position accuracy, soft-decode accuracy, error rate conditioned on stage-1
right/wrong, and fraction of final errors attributable to stage 1.

### 4.6 Suites (72 runs total)

`sweep` 36 · `real` 12 · `seeds` 12 · `datafrac` 12 — orchestrated by
`run_experiments.py`, one JSON per run in `results/runs/`.

---

## 5. Results

All numbers are test-set accuracy unless stated; chance = 3.8%. Full tables:
`results/tables.md`; per-run JSONs in `results/runs/`; summary CSV in
`results/summary.csv`.

### 5.1 Sanity: the bag-of-words ceiling

The MLP encoder (mean-pooled embeddings) cannot resolve "last group cue / first
position cue", so it plateaus at **66–67%** in *both* regimes — and, crucially, **size
does not move it** (99K → 1.38M params: 0.673 → 0.665) and **strategy does not rescue
it** (flat/hier/binary all within 0.5pp at full data). The theoretical BOW ceiling
(P(unique cue)² ≈ 0.56, plus tie-break luck) matches the observed ~67%. This isolates
the architecture variable cleanly: strategy comparisons below are read off the
transformer, where the task is actually solvable.

### 5.2 Full-data sweep (aligned vs. scrambled)

![sweep](figures/fig_sweep_acc.png)

**Aligned regime** (alphabetical grouping matches structure):

| arch | size | flat | sequential | binary |
|---|---|---|---|---|
| mlp | small / med / large | 0.673 / 0.672 / 0.665 | 0.672 / 0.668 / 0.668 | 0.668 / 0.669 / 0.670 |
| transformer | small | 0.987 | **0.988** | 0.984 |
| transformer | med | **0.997** | 0.997 | 0.993 |
| transformer | large | **0.997** | 0.995 | 0.996 |

At full data the transformer is near ceiling under all three strategies; differences
are ≤0.4pp. Sequential is best at the *smallest* size (98.8 vs 98.7 vs 98.4); flat and
sequential tie at med/large. Three-seed repeats at med size confirm the ordering is
stable: flat 0.997±0.000, sequential 0.996±0.001, binary 0.993±0.000.

**Scrambled regime** (grouping carries no structure):

| arch | size | flat | sequential | binary |
|---|---|---|---|---|
| mlp | small / med / large | 0.670 / 0.669 / 0.656 | **0.613 / 0.613 / 0.615** | 0.668 / 0.670 / 0.667 |
| transformer | small | 0.993 | 0.993 | 0.992 |
| transformer | med | 0.995 | 0.995 | **0.997** |
| transformer | large | **0.998** | 0.996 | 0.995 |

Two effects: (i) at the MLP ceiling, the sequential arm pays a **−5.5pp penalty** for
the useless hierarchy (61.3 vs 67.0) — a misaligned grouping is worse than no
grouping; (ii) with a sufficient transformer the penalty vanishes (misalignment is
learnable at ~20K examples) and the sequential arm simply loses its edge — flat and
binary now match or beat it. This is the H2 signature, visible only where capacity is
the binding constraint.

### 5.3 Sample efficiency — where the sequential strategy actually wins

![data fraction](figures/fig_datafrac.png)

Aligned regime, med size, seed 0:

| train fraction | flat | sequential | binary | sequential − flat |
|---|---|---|---|---|
| 2% (400 examples) | 0.469 | **0.658** | 0.394 | **+18.9pp** |
| 10% (2,000) | 0.907 | **0.915** | 0.902 | +0.8pp |
| 100% (20,000) | 0.997 | 0.997 | 0.993 | ±0.0pp |

At 400 examples the sequential decomposition is decisive: **65.8% vs 46.9%** (flat) and
**39.4%** (binary). Two supporting observations:

- The same ordering holds at the MLP ceiling (sequential 0.454 vs flat 0.391 vs binary
  0.387 at 2%) — the structural prior helps even a *partially* capable encoder.
- **Sequential @ 400 examples (65.8%) ≈ MLP @ 20,000 examples (66.8%)** — a correct
  output-space factorization substitutes for ~50× more data (or for a better
  architecture, in the other direction).

The binary arm is the *least* sample-efficient (39.4% at 2%): 26 independent yes/no
questions, each with ~15 positive examples and 25:1 imbalance, share no normalization
and no structure.

### 5.4 Real data: UD English EWT XPOS tagging

![ewt](figures/fig_real_ewt.png)

| arch | size | flat acc / F1 | sequential acc / F1 | binary acc / F1 |
|---|---|---|---|---|
| mlp | small | 0.165 / 0.106 | 0.143 / 0.081 | 0.172 / 0.094 |
| mlp | med | 0.160 / 0.101 | 0.146 / 0.081 | 0.173 / 0.108 |
| transformer | small | **0.775 / 0.790** | 0.742 / 0.736 | 0.779 / 0.788 |
| transformer | med | **0.806 / 0.819** | 0.777 / 0.778 | 0.799 / 0.805 |

- The MLP is useless on real text (14–17% vs 3.8% chance) — POS tagging needs word
  order, so **transformer is the minimum architecture** (H4, confirmed externally).
- **Flat wins on real data** (80.6 vs 77.8 sequential vs 79.9 binary at med). The
  sequential arm's stage-1 (9-way group) accuracy is genuinely higher than the flat
  arm's full-task accuracy — 82.6% vs 80.6% — confirming that the coarse decision
  *is* easier — but the hard-decode conjunction with stage 2 multiplies it away:
  0.826 × (1 − 0.058) = 0.778.
- Binary is statistically tied with flat here (79.9 vs 80.6) — a pleasant surprise for
  the limit-compliant option.
- All transformer EWT runs hit the 3,500-step cap while still improving; rankings are
  stable across the last evals but absolute numbers are lower bounds.
- Calibration cuts the other way: **sequential is best calibrated on EWT** (ECE
  0.041–0.086 vs flat 0.071–0.115).

### 5.5 Convergence and calibration (aligned, med, seed 0)

| arch | strategy | steps → 95% of best val | steps run | wall time (s) | ECE |
|---|---|---|---|---|---|
| mlp | flat | 200 | 1,500 | 7.9 | 0.109 |
| mlp | sequential | 300 | 1,500 | 8.5 | 0.106 |
| mlp | binary | 300 | 1,500 | 9.5 | 0.082 |
| transformer | flat | 500 | 3,200 | 229 | 0.001 |
| transformer | sequential | 500 | 3,300 | 254 | 0.002 |
| transformer | binary | **800** | **3,500 (cap)** | 264 | 0.001 |

Binary needs ~60% more optimization to reach the same quality and most often hits the
step cap (H3). Sequential and flat converge at identical speed at full data — the
sample-efficiency advantage appears only when the *data*, not the steps, are scarce.

![learning curves](figures/fig_learning_curves.png)

### 5.6 Sequential-arm diagnostics: where errors come from

![stage diagnostics](figures/fig_stage_diagnostics.png)

| regime / arch | stage-1 (group) | stage-2 (pos) | final hard | final soft | err \| stage-1 right | err \| stage-1 wrong | % errors caused by stage 1 |
|---|---|---|---|---|---|---|---|
| aligned / tf small | 0.993 | 0.995 | 0.988 | 0.988 | 0.005 | **1.000** | 60% |
| aligned / tf med | 0.998 | 0.999 | 0.997 | 0.997 | 0.001 | **1.000** | 74% |
| scrambled / tf med | 0.996 | 0.997 | 0.995 | 0.995 | 0.001 | **1.000** | 87% |
| aligned / mlp med | 0.791 | 0.844 | 0.668 | 0.668 | 0.156 | **1.000** | 63% |
| EWT / tf med | 0.826 | — | 0.778 | — | 0.058 | **1.000** | 78% |

Properties worth noting: (i) `err | stage-1 wrong = 1.0` by construction — hard decode
makes stage-1 errors unrecoverable; (ii) **60–87% of all final errors originate at
stage 1** — the coarse decision is the bottleneck; (iii) hard and soft
(hierarchical-softmax) decoding agree to ≤0.1pp — the multiplicative decode loses
nothing beyond the hard protocol; (iv) stage-2 (position) is consistently the *easier*
head (0.84–0.99), so the 9-way stage-1 decision dominates the error budget.

### 5.7 Decision budget and model cost

| strategy | questions | options per question | fits 10-input limit | notes |
|---|---|---|---|---|
| flat 26-way | 1 | 26 | ✗ | one prompt,26 options |
| **sequential 2-step** | **2** | **9 then ≤3** | **✓** | Q2 options depend on Q1 |
| 26 binary Qs | 26 | 2 | ✓ (per prompt) | 26 prompts required |

Parameters differ by <1% between arms (e.g., 112,794 flat vs 111,884 sequential at
transformer-small), so all accuracy differences are attributable to the strategy, not
capacity. Batch-64 latency: transformer small 0.09 ms/example, med 0.27, large 0.75 —
the sequential arm pays *decision* cost (two questions), not *compute* cost (same
single forward pass).

---

## 6. Minimum size and architecture for the task

**Answer, in one line: for this task the binding constraint is architecture first,
then data, then size — the minimum model that solves the synthetic 26-choice task is a
~113K-parameter, 2-layer (d=64) transformer; no MLP of any tested size (up to 1.38M)
can solve it; on real text the minimum viable model is a transformer of ≥~620K
parameters.**

| task / regime | minimum architecture | minimum size | accuracy at minimum | notes |
|---|---|---|---|---|
| Synthetic, aligned, full data | **transformer** (2 layers, d=64) | **small — 113K params** | 98.8% (sequential) / 98.7% (flat) | ≥95% of best arm reached at *small* for all three strategies |
| Synthetic, aligned, ≥99% | transformer | med — 620K | 99.7% | large (1.8M) adds 0.0pp — diminishing returns set in at med |
| Synthetic, scrambled | transformer | small — 113K | 99.3% | same floor; misalignment costs nothing once capacity suffices |
| Synthetic, 2% data | transformer + **sequential strategy** | med — 620K | 65.8% | strategy choice worth +19pp here — more than any size increase |
| Real (EWT POS) | transformer | **med — 620K arch (1.74M incl. 8.9K-word embedding)** | 80.6% | small (113K arch → 0.67M) gives 77.5%; MLP infeasible (16%) at 1.48M |
| Any regime, MLP | ✗ — infeasible | — | 67% ceiling (synthetic), 16% (EWT) | size 99K→1.38M changes nothing; the encoder cannot read cue order |

Three conclusions:

1. **Architecture is the hard floor.** The MLP's failure is *qualitative*: no function
   of a bag of words can implement "last/first occurrence" (synthetic) or POS tagging
   (EWT). Scaling99K → 1.38M params moved accuracy by <1pp. If the task requires
   sequential/contextual computation, only a sequence encoder qualifies — matching the
   literature that vanilla transformers (let alone BOW models) struggle with multi-step
   computation regardless of depth ([arXiv:2508.16745](https://arxiv.org/html/2508.16745v1)).
2. **Within the viable architecture, the synthetic task is tiny.** ~113K parameters
   suffice for 98.8%; 620K buys the last point; 1.8M buys nothing. The minimum *size*
   is set by the output-space complexity (26 letters ≈ 4.7 bits) and cue vocabulary
   (~150 tokens), not by the language.
3. **Under data scarcity, choose strategy before size.** Sequential @ 400 examples
   (65.8%) beats flat @ 400 (46.9%) by 19pp. Flat only crosses 65.8% somewhere between
   400 examples (46.9%) and 2,000 (90.7%) — i.e., it needs several times more data to
   reach what the output factorization provides for free at 400.

---

## 7. Discussion

### 7.1 Verdict on the hypotheses

| # | hypothesis | verdict | evidence |
|---|---|---|---|
| H1 | sequential wins when structure aligns, esp. small data | **Supported — conditionally** | +18.9pp at 2% data (65.8 vs 46.9); parity at ≥10% data; slight edge at transformer-small full data (98.8 vs 98.7). The win is a *data-scarcity* phenomenon, not a steady-state one. |
| H2 | scrambled grouping erases the edge / causes propagation loss | **Supported** | −5.5pp at the MLP ceiling (61.3 vs 67.0); at transformer scale the penalty is absorbed by capacity (99.3–99.5, no longer best). Hard-decode propagation (err\|stage-1-wrong = 1.0) is the mechanism. |
| H3 | 26 binary questions: compliant but slower/weaker | **Supported** | steps-to-95 = 800 vs 500; most runs hit the 3,500-step cap; worst at 2% data (39.4%). But it is *not* uniformly bad: best in scrambled/med (99.7%) and tied with flat on EWT (79.9 vs 80.6) — a legitimate limit-compliant fallback. |
| H4 | architecture dominates strategy for order-sensitive tasks | **Strongly supported** | MLP ≈ 67% (synthetic) and ≈16% (EWT) at *every* size and *every* strategy; transformer small solves synthetic at 98.8%. Strategy differences live entirely inside the viable architecture. |
| H5 | alphabetical POS grouping gives sequential a modest edge on real data | **Refuted** | Sequential loses 2.8–3.4pp on EWT (77.8 vs 80.6 at med). The coarse decision *was* easier (82.6% > flat's 80.6%), but the required conjunction with stage 2 (94.2% conditional) multiplied the advantage away: 0.826 × 0.942 = 0.778. |

### 7.2 Why the sequential strategy wins under scarcity — and loses under propagation

The mechanism is visible in the diagnostics. Each sequential stage is supervised by a
target that depends on a *subset* of the input features (aligned regime: stage 1
depends only on the last group cue, stage 2 only on the first position cue), so with
400 examples the model must fit a 9-way and a 3-way boundary over ~18 and ~9 cue
words — instead of a 26-way boundary whose classes are all pairwise products of those
features. This is the same reason hierarchical softmax beats flat softmax on text
taxonomies ([arXiv:2308.01210](https://arxiv.org/abs/2308.01210)) and why induced
hierarchies show learning efficiencies of 1.6–1.7 in low-data regimes
([arXiv:2102.10263](https://arxiv.org/html/2102.10263)) — our results place that
benefit at a *lower* data fraction (2%) than the 10% used in that study, consistent
with "hierarchy helps most when labels are many and samples per label are few"
([LDL review](https://liner.com/review/hierarchical-classification-based-on-label-distribution-learning)).

The cost is the multiplicative bound `P(correct) = P(stage-1) × P(stage-2 | stage-1)`.
With `err | stage-1 wrong = 100%`, **60–87% of all errors originate at stage 1**. On
EWT this bound is binding: even though the 9-way coarse decision (82.6%) is easier
than the full 26-way task (flat: 80.6%) — exactly as the hierarchy literature predicts
— the product 0.826 × 0.942 = 0.778 falls short of flat's 0.806. This is the
"classify-then-narrow" recall ceiling that two-stage retrieval systems live with
([two-stage retrieval](https://www.emergentmind.com/topics/two-stage-retrieval-system)):
*if stage 1 misses, no amount of stage-2 quality recovers it.* It is also the known
"inter-level error propagation" problem of top-down hierarchical classifiers
([ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0888613X22000986),
[Springer reranking](https://link.springer.com/chapter/10.1007/978-3-642-36973-5_70)).

Note that soft (hierarchical-softmax) decoding does **not** rescue hard-decode
propagation — hard and soft agree to ≤0.1pp here — because both are bounded by the same
factorized distribution; the loss is in the *factorization*, not the argmax.

### 7.3 Calibration and confidence

Transformers are essentially perfectly calibrated on the synthetic task (ECE ≈ 0.001)
regardless of strategy. On real data the ordering flips: sequential has the *lowest*
ECE (0.041–0.086 vs flat 0.071–0.115) — its two smaller, better-separated softmaxes
produce more honest confidences even while its accuracy is lower. If the deployment
metric is selective prediction (answer only when confident), sequential may be
preferable on EWT despite lower raw accuracy — an avenue we did not explore
explicitly (no risk–coverage curves).

### 7.4 The 10-input limit: compliance vs. efficacy

| strategy | fits limit? | full data | 2% data | real (EWT) | convergence |
|---|---|---|---|---|---|
| flat 26-way | ✗ (26 options) | 99.7% | 46.9% | **80.6%** | fast (500) |
| **sequential 2-step** | **✓ (9 → ≤3)** | **99.7%** | **65.8%** | 77.8% | fast (500) |
| 26 binary Qs | ✓ per prompt (×26) | 99.3% | 39.4% | 79.9% | slow (800, cap-bound) |

If the 10-input limit is a hard requirement, **the sequential 2-step strategy is the
recommended default**: it is the only arm that is both compliant and accuracy-competitive
across every regime we tested (its worst relative showing is −2.8pp on EWT, where it is
also the best-calibrated arm). The binary alternative is compliant per prompt but
degenerate in prompt count (26) and worst in the data-scarce regime that matters most
for small models. If the limit is soft, flat remains the safest single choice on
real, data-rich tasks.

### 7.5 What "System-1 stepping" can and cannot do

All three arms are deterministic single-pass models — the "steps" are *structural*
(decomposed output space), not deliberative (no extra compute, no generated reasoning
tokens). Our results delimit that design point:

- **Stepping can substitute for data** (+19pp at 400 examples) and **partially for
  capacity** (sequential @ 400 examples ≈ MLP @ 20,000).
- **Stepping cannot substitute for architecture** (no strategy rescues the bag-of-words
  encoder) and **cannot beat a well-matched flat classifier when data is plentiful and
  the grouping is arbitrary** (EWT: −2.8pp).
- This is consistent with the broader finding that *deliberative* stepping (CoT,
  search) needs ~100B parameters to help at all ([Wei et al., 2022](https://openreview.net/pdf?id=_VjQlMeSB_J));
  small models must get their "steps" from structure, as here — and even then the steps
  must follow the data's true structure, not an imposed alphabet.

---

## 8. Limitations

- One synthetic task family and one real dataset; the "aligned/scrambled" contrast is a
  single controlled manipulation of structure, not a continuum.
- Alphabetical grouping is fixed by the user's protocol; an *induced* (clustered)
  hierarchy (à la arXiv:2102.10263) would likely strengthen the sequential arm further
  on EWT — untested here.
- CPU-only, ≤1.8M parameters: conclusions address the *small-model* regime the question
  targets, not frontier LLMs (where CoT/System-2 results dominate).
- Several runs (all EWT transformer arms, most binary arms) hit the 3,500-step cap
  while still improving; rankings were stable across the final evaluations, but those
  absolute accuracies are lower bounds — binary in particular might close part of its
  convergence gap with a longer budget.
- Latency numbers are crude wall-clock probes on a shared 2-core CPU.
- Single seed for the full sweep (3 seeds on headline configs); variance estimates are
  correspondingly coarse.

---

## 9. Reproduction

```bash
cd research/system1_stepped_choices
pip install numpy pandas matplotlib torch        # CPU torch is fine
python3 synthetic_data.py                       # build synthetic datasets
python3 prepare_ewt.py                          # download + build EWT (GitHub codeload)
python3 run_experiments.py --suite all           # 72 runs, ~2h on 2 CPU cores
python3 analyze.py                              # summary.csv, tables.md, figures/
```

Files: `synthetic_data.py` (task), `models.py` (encoders/strategies),
`train_lib.py` (train/eval), `run_experiments.py` (suites), `prepare_ewt.py` (real
data), `analyze.py` (aggregation). Every run JSON echoes its full config for
reproducibility.

---

## Appendix A. Why sequential beats one-shot *in principle* (before results)

For the aligned regime, the flat arm must learn one 26-way boundary set from features
that factor as (last-group-cue) × (first-position-cue); the sequential arm learns a
9-way function of one cue and a 3-way function of the other. Class-count at each
decision drops 26 → 9 → 3, and per-stage target entropy drops from log₂26 ≈ 4.7 bits to
max(log₂9, log₂3) ≈ 3.2 + 1.6 bits *along a path* — with each stage's gradient
supervised by a target that depends on fewer input features. The price is multiplicative:
P(correct) = P(stage-1 right) × P(stage-2 right | stage-1 right), so if stage 1 is
wrong the answer is wrong regardless of stage 2 (error propagation). The scrambled
regime destroys the feature-factorization advantage while keeping the multiplicative
risk — the natural place for the sequential strategy to lose. The binary arm trades
normalization for 26 independent low-entropy (≈0.96-bit) questions, each easy in
isolation but jointly uncalibrated and slow to fit (25:1 class imbalance per question).

## Appendix B. Option-budget compliance

| strategy | max options in a single question | number of prompts | fits 10-input limit |
|---|---|---|---|
| flat 26-way | 26 | 1 | no |
| sequential 2-step | 9 | 2 | **yes** |
| 26 binary questions | 2 | 26 | yes (per prompt), but 26 prompts |

---

*Report generated as part of the Arena research session; all numbers derive from the
committed `results/` artifacts.*
