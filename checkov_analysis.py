import json, re, math, os, glob
from collections import Counter
import numpy as np
import pandas as pd
from scipy import stats

OUT = open("checkov_output.txt", "w", encoding="utf-8")
def say(*a):
    s = " ".join(str(x) for x in a); print(s); OUT.write(s + "\n")

PAT = re.compile(r"scan_files[\\/](\d+)[\\/](before|after)[\\/](.+)$")

def load_checkov(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, list):
        data = next(d for d in data if d.get("check_type") == "github_actions")
    return data

def load_all():
    """merge the batch files written by run_checkov.py; returns (data, ids of PRs that were scanned)"""
    files = sorted(glob.glob(os.path.join("checkov_out", "chunk_*.json")))
    files = [f for f in files if os.path.exists(f + ".ids")]
    if not files:
        raise SystemExit("No finished batches found in checkov_out. Run run_checkov.py first.")
    merged = {"results": {"failed_checks": [], "parsing_errors": []},
              "summary": {"parsing_errors": 0, "checkov_version": "?"}}
    covered = set()
    for f in files:
        d = load_checkov(f)
        merged["results"]["failed_checks"] += d.get("results", {}).get("failed_checks", [])
        merged["results"]["parsing_errors"] += d.get("results", {}).get("parsing_errors", []) or []
        merged["summary"]["parsing_errors"] += d.get("summary", {}).get("parsing_errors", 0) or 0
        merged["summary"]["checkov_version"] = d.get("summary", {}).get("checkov_version", "?")
        covered |= {int(x) for x in open(f + ".ids").read().split()}
    return merged, covered

def per_pr_counters(data):
    """returns {pr_id: {'before': Counter, 'after': Counter}}, {check_id: name}, set of PR ids with parse errors"""
    res = {}; names = {}; bad = set()
    results = data.get("results", {})
    for fc in results.get("failed_checks", []):
        m = PAT.search(fc.get("file_abs_path") or fc.get("repo_file_path") or "")
        if not m:
            continue
        pr, side, rel = int(m.group(1)), m.group(2), m.group(3).replace("\\", "/")
        job = "|".join(map(str, fc.get("job") or []))
        res.setdefault(pr, {"before": Counter(), "after": Counter()})[side][(fc["check_id"], rel, job)] += 1
        names[fc["check_id"]] = fc.get("check_name", "")
    for p in results.get("parsing_errors", []) or []:
        m = PAT.search(str(p))
        if m:
            bad.add(int(m.group(1)))
    return res, names, bad

def or_ci(a, b, c, d):
    if min(a, b, c, d) == 0:
        a, b, c, d = a + .5, b + .5, c + .5, d + .5
    o = (a * d) / (b * c); se = math.sqrt(1/a + 1/b + 1/c + 1/d)
    return o, math.exp(math.log(o) - 1.96*se), math.exp(math.log(o) + 1.96*se)

def share_compare(x, y, label):
    a, b, c, d = int(x.sum()), int((~x).sum()), int(y.sum()), int((~y).sum())
    if min(a + b, c + d) == 0:
        say(f"  {label}: not enough data"); return
    p = stats.fisher_exact([[a, b], [c, d]])[1]; o, lo, hi = or_ci(a, b, c, d)
    say(f"  {label}: agent {a}/{a+b} ({100*a/(a+b):.1f}%) vs human {c}/{c+d} ({100*c/(c+d):.1f}%) | Fisher p={p:.4f} | OR={o:.2f} (95% CI {lo:.2f}-{hi:.2f})")

def prf(pred, y):
    pred, y = np.asarray(pred, bool), np.asarray(y, bool)
    tp = int((pred & y).sum()); fp = int((pred & ~y).sum()); fn = int((~pred & y).sum())
    p = tp / (tp + fp) if tp + fp else 0.0; r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2*p*r/(p + r) if p + r else 0.0)

def in_both(df):
    cells = df.groupby(["repo", "quarter"]).group.nunique()
    both = set(cells[cells == 2].index)
    return df[[(a, b) in both for a, b in zip(df.repo, df.quarter)]]

