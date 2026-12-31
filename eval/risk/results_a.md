# Plain rules and the risk model on set A

Mean of 10 seeds. Made with `python -m eval.risk.compare`.
This is the first test on set A, the set that the model was made with. **It does not decide.** Set B does.

## 10% review work, requests wait before the queue

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Today | 98% | 84% | 85% | 97% | 0.8% | 1.2% | 0% | 9.9 | 10 |
| Limit 2 | 79% | 79% | 88% | 86% | 11.4% | 10.3% | 11% | 7.6 | 10 |
| Limit 3 | 87% | 84% | 87% | 94% | 4.2% | 4.6% | 6% | 8.7 | 10 |
| Limit 4 | 94% | 84% | 86% | 96% | 1.9% | 2.9% | 4% | 9.6 | 10 |
| Plain: mix of 2 and 3 | 81% | 81% | 88% | 89% | 9.1% | 8.7% | 10% | 7.9 | 9 |
| Plain: limit 3 + vs_usual | 81% | 80% | 88% | 89% | 8.9% | 9.1% | 9% | 8.0 | 10 |
| Limit 3 + random marks | 74% | 80% | 89% | 85% | 9.1% | 8.1% | 8% | 6.5 | 10 |
| Limit 3 + forest | 45% | 83% | 91% | 87% | 9.3% | 15.6% | 29% | 4.4 | 10 |
| Forest alone | 41% | 83% | 91% | 87% | 9.9% | 16.4% | 31% | 3.9 | 10 |

## The same, requests wait in the queue

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Limit 3 | 87% | 84% | 87% | 94% | 4.2% | 4.6% | 6% | 8.7 | 10 |
| Plain: mix of 2 and 3 | 81% | 82% | 88% | 89% | 9.1% | 8.7% | 10% | 7.9 | 9 |
| Plain: limit 3 + vs_usual | 82% | 81% | 88% | 89% | 8.9% | 9.1% | 9% | 8.0 | 10 |
| Limit 3 + random marks | 76% | 82% | 89% | 89% | 9.1% | 8.6% | 9% | 6.5 | 10 |
| Limit 3 + forest | 48% | 84% | 91% | 89% | 9.3% | 15.6% | 29% | 4.4 | 10 |
| Forest alone | 44% | 84% | 91% | 88% | 9.9% | 16.3% | 31% | 3.9 | 10 |

## 8% review work

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Plain: mix of 2 and 3 | 83% | 82% | 88% | 90% | 7.8% | 7.2% | 9% | 8.1 | 10 |
| Plain: limit 3 + vs_usual | 84% | 81% | 87% | 91% | 6.9% | 7.4% | 8% | 8.3 | 10 |
| Limit 3 + random marks | 76% | 83% | 89% | 87% | 7.8% | 6.9% | 7% | 6.9 | 10 |
| Limit 3 + forest | 58% | 83% | 90% | 90% | 7.3% | 12.0% | 21% | 5.6 | 10 |
| Forest alone | 50% | 84% | 91% | 90% | 7.6% | 13.8% | 27% | 4.9 | 10 |

## 15% review work

| Method | thief: with effect | attack: honest at once | attack: honest after review | normal: at once | normal: review work | attack: review work | thief: held | thief: before first hold | seeds |
|---|---|---|---|---|---|---|---|---|---|
| Plain: limit 3 + vs_usual | 73% | 77% | 88% | 84% | 13.4% | 13.3% | 12% | 7.1 | 10 |
| Limit 3 + random marks | 62% | 75% | 90% | 79% | 13.1% | 12.2% | 11% | 5.0 | 10 |
| Limit 3 + forest | 27% | 80% | 92% | 81% | 15.1% | 21.0% | 37% | 2.5 | 10 |
| Forest alone | 26% | 79% | 92% | 80% | 15.5% | 21.2% | 38% | 2.4 | 10 |

## Limit 3 + forest, minus the other method

Mean and 95% bootstrap interval over the seeds, in points. Before the queue. For the thief, below zero is better.

| Review work | Other method | Thief's requests with effect | Attack: honest at once | Normal day: at once | Review work itself |
|---|---|---|---|---|---|
| 8% | Plain: mix of 2 and 3 | -24.5 (-35.6 to -14.7) | +1.0 (-0.1 to +2.1) | -0.1 (-1.2 to +1.2) | -0.5 (-1.7 to +0.5) |
| 8% | Plain: limit 3 + vs_usual | -25.8 (-36.3 to -16.1) | +1.7 (+0.0 to +3.5) | -0.9 (-2.1 to +0.5) | +0.4 (-0.8 to +1.3) |
| 8% | Limit 3 + random marks | -18.1 (-27.2 to -9.2) | +0.7 (-1.0 to +2.5) | +2.7 (+1.3 to +4.4) | -0.6 (-1.2 to +0.0) |
| 8% | Forest alone | +8.2 (+2.1 to +14.8) | -0.9 (-1.8 to -0.1) | +0.5 (-0.5 to +1.4) | -0.3 (-1.1 to +0.5) |
| 10% | Plain: mix of 2 and 3 | -33.3 (-37.4 to -29.6) | +2.6 (+1.1 to +4.3) | -0.9 (-2.4 to +0.5) | -0.0 (-1.4 to +1.3) |
| 10% | Plain: limit 3 + vs_usual | -36.0 (-44.4 to -28.2) | +2.9 (+0.9 to +4.8) | -1.4 (-3.0 to +0.6) | +0.4 (-1.1 to +1.7) |
| 10% | Limit 3 + random marks | -29.0 (-34.7 to -22.9) | +2.9 (+0.6 to +5.3) | +2.2 (+0.6 to +3.9) | +0.2 (-0.6 to +1.0) |
| 10% | Forest alone | +3.6 (+0.9 to +6.3) | -0.2 (-0.9 to +0.5) | +0.6 (-0.1 to +1.6) | -0.6 (-1.4 to +0.1) |
| 15% | Plain: limit 3 + vs_usual | -46.0 (-51.3 to -40.9) | +3.2 (+1.6 to +5.0) | -3.0 (-6.1 to -0.3) | +1.7 (-0.5 to +4.2) |
| 15% | Limit 3 + random marks | -34.7 (-40.6 to -29.3) | +5.2 (+3.2 to +6.8) | +2.1 (-0.8 to +4.8) | +2.1 (+0.1 to +4.1) |
| 15% | Forest alone | +0.9 (+0.3 to +1.7) | +0.3 (-0.2 to +0.8) | +0.5 (-0.1 to +1.2) | -0.3 (-0.8 to +0.1) |
