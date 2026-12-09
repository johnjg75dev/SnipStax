# Result tables

## Test accuracy — synthetic, aligned regime (full data, seed 0)

| arch | size | flat | hier | binary | best |
|---|---|---|---|---|---|
| mlp | large | 0.665 | 0.668 | 0.670 | 0.670 |
| mlp | med | 0.672 | 0.668 | 0.669 | 0.672 |
| mlp | small | 0.673 | 0.672 | 0.668 | 0.673 |
| transformer | large | 0.997 | 0.995 | 0.996 | 0.997 |
| transformer | med | 0.997 | 0.997 | 0.993 | 0.997 |
| transformer | small | 0.987 | 0.988 | 0.984 | 0.988 |

## Test accuracy — synthetic, scrambled regime (full data, seed 0)

| arch | size | flat | hier | binary | best |
|---|---|---|---|---|---|
| mlp | large | 0.656 | 0.615 | 0.667 | 0.667 |
| mlp | med | 0.669 | 0.613 | 0.670 | 0.670 |
| mlp | small | 0.670 | 0.613 | 0.668 | 0.670 |
| transformer | large | 0.998 | 0.996 | 0.995 | 0.998 |
| transformer | med | 0.995 | 0.995 | 0.997 | 0.997 |
| transformer | small | 0.993 | 0.993 | 0.992 | 0.993 |

## Test macro-F1 — synthetic, aligned regime

| arch | size | flat | hier | binary |
|---|---|---|---|---|
| mlp | large | 0.660 | 0.662 | 0.661 |
| mlp | med | 0.665 | 0.662 | 0.662 |
| mlp | small | 0.666 | 0.666 | 0.659 |
| transformer | large | 0.997 | 0.995 | 0.996 |
| transformer | med | 0.997 | 0.997 | 0.993 |
| transformer | small | 0.987 | 0.988 | 0.984 |

## Minimum size to reach 95% of that arm's best accuracy (synthetic, full data)

| regime | arch | strategy | min size (>=95% of best) | best acc | acc @ min size |
|---|---|---|---|---|---|
| aligned | mlp | flat 26-way | small | 0.673 | 0.673 |
| aligned | mlp | sequential 2-step | small | 0.672 | 0.672 |
| aligned | mlp | 26 binary Qs | small | 0.670 | 0.668 |
| aligned | transformer | flat 26-way | small | 0.997 | 0.987 |
| aligned | transformer | sequential 2-step | small | 0.997 | 0.988 |
| aligned | transformer | 26 binary Qs | small | 0.996 | 0.984 |
| scrambled | mlp | flat 26-way | small | 0.670 | 0.670 |
| scrambled | mlp | sequential 2-step | small | 0.615 | 0.613 |
| scrambled | mlp | 26 binary Qs | small | 0.670 | 0.668 |
| scrambled | transformer | flat 26-way | small | 0.998 | 0.993 |
| scrambled | transformer | sequential 2-step | small | 0.996 | 0.993 |
| scrambled | transformer | 26 binary Qs | small | 0.997 | 0.992 |

## Seeds: test accuracy, mean ± std over 3 seeds (aligned, med size)

| arch | strategy | mean±std | count |
|---|---|---|---|
| mlp | flat | 0.666 ± 0.008 | 3 |
| mlp | hier | 0.668 ± 0.002 | 3 |
| mlp | binary | 0.664 ± 0.004 | 3 |
| transformer | flat | 0.997 ± 0.000 | 3 |
| transformer | hier | 0.996 ± 0.001 | 3 |
| transformer | binary | 0.993 ± 0.000 | 3 |

## Sample efficiency: test accuracy vs training fraction (aligned, med size, seed 0)

| data_frac | arch | flat | hier | binary |
|---|---|---|---|---|
| 0.02 | mlp | 0.391 | 0.454 | 0.387 |
| 0.02 | transformer | 0.469 | 0.658 | 0.394 |
| 0.1 | mlp | 0.613 | 0.622 | 0.636 |
| 0.1 | transformer | 0.907 | 0.915 | 0.902 |
| 1.0 | mlp | 0.672 | 0.668 | 0.669 |
| 1.0 | transformer | 0.997 | 0.997 | 0.993 |

## Real data — UD English EWT XPOS (26 tags, test acc)

