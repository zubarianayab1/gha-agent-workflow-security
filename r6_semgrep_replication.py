"""
Replication of the approach of reference [18] (SAST engines on agent vs human PRs) on the AIDev
workflow PRs of this study.   Run inside C:\\AIDevV3 :

    py r6_semgrep_replication.py run        (runs Semgrep on scan_files, then analyses)
    py r6_semgrep_replication.py parse      (only analyses an existing semgrep_raw.json)

Reads : scan_files\\ (before/after YAML), scan_results.csv, scan_findings.csv,
        tier2_flags.csv, flagged_human_prs.csv
Writes: semgrep_raw.json, r6_semgrep_output.txt   (changes nothing else)
"""
import sys, os, json, math, subprocess, collections
import numpy as np
import pandas as pd

MODE = sys.argv[1] if len(sys.argv) > 1 else "run"
CONFIG = sys.argv[2] if len(sys.argv) > 2 else "p/github-actions"
RAW = "semgrep_raw.json"
OUT = []


def log(s=""):
    print(s)
    OUT.append(str(s))


# ------------------------------------------------------------------ run semgrep
if MODE == "run":
    args = ["scan", "--config", CONFIG, "--json", "--metrics=off", "--quiet",
            "--timeout", "30", "--output", RAW, "scan_files"]
    r = None
    for prefix in (["semgrep"], [sys.executable, "-m", "semgrep"]):
        cmd = prefix + args
        log("Running: " + " ".join(cmd))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True)
            break
        except FileNotFoundError:
            continue
    if r is None:
        print("Semgrep could not be started. Send me the message of: py -m semgrep --version")
        sys.exit(1)
    if (not os.path.exists(RAW)) or os.path.getsize(RAW) < 50:
        print("Semgrep did not produce a usable output file (exit code %s). Last lines of its message:" % r.returncode)
        print("\n".join((r.stdout + r.stderr).strip().splitlines()[-20:]))
        sys.exit(1)

if not os.path.exists(RAW):
    print("semgrep_raw.json not found. Run: py r6_semgrep_replication.py run")
    sys.exit(1)

raw = json.load(open(RAW, encoding="utf-8"))
scanned = set(p.replace("\\", "/") for p in raw.get("paths", {}).get("scanned", []))


def split_path(p):
    p = p.replace("\\", "/")
    parts = p.split("/")
    if "scan_files" in parts:
        parts = parts[parts.index("scan_files") + 1:]
    if len(parts) < 4 or parts[1] not in ("before", "after"):
        return None
    return int(parts[0]), parts[1], "/".join(parts[2:])


cnt = collections.Counter()
meta = {}
for r in raw.get("results", []):
    sp = split_path(r["path"])
    if not sp:
        continue
    pid, side, rel = sp
    cid = r["check_id"]
    cnt[(pid, side, cid, rel)] += 1
    ex = r.get("extra", {})
    cwe = ex.get("metadata", {}).get("cwe", [])
    if isinstance(cwe, str):
        cwe = [cwe]
    meta[cid] = (ex.get("severity", "?"), cwe)

# added findings per PR  (after count minus before count per rule and file)
keys = set((k[0], k[2], k[3]) for k in cnt)
added = collections.defaultdict(list)
for pid, cid, rel in keys:
    a = cnt.get((pid, "after", cid, rel), 0)
    b = cnt.get((pid, "before", cid, rel), 0)
    if a > b:
        added[pid].append((cid, a - b))

cov = collections.defaultdict(set)
for p in scanned:
    sp = split_path(p)
    if sp:
        cov[sp[0]].add(sp[1])

# ------------------------------------------------------------------ study data
sr = pd.read_csv("scan_results.csv")
sf = pd.read_csv("scan_findings.csv")
t2 = pd.read_csv("tier2_flags.csv")
fh = pd.read_csv("flagged_human_prs.csv")
d = sr[sr["status"] == "ok"].copy()
for c in ["medium_added", "high_added", "lines_changed", "added"]:
    d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
d["is_agent"] = (d["group"] == "agent").astype(int)
excl = ((d.is_agent == 1) & d.pr_id.isin(set(t2.loc[t2.tier2 == 1, "pr_id"]))) | \
       ((d.is_agent == 0) & d.pr_id.isin(set(fh.pr_id)))
d = d[~excl].copy()
d["zz_m1"] = ((d.medium_added + d.high_added) > 0).astype(int)
d["zz_any"] = (d["added"] > 0).astype(int)

