5000 random queues of 8 operations for each setting. Seed 2026.
Made with `python -m eval.run 5000`. This is a simulation, not a measurement of real use.

| receipts held | method | queues | decided before review (per queue) | committed in the end (per queue) | oversold queues | queues with another result than strict order | priority violations |
|---|---|---|---|---|---|---|---|
| 0% | A stop at first | 5000 | 4.36 | 4.36 | 0 | 2804 | 9400 |
| 0% | B blind | 5000 | 8.0 | 8.0 | 1983 | 3079 | 0 |
| 0% | C strict FIFO | 5000 | 8.0 | 6.57 | 0 | 0 | 0 |
| 0% | D skip held | 5000 | 7.07 | 7.07 | 0 | 1863 | 0 |
| 0% | E escrow | 5000 | 8.0 | 6.57 | 0 | 0 | 0 |
| 0% | RejoinGuard | 5000 | 8.0 | 6.57 | 0 | 0 | 0 |
| 5% | A stop at first | 5000 | 4.05 | 4.05 | 0 | 3072 | 10687 |
| 5% | B blind | 5000 | 7.85 | 7.85 | 2060 | 3319 | 454 |
| 5% | C strict FIFO | 5000 | 7.35 | 6.51 | 0 | 0 | 0 |
| 5% | D skip held | 5000 | 6.86 | 7.01 | 0 | 1842 | 17 |
| 5% | E escrow | 5000 | 7.85 | 6.48 | 0 | 167 | 266 |
| 5% | RejoinGuard | 5000 | 7.48 | 6.51 | 0 | 0 | 0 |
| 20% | A stop at first | 5000 | 2.92 | 2.92 | 0 | 3996 | 15284 |
| 20% | B blind | 5000 | 7.36 | 7.36 | 2491 | 4042 | 1894 |
| 20% | C strict FIFO | 5000 | 5.59 | 6.33 | 0 | 0 | 0 |
| 20% | D skip held | 5000 | 6.17 | 6.82 | 0 | 1853 | 50 |
| 20% | E escrow | 5000 | 7.36 | 6.17 | 0 | 725 | 1223 |
| 20% | RejoinGuard | 5000 | 6.07 | 6.33 | 0 | 0 | 0 |
| 50% | A stop at first | 5000 | 1.65 | 1.65 | 0 | 4703 | 19949 |
| 50% | B blind | 5000 | 6.42 | 6.42 | 3215 | 4723 | 4455 |
| 50% | C strict FIFO | 5000 | 3.33 | 5.98 | 0 | 0 | 0 |
| 50% | D skip held | 5000 | 4.74 | 6.45 | 0 | 1852 | 113 |
| 50% | E escrow | 5000 | 6.42 | 5.5 | 0 | 1811 | 3452 |
| 50% | RejoinGuard | 5000 | 4.19 | 5.98 | 0 | 0 | 0 |
