"""
R-6 extra analysis. Run inside C:\\AIDevV3 :   py r6_extra_analysis.py
Reads (never changes) : scan_results.csv, scan_findings.csv, tier2_flags.csv,
                        flagged_human_prs.csv, checkov_flags.csv
Writes only           : r6_extra_output.txt
"""
import math
import numpy as np
import pandas as pd

OUT = []


def log(s=""):
    print(s)
    OUT.append(str(s))


# ---------------------------------------------------------------- loading
sr = pd.read_csv("scan_results.csv")
sf = pd.read_csv("scan_findings.csv")
t2 = pd.read_csv("tier2_flags.csv")
fh = pd.read_csv("flagged_human_prs.csv")
ck = pd.read_csv("checkov_flags.csv")

d = sr[sr["status"] == "ok"].copy()
for c in ["added", "removed", "high_added", "medium_added", "lines_changed",
          "files_scanned", "delta_actionlint", "score"]:
    d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
d = d.merge(ck[["pr_id", "checkov_added"]], on="pr_id", how="left")
d["checkov_added"] = d["checkov_added"].fillna(0)
d["is_agent"] = (d["group"] == "agent").astype(int)

t2set = set(t2.loc[t2["tier2"] == 1, "pr_id"])
humbad = set(fh["pr_id"])
excl = ((d["is_agent"] == 1) & d["pr_id"].isin(t2set)) | \
       ((d["is_agent"] == 0) & d["pr_id"].isin(humbad))
d_scanned = d.copy()
d = d[~excl].copy()

# outcomes ------------------------------------------------------------
d["m1"] = ((d["medium_added"] + d["high_added"]) > 0).astype(int)
d["y"] = (d["high_added"] > 0).astype(int)

sf["sev"] = sf["severity"].astype(str).str.lower()
sf["side"] = sf["side"].astype(str).str.lower()
sf["n"] = pd.to_numeric(sf["n"], errors="coerce").fillna(1)
added = sf[sf["side"] == "added"]
mh_added = added[added["sev"].isin(["medium", "high"])]
high_added = added[added["sev"] == "high"]

d["m1_nounp"] = d["pr_id"].isin(set(mh_added.loc[mh_added["rule"] != "unpinned-uses", "pr_id"])).astype(int)
d["y_nounp"] = d["pr_id"].isin(set(high_added.loc[high_added["rule"] != "unpinned-uses", "pr_id"])).astype(int)

# step-name-free version: match added vs removed by (file, rule, job, severity)
key = ["pr_id", "file", "rule", "job", "severity"]
ad = sf[sf["side"] == "added"].groupby(key, dropna=False)["n"].sum()
rm = sf[sf["side"] == "removed"].groupby(key, dropna=False)["n"].sum()
net = ad.sub(rm, fill_value=0)
net = net[net > 0].reset_index()
net["sev"] = net["severity"].astype(str).str.lower()
d["m1_nostep"] = d["pr_id"].isin(set(net.loc[net["sev"].isin(["medium", "high"]), "pr_id"])).astype(int)

# matched pool: same repo and same quarter, both groups present
cell = d.groupby(["repo", "quarter"])["is_agent"].agg(["min", "max"])
good = cell[(cell["min"] == 0) & (cell["max"] == 1)].index
d["cell"] = list(zip(d["repo"], d["quarter"]))
matched = d[d["cell"].isin(set(good))].copy()

log("R-6 EXTRA ANALYSIS")
log("=" * 70)
log("SELF-CHECK (compare with the paper; tell me if a number differs)")
log("  PRs scanned ok          : %d (agent %d, human %d)  [paper: 1096 agent, 242 human]" % (
    len(d_scanned), d_scanned.is_agent.sum(), (1 - d_scanned.is_agent).sum()))
log("  after exclusions        : %d (agent %d, human %d)  [paper: 994 agent, 191 human]" % (
    len(d), d.is_agent.sum(), (1 - d.is_agent).sum()))