d["sg_any"] = d.pr_id.map(lambda p: int(len(added.get(p, [])) > 0))
d["sg_n"] = d.pr_id.map(lambda p: sum(n for _, n in added.get(p, [])))


def sev_flag(p, level):
    return int(any(meta.get(c, ("?", []))[0] == level for c, _ in added.get(p, [])))


d["sg_error"] = d.pr_id.map(lambda p: sev_flag(p, "ERROR"))
d["sg_warn_or_error"] = d.pr_id.map(lambda p: int(sev_flag(p, "ERROR") or sev_flag(p, "WARNING")))
d["has_cwe"] = d.pr_id.map(lambda p: int(any(len(meta.get(c, ("?", []))[1]) > 0 for c, _ in added.get(p, []))))
d["covered"] = d.pr_id.map(lambda p: int({"before", "after"} <= cov.get(p, set())) if scanned else 1)

cell = d.groupby(["repo", "quarter"])["is_agent"].agg(["min", "max"])
good = set(cell[(cell["min"] == 0) & (cell["max"] == 1)].index)
d["cell"] = list(zip(d["repo"], d["quarter"]))
matched = d[d["cell"].isin(good)].copy()


# ------------------------------------------------------------------ statistics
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


def mh(df, col, strata):
    R = S = sPR = sX = sQS = 0.0
    for _, g in df.groupby(strata):
        a = ((g.is_agent == 1) & (g[col] == 1)).sum(); b = ((g.is_agent == 1) & (g[col] == 0)).sum()
        c = ((g.is_agent == 0) & (g[col] == 1)).sum(); dd = ((g.is_agent == 0) & (g[col] == 0)).sum()
        n = a + b + c + dd
        if n == 0:
            continue
        Ri, Si, P, Q = a * dd / n, b * c / n, (a + dd) / n, (b + c) / n
        R += Ri; S += Si; sPR += P * Ri; sX += P * Si + Q * Ri; sQS += Q * Si
    if R == 0 or S == 0:
        return float("nan"), float("nan"), float("nan")
    o = R / S
    se = math.sqrt(sPR / (2 * R * R) + sX / (2 * R * S) + sQS / (2 * S * S))
    return o, o * math.exp(-1.96 * se), o * math.exp(1.96 * se)


def boot(df, col, B=2000):
    t = pd.DataFrame({"repo": df.repo, "a1": ((df.is_agent == 1) & (df[col] == 1)).astype(int),
                      "a0": ((df.is_agent == 1) & (df[col] == 0)).astype(int),
                      "h1": ((df.is_agent == 0) & (df[col] == 1)).astype(int),
                      "h0": ((df.is_agent == 0) & (df[col] == 0)).astype(int)})
    m = t.groupby("repo")[["a1", "a0", "h1", "h0"]].sum().values
    rng = np.random.default_rng(1)
    v = []
    for _ in range(B):
        s = m[rng.integers(0, len(m), len(m))].sum(axis=0) + .5
        v.append(s[0] * s[3] / (s[1] * s[2]))
    return np.percentile(v, [2.5, 97.5])


def fisher(a, b, c, dd):
    try:
        from scipy.stats import fisher_exact
        return fisher_exact([[a, b], [c, dd]])[1]
    except Exception:
        return float("nan")


def compare(name, df, col):
    if df.empty or df[col].sum() == 0:
        log("%s: no PR with this outcome (n=%d)" % (name, len(df)))
        return
    a, b, c, dd = counts(df, col)
    o, lo, hi = woolf(a, b, c, dd)
    mo, mlo, mhi = mh(df, col, ["repo"])
    blo, bhi = boot(df, col)
    log("%s" % name)
    log("  agent %d/%d (%.1f%%)  human %d/%d (%.1f%%)" % (a, a + b, 100 * a / max(a + b, 1), c, c + dd, 100 * c / max(c + dd, 1)))
    log("  plain OR %.2f (%.2f-%.2f) Fisher p=%.3f | MH(repo) %.2f (%.2f-%.2f) | repo-bootstrap %.2f-%.2f" % (
        o, lo, hi, fisher(a, b, c, dd), mo, mlo, mhi, blo, bhi))


def kappa(x, y):
    n = len(x); po = np.mean(x == y)
    pe = sum(np.mean(x == v) * np.mean(y == v) for v in (0, 1))
    return po, (po - pe) / (1 - pe) if pe < 1 else float("nan")


