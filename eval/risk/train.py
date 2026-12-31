"""Splits a data set, trains the Isolation Forest on normal requests, and finds the threshold for an amount
of review work. Needs requirements-ml.txt, but only for fit()."""
from array import array
from datetime import timedelta
from math import inf, log
from eval.risk.generate import WEEKS_BEFORE_ATTACKS

TREES, SAMPLES = 100, 256
TOLERANCE = 0.005       # half a point of review work

def parts(devices) -> tuple[list, list, list]:
    """Devices for training, for the threshold, and for the test. The stolen ones are the last ten."""
    names = [*devices]
    return names[:40], names[40:50], names[50:]

def late(data, at) -> bool:
    """Weeks 5 to 8: threshold and test. Training uses weeks 1 to 4."""
    return at >= data.start + timedelta(weeks=WEEKS_BEFORE_ATTACKS)

def training_rows(data, rows) -> list:
    """rows: the signals of data.events. Leaves out attacks and requests without a score."""
    train = set(parts(data.devices)[0])
    return [r for e, r in zip(data.events, rows)
            if r is not None and e.device in train and not late(data, e.at) and not e.is_attack]

def numbers(row) -> list:
    """A forest needs a number everywhere. Empty means nothing unusual is known, so 0."""
    return [0 if v is None else v for v in row]

def usual_depth(n) -> float:
    """The average depth at which a random tree separates one of n rows."""
    return 0.0 if n < 2 else 1.0 if n == 2 else 2 * (log(n - 1) + 0.5772156649015329) - 2 * (n - 1) / n

class Forest:
    """The trained trees in plain Python. Gives the same numbers as scikit-learn, but fast for a single row."""
    def __init__(self, model):
        self.model, self.known = model, {}      # most rows are the same for every compared method
        self.scale = len(model.estimators_) * usual_depth(model.max_samples_)
        self.trees = []
        for e in model.estimators_:
            t = e.tree_
            left, right, count = t.children_left.tolist(), t.children_right.tolist(), t.n_node_samples.tolist()
            depth = [0] * len(left)
            for i, (a, b) in enumerate(zip(left, right)):       # a parent always comes before its children
                if a >= 0: depth[a] = depth[b] = depth[i] + 1
            self.trees.append((left, right, t.feature.tolist(), t.threshold.tolist(),
                               [d + usual_depth(n) for d, n in zip(depth, count)]))

    def risks(self, rows) -> list[float]:
        """The same as risk() for each row, but fast for many. The only place where scikit-learn's sign is turned."""
        return (-self.model.score_samples([numbers(r) for r in rows])).tolist()

    def risk(self, row) -> float:
        """From 0 to 1. Higher is more unusual."""
        if row in self.known: return self.known[row]
        x, total = array("f", numbers(row)), 0.0        # scikit-learn compares 32-bit numbers
        for left, right, feature, cut, depth in self.trees:
            i = 0
            while left[i] >= 0:
                i = left[i] if x[feature[i]] <= cut[i] else right[i]
            total += depth[i]
        self.known[row] = 2 ** (-total / self.scale)
        return self.known[row]

def fit(rows, random_state) -> Forest:
    from sklearn.ensemble import IsolationForest
    model = IsolationForest(n_estimators=TREES, max_samples=min(SAMPLES, len(rows)), random_state=random_state)
    return Forest(model.fit([numbers(r) for r in rows]))

def work(scores, marks, cut) -> float:
    """Share of requests that need an answer. One that is marked and also has a high score counts once."""
    return sum(m or (s is not None and s > cut) for s, m in zip(scores, marks)) / len(marks)

def threshold(scores, marks, target) -> float:
    """A score above the result is held. scores: None where there is no score.
    marks: True if the request needs a reviewer anyway, for example because of the daily limit."""
    alone = work(scores, marks, inf)
    if alone > target + TOLERANCE:
        raise ValueError(f"the limit alone already needs {alone:.1%} review work, more than {target:.0%}")
    free = sorted((s for s, m in zip(scores, marks) if s is not None and not m), reverse=True)
    cuts = [inf] + [(a + b) / 2 for a, b in zip(free, free[1:]) if a != b]
    if free: cuts.append(free[-1] - 1)
    held, best, best_gap = 0, inf, abs(alone - target)
    for cut in cuts[1:]:
        while held < len(free) and free[held] > cut: held += 1
        gap = abs(alone + held / len(marks) - target)
        if gap < best_gap: best, best_gap = cut, gap
    if best_gap > TOLERANCE:
        raise ValueError(f"no threshold gives {target:.0%} review work, the closest is {best_gap:.1%} away")
    return best

def mix(two, three, target) -> float:
    """The share of devices with a limit of 2 instead of 3. two, three: review work of each limit alone."""
    share = (target - three) / (two - three) if two > three else -1
    if not 0 <= share <= 1:
        raise ValueError(f"no mix of limits 2 and 3 gives {target:.0%} review work, only {three:.1%} to {two:.1%}")
    return share