log("  matched pool            : agent %d, human %d       [paper: 161 / 95]" % (
    matched.is_agent.sum(), (1 - matched.is_agent).sum()))
log("  label y (high added)    : %d positives             [paper: 222]" % d.y.sum())
log("  M1 in matched pool      : agent %.1f%%, human %.1f%% [paper: 21.1%% / 22.1%%]" % (
    100 * matched[matched.is_agent == 1].m1.mean(), 100 * matched[matched.is_agent == 0].m1.mean()))
log("  repositories (all/matched): %d / %d ; most PRs from one repo: %d" % (
    d.repo.nunique(), matched.repo.nunique(), d.repo.value_counts().max()))
log("")


# ---------------------------------------------------------------- statistics
def counts(df, col):
    a = df[df.is_agent == 1][col]
    h = df[df.is_agent == 0][col]
    return int(a.sum()), int(len(a) - a.sum()), int(h.sum()), int(len(h) - h.sum())


def woolf(a, b, c, dd):
    if min(a, b, c, dd) == 0:
        a, b, c, dd = a + .5, b + .5, c + .5, dd + .5
    o = a * dd / (b * c)
    se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / dd)
    return o, o * math.exp(-1.96 * se), o * math.exp(1.96 * se)


def mantel_haenszel(df, col, strata_cols):
    R = S = sPR = sPSQR = sQS = 0.0
    for _, g in df.groupby(strata_cols):
        a = ((g.is_agent == 1) & (g[col] == 1)).sum()
        b = ((g.is_agent == 1) & (g[col] == 0)).sum()
        c = ((g.is_agent == 0) & (g[col] == 1)).sum()
        dd = ((g.is_agent == 0) & (g[col] == 0)).sum()
        n = a + b + c + dd
        if n == 0:
            continue
        Ri, Si = a * dd / n, b * c / n
        P, Q = (a + dd) / n, (b + c) / n
        R += Ri
        S += Si
        sPR += P * Ri
        sPSQR += P * Si + Q * Ri
        sQS += Q * Si
    if R == 0 or S == 0:
        return float("nan"), float("nan"), float("nan")
    o = R / S
    var = sPR / (2 * R * R) + sPSQR / (2 * R * S) + sQS / (2 * S * S)
    se = math.sqrt(var)
    return o, o * math.exp(-1.96 * se), o * math.exp(1.96 * se)


def repo_bootstrap(df, col, B=2000, seed=1):
    t = pd.DataFrame({
        "repo": df["repo"],
        "a1": ((df.is_agent == 1) & (df[col] == 1)).astype(int),
        "a0": ((df.is_agent == 1) & (df[col] == 0)).astype(int),
        "h1": ((df.is_agent == 0) & (df[col] == 1)).astype(int),
        "h0": ((df.is_agent == 0) & (df[col] == 0)).astype(int)})
    m = t.groupby("repo")[["a1", "a0", "h1", "h0"]].sum().values
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(B):
        s = m[rng.integers(0, len(m), len(m))].sum(axis=0) + 0.5
        vals.append(s[0] * s[3] / (s[1] * s[2]))
    return np.percentile(vals, [2.5, 97.5])


def cluster_robust(df, col):
    try:
        import statsmodels.api as sm
    except Exception:
        return None
    try:
        X = sm.add_constant(df["is_agent"].astype(float))
        codes = pd.factorize(df["repo"])[0]
        res = sm.GLM(df[col].astype(float), X, family=sm.families.Binomial()).fit(
            cov_type="cluster", cov_kwds={"groups": codes})
        b, se = res.params["is_agent"], res.bse["is_agent"]
        return math.exp(b), math.exp(b - 1.96 * se), math.exp(b + 1.96 * se)
    except Exception:
        return None


def fisher_p(a, b, c, dd):
    try:
        from scipy.stats import fisher_exact
        return fisher_exact([[a, b], [c, dd]])[1]
    except Exception:
        return float("nan")