log("REPLICATION OF REFERENCE [18]'S APPROACH (SAST on agent vs human PRs) ON THE WORKFLOW PRs")
log("=" * 78)
log("Engine used: Semgrep, config %s (Bandit is Python-only; SonarQube and CodeQL not run)" % CONFIG)
log("Method: scan the same before/after workflow files, count findings the PR adds per rule and file.")
log("")
log("SELF-CHECK  analysed PRs %d (agent %d, human %d) | matched pool agent %d, human %d" % (
    len(d), d.is_agent.sum(), (1 - d.is_agent).sum(), matched.is_agent.sum(), (1 - matched.is_agent).sum()))
if scanned:
    log("  PRs whose before and after files were both scanned by Semgrep: %d of %d" % (d.covered.sum(), len(d)))
log("  Semgrep rules that fired: %d distinct; PRs adding at least one Semgrep finding: %d (%.1f%%)" % (
    len(set(c for v in added.values() for c, _ in v)), d.sg_any.sum(), 100 * d.sg_any.mean()))
log("")

log("PART A: AGENTS VS HUMANS UNDER SEMGREP (OR < 1 = agents add fewer)")
log("-" * 78)
for nm, df in (("matched pool", matched), ("all analysed PRs", d)):
    compare("[%s] PR adds >= 1 Semgrep finding" % nm, df, "sg_any")
    compare("[%s] PR adds >= 1 Semgrep finding of severity ERROR or WARNING" % nm, df, "sg_warn_or_error")
    compare("[%s] PR adds >= 1 finding that carries a CWE label" % nm, df, "has_cwe")
log("")
a_ = d[d.is_agent == 1]; h_ = d[d.is_agent == 0]
log("Findings added per PR (mean): agents %.2f, humans %.2f" % (a_.sg_n.mean(), h_.sg_n.mean()))
try:
    from scipy.stats import mannwhitneyu
    u = mannwhitneyu(a_.sg_n, h_.sg_n, alternative="two-sided")
    log("  Mann-Whitney U p = %.3f" % u.pvalue)
except Exception:
    pass
log("")

log("PART B: BY PR SIZE (as [18] did: small focused changes vs larger changes)")
log("-" * 78)
med = d.lines_changed.median()
log("  split at the median of changed workflow lines = %d" % med)
compare("[small, <= median] PR adds >= 1 Semgrep finding", d[d.lines_changed <= med], "sg_any")
compare("[large, > median] PR adds >= 1 Semgrep finding", d[d.lines_changed > med], "sg_any")
log("")

log("PART C: WHICH RULES AND CWEs (PRs adding the finding)")
log("-" * 78)
rule_pr = collections.Counter(); cwe_pr = collections.Counter()
ids = set(d.pr_id)
for p, lst in added.items():
    if p not in ids:
        continue
    for c in set(c for c, _ in lst):
        rule_pr[c] += 1
        for w in meta.get(c, ("?", []))[1]:
            cwe_pr[w[:60]] += 1
for c, n in rule_pr.most_common(10):
    log("  %4d PRs  %s  [%s]" % (n, c.split(".")[-1][:70], meta[c][0]))
log("  CWE labels:")
for w, n in cwe_pr.most_common(8):
    log("  %4d PRs  %s" % (n, w))
log("")

log("PART D: AGREEMENT BETWEEN SEMGREP AND ZIZMOR (same PRs)")
log("-" * 78)
for zc, nm in (("zz_any", "zizmor adds any finding"), ("zz_m1", "zizmor adds medium/high")):
    x = d[zc].values; y = d["sg_any"].values
    both = int(((x == 1) & (y == 1)).sum()); onlyz = int(((x == 1) & (y == 0)).sum())
    onlys = int(((x == 0) & (y == 1)).sum())
    po, k = kappa(x, y)
    log("  %-26s both %d | only zizmor %d | only Semgrep %d | agreement %.1f%% | kappa %.2f" % (nm, both, onlyz, onlys, 100 * po, k))
log("")
log("PART E: SEMGREP AS A PRE-MERGE WARNING ON THE SAME CHRONOLOGICAL TEST SPLIT AS THE CHECKLIST")
log("-" * 78)
d["y"] = (d.high_added > 0).astype(int)
ds = d.sort_values(["created_at", "pr_id"]).reset_index(drop=True)
ntest = int(0.3 * len(ds))
te = ds.iloc[len(ds) - ntest:]
log("  test PRs %d, positives (zizmor high-severity label) %d   [paper: 355 / 54]" % (len(te), te.y.sum()))


def prf(y, p):
    y = np.asarray(y); p = np.asarray(p).astype(int)
    tp = int(((y == 1) & (p == 1)).sum()); fp = int(((y == 0) & (p == 1)).sum()); fn = int(((y == 1) & (p == 0)).sum())
    pr = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    return pr, rc, (2 * pr * rc / (pr + rc) if pr + rc else 0.0)