| arch | size | flat | hier | binary |
|---|---|---|---|---|
| mlp | med | 0.160 | 0.146 | 0.173 |
| mlp | small | 0.165 | 0.143 | 0.172 |
| transformer | med | 0.806 | 0.777 | 0.799 |
| transformer | small | 0.775 | 0.742 | 0.779 |

## Real data — UD English EWT XPOS (test macro-F1)

| arch | size | flat | hier | binary |
|---|---|---|---|---|
| mlp | med | 0.101 | 0.081 | 0.108 |
| mlp | small | 0.106 | 0.081 | 0.093 |
| transformer | med | 0.819 | 0.778 | 0.805 |
| transformer | small | 0.790 | 0.736 | 0.788 |

## Convergence & calibration (aligned, med, seed 0): steps to 95% of best val / steps run / wall time s / ECE

| arch | strategy | steps_to_95 | steps_run | train_time_s | ece |
|---|---|---|---|---|---|
| mlp | flat | 200.000 | 1500.000 | 7.900 | 0.109 |
| mlp | hier | 300.000 | 1500.000 | 8.500 | 0.106 |
| mlp | binary | 300.000 | 1500.000 | 9.500 | 0.082 |
| transformer | flat | 500.000 | 3200.000 | 229.300 | 0.001 |
| transformer | hier | 500.000 | 3300.000 | 253.500 | 0.002 |
| transformer | binary | 800.000 | 3500.000 | 264.200 | 0.001 |

## Sequential-arm diagnostics (hier): hard decode acc | stage-1 group acc | stage-2 pos acc | soft decode acc | err|grp right | err|grp wrong | %errors from stage-1

| regime | arch | size | acc | stage1_group_acc | stage2_pos_acc | test_acc_soft_decode | err_rate_group_right | err_rate_group_wrong | pct_errors_from_group |
|---|---|---|---|---|---|---|---|---|---|
| aligned | mlp | large | 0.668 | 0.792 | 0.839 | 0.669 | 0.156 | 1.000 | 0.627 |
| aligned | mlp | med | 0.668 | 0.791 | 0.844 | 0.668 | 0.156 | 1.000 | 0.629 |
| aligned | mlp | small | 0.672 | 0.790 | 0.849 | 0.673 | 0.149 | 1.000 | 0.639 |
| aligned | transformer | large | 0.995 | 0.997 | 0.998 | 0.995 | 0.002 | 1.000 | 0.667 |
| aligned | transformer | med | 0.997 | 0.998 | 0.999 | 0.997 | 0.001 | 1.000 | 0.739 |
| aligned | transformer | small | 0.988 | 0.993 | 0.995 | 0.988 | 0.005 | 1.000 | 0.604 |
| scrambled | mlp | large | 0.615 | 0.691 | 0.770 | 0.614 | 0.110 | 1.000 | 0.803 |
| scrambled | mlp | med | 0.613 | 0.690 | 0.768 | 0.614 | 0.112 | 1.000 | 0.801 |
| scrambled | mlp | small | 0.613 | 0.689 | 0.769 | 0.611 | 0.110 | 1.000 | 0.804 |
| scrambled | transformer | large | 0.996 | 0.997 | 0.998 | 0.996 | 0.001 | 1.000 | 0.793 |
| scrambled | transformer | med | 0.995 | 0.996 | 0.997 | 0.995 | 0.001 | 1.000 | 0.868 |
| scrambled | transformer | small | 0.993 | 0.994 | 0.996 | 0.993 | 0.002 | 1.000 | 0.780 |

## Decision budget per prediction

| strategy | questions | options per question | max options in one question | fits 10-input limit? |
|---|---|---|---|---|
| flat 26-way | 1 | 26 | 26 | no |
| sequential 2-step | 2 | 9 then 2–3 | 9 | yes |
| 26 binary questions | 26 | 2 each | 2 | yes (but 26 prompts) |

## Model cost (flat arm; hier/binary differ by <5% of params)

| arch | size | params | lat_b1 | lat_b64 |
|---|---|---|---|---|
| mlp | small | 98586.000 | 0.219 | 0.005 |
| mlp | med | 360986.000 | 0.176 | 0.011 |
| mlp | large | 1377306.000 | 0.310 | 0.023 |
| transformer | small | 112794.000 | 1.132 | 0.090 |
| transformer | med | 620442.000 | 1.865 | 0.269 |
| transformer | large | 1817882.000 | 3.372 | 0.752 |
