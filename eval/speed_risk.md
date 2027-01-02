# Speed of the risk score

- 2027-01-01, Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.41, 12 processors, Python 3.12.16
- 1000 requests, 1000 of them with a score. 51775 requests in the table, 100 trees with random cuts.
- It covers the signals from the database, the score and saving it.

| Time | Added by the score | Whole request |
|---|---|---|
| Median | 6.9 ms | 38.2 ms |
| 95 of 100 are faster than | 10.3 ms | 52.0 ms |
| 99 of 100 are faster than | 13.6 ms | 66.3 ms |

Target M9, less than 5 ms for 95 of 100: **NOT met**.