def main():
    data, covered = load_all()
    cnt, names, bad = per_pr_counters(data)
    summ = data.get("summary", {})
    say("Checkov", summ.get("checkov_version", "?"), "| parsing errors:", summ.get("parsing_errors", "?"),
        "| PRs with a parsing error:", len(bad))

    res = pd.read_csv("scan_results.csv")
    ok = res[res.status == "ok"].copy()
    if os.path.exists("flagged_human_prs.csv"):
        ok = ok[~ok.pr_id.isin(set(pd.read_csv("flagged_human_prs.csv").pr_id))]
    if os.path.exists("tier2_flags.csv"):
        ok = ok.merge(pd.read_csv("tier2_flags.csv")[["pr_id", "tier2"]], on="pr_id", how="left")
        ok = ok[ok.tier2 != 1]
    ok = ok[ok.pr_id.isin(covered) & ~ok.pr_id.isin(bad)].copy()
    for c in ["added", "high_added", "medium_added", "delta_actionlint"]:
        ok[c] = ok[c].fillna(0)
    ca, cr = [], []
    for i in ok.pr_id:
        d = cnt.get(int(i), {"before": Counter(), "after": Counter()})
        ca.append(sum((d["after"] - d["before"]).values())); cr.append(sum((d["before"] - d["after"]).values()))
    ok["checkov_added"] = ca; ok["checkov_removed"] = cr
    ok[["pr_id", "checkov_added", "checkov_removed"]].to_csv("checkov_flags.csv", index=False)
    say("PRs analysed:", len(ok), "| agent", int((ok.group == "agent").sum()), "| human", int((ok.group == "human").sum()))

    say(); say("=" * 70); say("CHECKOV: share of PRs that add at least one failed check"); say("=" * 70)
    for title, d in (("matched pool", in_both(ok)), ("all analysed PRs", ok)):
        a, h = d[d.group == "agent"], d[d.group == "human"]
        say(f"  [{title}] PRs: agent {len(a)}, human {len(h)}")
        if len(a) and len(h):
            share_compare((a.checkov_added > 0).values, (h.checkov_added > 0).values, "Checkov adds >=1 failed check")
            say(f"    mean failed checks added minus removed: agent {np.mean(a.checkov_added - a.checkov_removed):.2f}, "
                f"human {np.mean(h.checkov_added - h.checkov_removed):.2f}")

    say(); say("Most frequent Checkov checks among added findings (number of PRs):")
    rows = Counter()
    for i in ok.pr_id:
        d = cnt.get(int(i))
        if d:
            for k in set((d["after"] - d["before"]).keys()):
                rows[k[0]] += 1
    for cid, n in rows.most_common(8):
        say(f"  {cid}: {n} PRs | {names.get(cid, '')}")

    say(); say("=" * 70); say("TOOL COMPARISON (all analysed PRs)"); say("=" * 70)
    z = (ok.added > 0).values; k = (ok.checkov_added > 0).values; al = (ok.delta_actionlint > 0).values
    for nm, v in (("zizmor adds >=1 finding", z), ("zizmor adds >=1 medium/high", ((ok.medium_added + ok.high_added) > 0).values),
                  ("Checkov adds >=1 failed check", k), ("actionlint error count increases", al)):
        say(f"  {nm}: {int(v.sum())} of {len(ok)} PRs ({100*v.mean():.1f}%)")
    a_, b_, c_, d_ = int((z & k).sum()), int((z & ~k).sum()), int((~z & k).sum()), int((~z & ~k).sum())
    n = a_ + b_ + c_ + d_
    po = (a_ + d_) / n; pe = ((a_ + b_) * (a_ + c_) + (c_ + d_) * (b_ + d_)) / n**2
    kappa = (po - pe) / (1 - pe) if pe < 1 else float("nan")
    say(f"  zizmor vs Checkov on 'adds a finding': both {a_}, only zizmor {b_}, only Checkov {c_}, neither {d_} | agreement {100*po:.1f}% | Cohen's kappa {kappa:.2f}")

    say(); say("As warning tools for 'PR adds a high-severity zizmor finding' (label), all analysed PRs:")
    y = (ok.high_added > 0).values
    for nm, v in (("Checkov flags the change", k), ("actionlint errors increase", al), ("warn on every PR", np.ones(len(ok), bool))):
        p_, r_, f_ = prf(v, y)
        say(f"  {nm:32} precision={p_:.3f} recall={r_:.3f} F1={f_:.3f} | flagged {100*v.mean():.1f}%")
    say(); say("Saved to checkov_output.txt and checkov_flags.csv")

if __name__ == "__main__":
    main()