rng = np.random.default_rng(7)
log("  %-40s %6s %6s %6s %8s   F1 95%% CI" % ("warning rule", "prec", "recall", "F1", "flagged"))
for nm, col in (("Semgrep adds any finding ([18]-style)", "sg_any"),
                ("Semgrep adds ERROR/WARNING finding", "sg_warn_or_error")):
    pred = te[col].values
    pr, rc, f = prf(te.y.values, pred)
    bs = []
    for _ in range(1000):
        i = rng.integers(0, len(te), len(te))
        bs.append(prf(te.y.values[i], pred[i])[2])
    lo, hi = np.percentile(bs, [2.5, 97.5])
    log("  %-40s %6.2f %6.2f %6.2f %7.1f%%   %.2f-%.2f" % (nm, pr, rc, f, 100 * pred.mean(), lo, hi))
log("  Reference rows from the paper on this split: checklist F1 0.67, warn on every PR 0.26, Checkov 0.13")
log("")

log("PART F: SAME TEST WITHOUT THE UNPINNED-TAG RULE (removes the overlap with the zizmor label)")
log("-" * 78)
log("  scan_findings.csv columns: " + ", ".join(map(str, sf.columns)))


def _pick(cands):
    for k in cands:
        for c in sf.columns:
            if k in c.lower():
                return c
    return None


c_pid = "pr_id" if "pr_id" in sf.columns else _pick(["pr"])
c_rule = _pick(["rule", "ident", "check"])
c_sev = _pick(["sever"])
c_side = _pick(["side", "phase", "when", "stage", "kind", "status"])
log("  columns used: pr=%s rule=%s severity=%s side=%s" % (c_pid, c_rule, c_sev, c_side))
if not (c_pid and c_rule and c_sev):
    log("  PART F SKIPPED: could not find the pr/rule/severity columns. Send me this output.")
else:
    f = sf.copy()
    f["_r"] = f[c_rule].astype(str).str.lower()
    f["_s"] = f[c_sev].astype(str).str.lower()
    if c_side:
        sv = f[c_side].astype(str).str.lower()
        if sv.str.contains("added").any():
            f = f[sv.str.contains("added")]
        elif sv.str.contains("after").any():
            aft = f[sv.str.contains("after")].groupby([c_pid, "_r", "_s"]).size()
            bef = f[sv.str.contains("before")].groupby([c_pid, "_r", "_s"]).size()
            dif = aft.sub(bef, fill_value=0)
            f = dif[dif > 0].reset_index()[[c_pid, "_r", "_s"]]
    hi = f[f["_s"].isin(["high", "critical"]) & ~f["_r"].str.contains("unpinned")]
    d["y2"] = d.pr_id.isin(set(hi[c_pid])).astype(int)
    d["sg_nounp"] = d.pr_id.map(lambda p: int(any(c.split(".")[-1] != "github-actions-mutable-action-tag"
                                                  for c, _ in added.get(p, []))))
    ds2 = d.sort_values(["created_at", "pr_id"]).reset_index(drop=True)
    te2 = ds2.iloc[len(ds2) - ntest:]
    log("  test PRs %d, positives with the no-unpinned label %d   [paper: 16]; all PRs %d positives" % (
        len(te2), te2.y2.sum(), d.y2.sum()))
    log("  %-44s %6s %6s %6s %8s   F1 95%% CI" % ("warning rule", "prec", "recall", "F1", "flagged"))
    rng2 = np.random.default_rng(11)
    for nm, col in (("Semgrep without the unpinned-tag rule", "sg_nounp"),
                    ("Semgrep with the unpinned-tag rule (as Part E)", "sg_any")):
        pred = te2[col].values
        pr, rc, fv = prf(te2.y2.values, pred)
        bs = []
        for _ in range(1000):
            i = rng2.integers(0, len(te2), len(te2))
            bs.append(prf(te2.y2.values[i], pred[i])[2])
        lo, hi_ = np.percentile(bs, [2.5, 97.5])
        log("  %-44s %6.2f %6.2f %6.2f %7.1f%%   %.2f-%.2f" % (nm, pr, rc, fv, 100 * pred.mean(), lo, hi_))
    log("  Reference rows from the paper on the no-unpinned label: checklist F1 0.21, Checkov 0.36, random forest 0.24")
log("")
log("DONE. Send me r6_semgrep_output.txt")
open("r6_semgrep_output.txt", "w", encoding="utf-8").write("\n".join(OUT))