def report(name, df, col):
    a, b, c, dd = counts(df, col)
    o, lo, hi = woolf(a, b, c, dd)
    log("%s" % name)
    log("  agent %d/%d (%.1f%%)  human %d/%d (%.1f%%)   repos: %d" % (
        a, a + b, 100 * a / max(a + b, 1), c, c + dd, 100 * c / max(c + dd, 1), df.repo.nunique()))
    log("  plain OR (Woolf, as in paper) : %.2f (%.2f-%.2f)   Fisher p=%.3f" % (o, lo, hi, fisher_p(a, b, c, dd)))
    o, lo, hi = mantel_haenszel(df, col, ["repo", "quarter"])
    log("  Mantel-Haenszel, repo x quarter: %.2f (%.2f-%.2f)" % (o, lo, hi))
    o, lo, hi = mantel_haenszel(df, col, ["repo"])
    log("  Mantel-Haenszel, repo          : %.2f (%.2f-%.2f)" % (o, lo, hi))
    lo, hi = repo_bootstrap(df, col)
    log("  repository bootstrap 95%% CI    : %.2f-%.2f" % (lo, hi))
    cr = cluster_robust(df, col)
    if cr:
        log("  cluster-robust logistic (repo) : %.2f (%.2f-%.2f)" % cr)
    log("")


log("PART 1: CLUSTERED ODDS RATIOS (agents vs humans; OR < 1 = agents add fewer)")
log("-" * 70)
report("Primary: matched pool, M1 (medium/high added)", matched, "m1")
report("D: matched pool, M1 ignoring unpinned-uses", matched, "m1_nounp")
report("Matched pool, M1 ignoring step names (net by file/rule/job/severity)", matched, "m1_nostep")
report("B: all analysed PRs, M1", d, "m1")
report("D2: all analysed PRs, M1 ignoring unpinned-uses", d, "m1_nounp")
report("All analysed PRs, M1 ignoring step names", d, "m1_nostep")

# step rename check
log("PART 2: STEP-RENAME CHECK")
log("-" * 70)
n1 = int(d.m1.sum())
n2 = int(d.m1_nostep.sum())
log("  PRs with M1 (paper method)          : %d" % n1)
log("  PRs with M1 when step names ignored : %d" % n2)
log("  PRs whose M1 could be a step rename : %d (%.1f%%)" % (n1 - n2, 100 * (n1 - n2) / max(n1, 1)))
for g, nm in [(1, "agent"), (0, "human")]:
    x = d[d.is_agent == g]
    log("    %-6s paper %.1f%% -> ignoring step names %.1f%%" % (nm, 100 * x.m1.mean(), 100 * x.m1_nostep.mean()))
log("")


# ---------------------------------------------------------------- baselines
def prf(y, p):
    y = np.asarray(y)
    p = np.asarray(p).astype(int)
    tp = int(((y == 1) & (p == 1)).sum())
    fp = int(((y == 0) & (p == 1)).sum())
    fn = int(((y == 1) & (p == 0)).sum())
    pr = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
    return pr, rc, f


HAVE_SK = True
try:
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import cross_val_predict, StratifiedKFold
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
except Exception:
    HAVE_SK = False


def feats(df):
    return np.column_stack([np.log1p(df["lines_changed"].values), df["files_scanned"].values,
                            df["is_agent"].values, df["delta_actionlint"].values,
                            (df["checkov_added"].values > 0).astype(int)])


def ml_pred(Xtr, ytr, Xte, kind, seed=0):
    if ytr.sum() < 5 or (len(ytr) - ytr.sum()) < 5:
        return np.zeros(len(Xte), int)
    if kind == "logreg":
        mdl = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=1000))
    else:
        mdl = RandomForestClassifier(n_estimators=150, min_samples_leaf=3,
                                     class_weight="balanced", random_state=seed)
    cv = StratifiedKFold(5, shuffle=True, random_state=seed)
    oof = cross_val_predict(mdl, Xtr, ytr, cv=cv, method="predict_proba")[:, 1]
    bt, bf = 0.5, -1
    for t in np.linspace(0.05, 0.95, 19):
        f = prf(ytr, oof >= t)[2]
        if f > bf:
            bf, bt = f, t
    mdl.fit(Xtr, ytr)
    return (mdl.predict_proba(Xte)[:, 1] >= bt).astype(int)


