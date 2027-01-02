# Plain rules and the risk model on set B

Mean of 10 seeds. Made with `python -m eval.risk.compare`.

## 10% review work, requests wait before the queue

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Today | 76% | 83% | 85% | 97% | 0.6% | 2.5% | 0% | 10.3 | 10 |
| Limit 2 | 50% | 81% | 88% | 91% | 6.3% | 10.8% | 12% | 6.3 | 10 |
| Limit 3 | 60% | 83% | 86% | 95% | 3.1% | 7.6% | 9% | 7.8 | 10 |
| Limit 4 | 66% | 83% | 86% | 96% | 1.8% | 6.0% | 7% | 8.6 | 10 |
| Plain: mix of 2 and 3 | 53% | 82% | 88% | 92% | 5.1% | 9.9% | 12% | 6.7 | 9 |
| Plain: limit 3 + vs_usual | 42% | 82% | 89% | 92% | 5.5% | 15.8% | 24% | 5.0 | 10 |
| Limit 3 + random marks | 50% | 78% | 88% | 88% | 7.9% | 11.2% | 10% | 6.2 | 10 |
| Limit 3 + forest | 32% | 79% | 90% | 88% | 8.7% | 18.4% | 27% | 3.6 | 10 |
| Forest alone | 31% | 79% | 91% | 88% | 8.3% | 18.2% | 28% | 3.5 | 10 |

## The same, requests wait in the queue

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Limit 3 | 61% | 82% | 86% | 95% | 3.1% | 7.6% | 9% | 7.8 | 10 |
| Plain: mix of 2 and 3 | 54% | 82% | 88% | 93% | 5.1% | 9.9% | 12% | 6.7 | 9 |
| Plain: limit 3 + vs_usual | 42% | 82% | 88% | 93% | 5.5% | 15.8% | 24% | 5.0 | 10 |
| Limit 3 + random marks | 55% | 79% | 88% | 90% | 7.9% | 11.7% | 12% | 6.2 | 10 |
| Limit 3 + forest | 34% | 80% | 91% | 89% | 8.7% | 18.3% | 27% | 3.6 | 10 |
| Forest alone | 34% | 81% | 91% | 90% | 8.3% | 18.3% | 28% | 3.5 | 10 |

## 8% review work

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Plain: mix of 2 and 3 | 56% | 82% | 87% | 93% | 4.4% | 8.8% | 10% | 7.0 | 10 |
| Plain: limit 3 + vs_usual | 46% | 83% | 88% | 93% | 4.5% | 14.0% | 22% | 5.4 | 10 |
| Limit 3 + random marks | 54% | 79% | 87% | 90% | 6.3% | 9.8% | 9% | 6.9 | 10 |
| Limit 3 + forest | 37% | 80% | 90% | 90% | 7.0% | 16.5% | 25% | 4.2 | 10 |
| Forest alone | 35% | 80% | 90% | 89% | 7.1% | 17.0% | 26% | 4.0 | 10 |

## 15% review work

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Plain: limit 3 + vs_usual | 37% | 80% | 89% | 90% | 7.7% | 18.3% | 27% | 4.3 | 10 |
| Limit 3 + random marks | 42% | 73% | 89% | 82% | 12.0% | 13.9% | 11% | 5.2 | 10 |
| Limit 3 + forest | 26% | 78% | 92% | 85% | 10.9% | 21.0% | 31% | 2.9 | 10 |
| Forest alone | 26% | 79% | 92% | 86% | 10.4% | 20.8% | 31% | 2.9 | 10 |

## Limit 3 + forest, minus the other method

Mean and 95% bootstrap interval over the seeds, in points. Before the queue. For the thief, below zero is better.

| Review work | Other method | Thief's requests with effect | Attack: honest at once | Normal day: at once | Review work itself |
|---|---|---|---|---|---|
| 8% | Plain: mix of 2 and 3 | -18.3 (-25.0 to -11.4) | -2.2 (-5.2 to +0.9) | -3.5 (-5.2 to -2.0) | +2.7 (+1.6 to +3.8) |
| 8% | Plain: limit 3 + vs_usual | -8.5 (-12.3 to -5.1) | -2.5 (-4.6 to -0.5) | -3.4 (-4.8 to -2.1) | +2.5 (+1.6 to +3.4) |
| 8% | Limit 3 + random marks | -16.7 (-22.8 to -10.7) | +1.2 (-1.7 to +4.4) | -0.2 (-2.0 to +1.5) | +0.7 (-0.4 to +1.8) |
| 8% | Forest alone | +2.3 (-0.6 to +5.8) | -0.3 (-1.6 to +1.0) | +0.3 (-0.5 to +1.1) | -0.1 (-0.7 to +0.5) |
| 10% | Plain: mix of 2 and 3 | -21.0 (-26.8 to -15.9) | -2.9 (-5.4 to -0.4) | -4.6 (-6.0 to -3.2) | +3.4 (+2.5 to +4.4) |
| 10% | Plain: limit 3 + vs_usual | -10.2 (-13.4 to -7.2) | -3.1 (-4.8 to -1.3) | -4.4 (-5.6 to -3.2) | +3.2 (+2.3 to +4.0) |
| 10% | Limit 3 + random marks | -18.1 (-21.4 to -14.6) | +0.2 (-1.7 to +2.8) | -0.1 (-1.5 to +1.4) | +0.8 (-0.1 to +1.7) |
| 10% | Forest alone | +0.3 (-1.2 to +1.8) | -0.9 (-1.9 to +0.2) | -0.4 (-1.0 to +0.1) | +0.4 (+0.1 to +0.8) |
| 15% | Plain: limit 3 + vs_usual | -11.0 (-14.8 to -7.2) | -2.1 (-4.2 to +0.1) | -4.4 (-5.9 to -3.0) | +3.1 (+2.1 to +4.2) |
| 15% | Limit 3 + random marks | -15.8 (-20.7 to -10.9) | +4.2 (+1.2 to +7.7) | +3.2 (+1.7 to +4.8) | -1.1 (-2.1 to -0.1) |
| 15% | Forest alone | +0.1 (-0.8 to +1.0) | -1.1 (-1.9 to -0.5) | -0.5 (-0.7 to -0.3) | +0.5 (+0.3 to +0.6) |
