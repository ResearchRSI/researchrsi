"""Numerical checks of gs/stats.py against scipy (skipped when numpy or scipy is missing).

Run: python3 -m unittest tests.test_stats_numeric, or python3 tests/test_stats_numeric.py
"""
import math
import os
import random
import sys
import unittest

try:
    import numpy as np
    from scipy import stats as S
except ImportError:  # the checks need both; the plugin itself needs neither
    np = S = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from gs import stats as st  # noqa: E402

TALLY, FAILED = [0], []


def close(a, b, tol, name):
    if a is not None and b is not None and abs(a - b) <= tol * max(1.0, abs(b)):
        TALLY[0] += 1
    else:
        FAILED.append(f"{name}: {a} vs {b}")


def numeric_checks():
    rng = random.Random(1)
    for trial in range(40):
        na, nb = rng.randint(2, 12), rng.randint(2, 12)
        a = [rng.gauss(80, rng.uniform(0.1, 3)) for _ in range(na)]
        b = [rng.gauss(80.5, rng.uniform(0.1, 3)) for _ in range(nb)]
        for level in (0.9, 0.95):
            d, lo, hi, p, se, df = st.welch(a, b, level)
            r = S.ttest_ind(a, b, equal_var=False)
            ci = r.confidence_interval(level)
            close(p, r.pvalue, 1e-9, "welch p")
            close(lo, ci.low, 1e-7, "welch lo")
            close(hi, ci.high, 1e-7, "welch hi")
            d, lo, hi, p, se, df = st.welch(a, b, level, pooled=True)
            r = S.ttest_ind(a, b, equal_var=True)
            ci = r.confidence_interval(level)
            close(p, r.pvalue, 1e-9, "student p")
            close(lo, ci.low, 1e-7, "student lo")
        d, lo, hi, p, se, df = st.one_sample(a, 80.2, 0.95)
        r = S.ttest_1samp(a, 80.2)
        ci = r.confidence_interval(0.95)
        close(p, r.pvalue, 1e-9, "one-sample p")
        close(lo, ci.low - 80.2, 1e-7, "one-sample lo")
        close(st.hedges_g(a, b), None if False else (np.mean(a) - np.mean(b)) / math.sqrt(
            ((na - 1) * np.var(a, ddof=1) + (nb - 1) * np.var(b, ddof=1)) / (na + nb - 2)) * (1 - 3 / (4 * (na + nb) - 9)),
            1e-9, "hedges g")
        if math.comb(na + nb, na) <= 20000:
            p, how = st.permutation_p(a, b)
            if na == nb:  # symmetric null: scipy's doubled one-sided p equals the |statistic| definition used here
                r = S.permutation_test((a, b), lambda x, y: np.mean(x) - np.mean(y), permutation_type="independent",
                                       n_resamples=10 ** 7)
                close(p, r.pvalue, 1e-9, "permutation exact")
            import itertools as it
            pool = np.array(a + b)
            obs = abs(np.mean(a) - np.mean(b))
            hits = tot = 0
            for idx in it.combinations(range(na + nb), na):
                mask = np.zeros(na + nb, bool)
                mask[list(idx)] = True
                hits += abs(pool[mask].mean() - pool[~mask].mean()) >= obs - 1e-12
                tot += 1
            close(p, hits / tot, 1e-9, "permutation exact, brute force")
        n = rng.randint(3, 14)
        dd = [round(rng.gauss(0.3, 1), rng.choice((1, 6))) for _ in range(n)]
        p, how = st.sign_flip_p(dd)
        r = S.permutation_test((dd,), lambda x: np.mean(x), permutation_type="samples", n_resamples=10 ** 7)
        close(p, r.pvalue, 1e-9, "sign flip exact")
        nz = [x for x in dd if x != 0]
        if nz:
            p, used, how = st.wilcoxon_p(dd)
            ties = len(set(abs(x) for x in nz)) < len(nz)
            r = S.wilcoxon(nz, mode="exact" if not ties else "auto", zero_method="wilcox")
            if not ties:
                close(p, r.pvalue, 1e-9, "wilcoxon exact")
            else:  # scipy has no exact method with ties: compare with brute force over sign assignments
                import itertools
                ranks = S.rankdata([abs(x) for x in nz])
                obs = min(sum(r_ for r_, x in zip(ranks, nz) if x > 0), sum(r_ for r_, x in zip(ranks, nz) if x < 0))
                cnt = sum(1 for s in itertools.product((0, 1), repeat=len(nz))
                          if min(sum(r_ for r_, k in zip(ranks, s) if k), sum(r_ for r_, k in zip(ranks, s) if not k))
                          <= obs + 1e-9)
                close(p, min(1.0, cnt / 2 ** len(nz)), 1e-9, "wilcoxon exact with ties")
        k, n = rng.randint(0, 30), 30
        close(st.binom_two_sided(k, n), S.binomtest(k, n, 0.5).pvalue, 1e-9, "binomial")
        df = rng.choice((1, 2, 3.7, 9, 30, 200))
        q = rng.uniform(0.001, 0.999)
        close(st.t_ppf(q, df), S.t.ppf(q, df), 1e-6, "t ppf")
        close(st.norm_ppf(q), S.norm.ppf(q), 1e-8, "norm ppf")
        se = rng.uniform(0.05, 2)
        dfi = rng.choice((2, 4, 8, 18, 60))
        det = st.detectable(se, dfi, 0.05, 0.8)
        crit = S.t.ppf(0.975, dfi)
        pw = S.nct.sf(crit, dfi, det / se) + S.nct.cdf(-crit, dfi, det / se)
        close(pw, 0.8, 2e-3, "detectable power")
    ps = [0.01, 0.04, 0.03, None, 0.2]
    close(sum(x for x in st.holm(ps) if x is not None), sum(S.false_discovery_control([0.5]) * 0) + sum(
        [0.04, 0.09, 0.09, 0.2]), 1e-12, "holm")
    lo, hi = st.wilson(0.871, 10000)
    r = S.binomtest(8710, 10000).proportion_ci(0.95, method="wilson")
    close(lo, r.low, 1e-9, "wilson lo")
    close(hi, r.high, 1e-9, "wilson hi")
    # BCa against scipy's, same idea, different random draws: agree to Monte Carlo error
    x = [rng.gauss(0.4, 1) for _ in range(25)]
    lo, hi = st.boot_one_sample(x, 0.95, 0)
    r = S.bootstrap((x,), np.mean, confidence_level=0.95, method="BCa", n_resamples=20000, random_state=0)
    close(lo, r.confidence_interval.low, 0.03, "bca lo")
    close(hi, r.confidence_interval.high, 0.03, "bca hi")


@unittest.skipIf(S is None, "numpy and scipy are not installed")
class Numeric(unittest.TestCase):
    def test_against_scipy(self):
        numeric_checks()
        self.assertEqual(FAILED, [], "\n".join(FAILED[:20]))
        self.assertGreater(TALLY[0], 100)


if __name__ == "__main__":
    unittest.main()