def all_methods(tr, te, ycol, seed=0):
    out = {}
    out["B1 warn on every PR"] = np.ones(len(te), int)
    out["B2 warn on agent PRs"] = te["is_agent"].values.astype(int)
    out["Checkov (failed check added)"] = (te["checkov_added"].values > 0).astype(int)
    out["actionlint (errors increase)"] = (te["delta_actionlint"].values > 0).astype(int)
    out["Checkov or actionlint"] = out["Checkov (failed check added)"] | out["actionlint (errors increase)"]
    if HAVE_SK:
        Xtr, Xte, ytr = feats(tr), feats(te), tr[ycol].values
        out["ML: logistic regression"] = ml_pred(Xtr, ytr, Xte, "logreg", seed)
        out["ML: random forest"] = ml_pred(Xtr, ytr, Xte, "rf", seed)
    return out


def show_split(title, tr, te, ycol):
    log(title)
    log("  test PRs %d, positives %d, train PRs %d" % (len(te), te[ycol].sum(), len(tr)))
    preds = all_methods(tr, te, ycol)
    y = te[ycol].values
    rng = np.random.default_rng(7)
    log("  %-32s %6s %6s %6s %8s   F1 95%% CI (PR bootstrap)" % ("method", "prec", "recall", "F1", "flagged"))
    for name, p in preds.items():
        pr, rc, f = prf(y, p)
        bs = []
        for _ in range(1000):
            i = rng.integers(0, len(y), len(y))
            bs.append(prf(y[i], p[i])[2])
        lo, hi = np.percentile(bs, [2.5, 97.5])
        log("  %-32s %6.2f %6.2f %6.2f %7.1f%%   %.2f-%.2f" % (name, pr, rc, f, 100 * np.mean(p), lo, hi))
    log("")


log("PART 3: BASELINES ON THE SAME CHRONOLOGICAL SPLIT AS THE CHECKLIST")
log("-" * 70)
if not HAVE_SK:
    log("  scikit-learn is not installed, so the two ML rows are skipped.")
log("  Checklist reference from the paper (not recomputed here): chronological F1 0.67")
log("  ML features use only the size of the change, files, author type, actionlint and Checkov output,")
log("  never the zizmor result, so the label is not leaked into the features.")
log("")
ds = d.sort_values(["created_at", "pr_id"]).reset_index(drop=True)
ntest = int(0.3 * len(ds))
tr, te = ds.iloc[:len(ds) - ntest], ds.iloc[len(ds) - ntest:]
log("  [paper: 355 test PRs, 54 positives]")
show_split("A) Label: PR adds a high-severity finding", tr, te, "y")
show_split("B) Label ignoring unpinned-uses", tr, te, "y_nounp")

log("PART 4: RANDOM 70/30 SPLITS WITHIN EACH GROUP (10 different seeds, mean F1)")
log("-" * 70)
log("  The paper's own random split used one seed I cannot see, so this part is a repeated version,")
log("  not the identical split. Checklist reference from the paper: random-split F1 0.80.")
res = {}
for seed in range(10):
    rng = np.random.default_rng(seed)
    te_idx = []
    for g in (0, 1):
        idx = np.where(d["is_agent"].values == g)[0]
        rng.shuffle(idx)
        te_idx += list(idx[:int(0.3 * len(idx))])
    mask = np.zeros(len(d), bool)
    mask[te_idx] = True
    tr_, te_ = d[~mask], d[mask]
    for name, p in all_methods(tr_, te_, "y", seed).items():
        res.setdefault(name, []).append(prf(te_["y"].values, p)[2])
for name, v in res.items():
    log("  %-32s mean F1 %.2f  (sd %.2f)" % (name, np.mean(v), np.std(v)))
log("")
log("DONE. Send me r6_extra_output.txt")

with open("r6_extra_output.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT))