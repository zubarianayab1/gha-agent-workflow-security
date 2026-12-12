import sys, math
import numpy as np
import pandas as pd
from scipy import stats

OUT = open("analysis_output.txt", "w", encoding="utf-8")
def say(*a):
    s = " ".join(str(x) for x in a)
    print(s); OUT.write(s + "\n")


def holm_adjust(p):
    m = len(p); order = np.argsort(p); adj = np.empty(m); run = 0.0
    for rank, idx in enumerate(order):
        run = max(run, (m - rank) * p[idx]); adj[idx] = min(1.0, run)
    return adj

def wilson(k, n, z=1.96):
    ph = k / n; den = 1 + z*z/n
    c = (ph + z*z/(2*n)) / den
    h = z * math.sqrt(ph*(1-ph)/n + z*z/(4*n*n)) / den
    return c - h, c + h

def or_ci(a, b, c, d):
    """odds ratio of group1 (a yes, b no) vs group2 (c yes, d no) with 95% CI (Woolf)"""
    if min(a, b, c, d) == 0:
        a, b, c, d = a + .5, b + .5, c + .5, d + .5
    o = (a * d) / (b * c)
    se = math.sqrt(1/a + 1/b + 1/c + 1/d)
    return o, math.exp(math.log(o) - 1.96*se), math.exp(math.log(o) + 1.96*se)

def compare_share(x, y, label):
    """x, y: boolean arrays (agent, human). Fisher's exact test is the primary test; chi-square is shown when valid."""
    a, b = int(x.sum()), int((~x).sum()); c, d = int(y.sum()), int((~y).sum())
    if min(a + b, c + d) == 0:
        say(f"  {label}: not enough data"); return None
    table = np.array([[a, b], [c, d]])
    p_f = stats.fisher_exact(table)[1]
    exp = stats.contingency.expected_freq(table)
    chi = f"chi-square p={stats.chi2_contingency(table, correction=False)[1]:.4f}" if (exp >= 5).all() else "chi-square n/a (expected count < 5)"
    o, lo, hi = or_ci(a, b, c, d)
    say(f"  {label}: agent {a}/{a+b} ({100*a/(a+b):.1f}%) vs human {c}/{c+d} ({100*c/(c+d):.1f}%) | "
        f"Fisher exact p={p_f:.4f} | {chi} | OR={o:.2f} (95% CI {lo:.2f}-{hi:.2f})")
    return p_f

def compare_numbers(x, y, label):
    if len(x) == 0 or len(y) == 0:
        say(f"  {label}: not enough data"); return None
    u, p = stats.mannwhitneyu(x, y, alternative="two-sided")
    a12 = u / (len(x) * len(y))
    say(f"  {label}: agent median {np.median(x):.2f} (mean {np.mean(x):.2f}) vs human median {np.median(y):.2f} "
        f"(mean {np.mean(y):.2f}) | Mann-Whitney p={p:.4f} | A12={a12:.3f}")
    return p

def holm(ps, names):
    ok = [(n, p) for n, p in zip(names, ps) if p is not None]
    if not ok:
        return
    adj = holm_adjust(np.array([p for _, p in ok]))
    say("  Holm-adjusted p-values: " + "; ".join(f"{n}={q:.4f}" for (n, _), q in zip(ok, adj)))

def in_both(df):
    cells = df.groupby(["repo", "quarter"]).group.nunique()
    both = set(cells[cells == 2].index)
    return df[[(a, b) in both for a, b in zip(df.repo, df.quarter)]]

def analyse(df, title):
    say(); say("=" * 70); say(title); say("=" * 70)
    ag, hu = df[df.group == "agent"], df[df.group == "human"]
    say(f"  PRs: agent {len(ag)}, human {len(hu)}")
    if len(ag) == 0 or len(hu) == 0:
        say("  (need both groups)"); return
    m1 = lambda d: ((d.medium_added + d.high_added) > 0).values
    p_m1 = compare_share(m1(ag), m1(hu), "M1 share adding >=1 medium/high finding")
    ps, names = [], []
    for col, lab in [("net", "M2 findings added minus removed"), ("m3", "M3 findings added per 100 changed lines"),
                     ("score", "M7 risk score"), ("delta_actionlint", "M8 actionlint errors added")]:
        ps.append(compare_numbers(ag[col].values, hu[col].values, lab)); names.append(lab.split()[0])
    holm(ps + [p_m1], names + ["M1"])

def main():
    r = pd.read_csv("scan_results.csv")
    say("FUNNEL (PRs by group and status):")
    say(r.groupby(["group", "status"]).size().to_string())
    import os
    excl = set(pd.read_csv("flagged_human_prs.csv").pr_id) if os.path.exists("flagged_human_prs.csv") else set()
    say(); say("Human-labelled PRs excluded as bot accounts or agent signatures (Tier 3 and agent-signed):",
        int(r[(r.status == "ok") & r.pr_id.isin(excl)].shape[0]))
    if not excl:
        say("  (flagged_human_prs.csv not found: bot PRs are NOT excluded yet)")
    r = r[~r.pr_id.isin(excl)]
    ok = r[r.status == "ok"].copy()
    for c in ["added", "removed", "high_added", "medium_added", "score", "lines_changed", "delta_actionlint"]:
        ok[c] = ok[c].fillna(0)
    ok["net"] = ok["added"] - ok["removed"]
    ok["m3"] = 100 * ok["added"] / ok["lines_changed"].clip(lower=1)
    # flags that ignore the 'unpinned-uses' rule (actions referenced by tag instead of commit hash)
    ok["m1_nounp"] = False; ok["high_nounp"] = False; ok["any_nounp"] = False
    try:
        f0 = pd.read_csv("scan_findings.csv")
        fa = f0[(f0.side == "added") & (f0.rule != "unpinned-uses")]
        ids_m1 = set(fa[fa.severity.isin(["medium", "high"])].pr_id)
        ids_hi = set(fa[fa.severity == "high"].pr_id)
        ok["m1_nounp"] = ok.pr_id.isin(ids_m1); ok["high_nounp"] = ok.pr_id.isin(ids_hi)
    except FileNotFoundError:
        pass
    say(); say("Analysed PRs (status ok):", len(ok), "| agent", int((ok.group == 'agent').sum()),
        "| human", int((ok.group == 'human').sum()))

    # ---- Tier 2 (agent PRs that later received human workflow edits) ----
    import os
    ok["tier2"] = np.nan
    if os.path.exists("tier2_flags.csv"):
        t2 = pd.read_csv("tier2_flags.csv")[["pr_id", "tier2"]]
        ok = ok.drop(columns=["tier2"]).merge(t2, on="pr_id", how="left")
        say(); say("Tier 2 (human edits to workflow files) among analysed agent PRs, where it can be determined:")
        a = ok[(ok.group == "agent") & ok.tier2.notna()]
        say(a.groupby("agent").tier2.agg(["count", "sum"]).rename(columns={"count": "PRs", "sum": "Tier 2"}).to_string())
        und = ok[(ok.group == "agent") & ok.tier2.isna()]
        say("  Not determinable (agent commits under the human's own name):", len(und), "PRs")
    else:
        say("(tier2_flags.csv not found: Tier 2 PRs are NOT excluded yet)")
    not_t2 = ok[ok.tier2 != 1]            # excludes only PRs flagged Tier 2
    # ---- RQ2 ----
    analyse(in_both(not_t2), "RQ2 PRIMARY: matched pool, Tier 2 and bot PRs excluded")
    analyse(in_both(ok), "RQ2 SENSITIVITY A: matched pool, Tier 2 included")
    analyse(not_t2, "RQ2 SENSITIVITY B: all analysed PRs (full groups), Tier 2 excluded")
    ident = not_t2[(not_t2.group == "human") | (not_t2.agent.isin(["Copilot", "Devin", "Cursor"]))]
    analyse(in_both(ident), "RQ2 SENSITIVITY C: matched pool, only agents where Tier 2 is determinable")

    def nounp(d, title):
        say(); say("=" * 70); say(title); say("=" * 70)
        a_, h_ = d[d.group == "agent"], d[d.group == "human"]
        say(f"  PRs: agent {len(a_)}, human {len(h_)}")
        if len(a_) and len(h_):
            compare_share(a_.m1_nounp.values, h_.m1_nounp.values, "M1 (medium/high findings OTHER than unpinned-uses)")
            compare_share(a_.high_nounp.values, h_.high_nounp.values, "high-severity findings OTHER than unpinned-uses")
    nounp(in_both(not_t2), "RQ2 SENSITIVITY D (matched pool, Tier 2 excluded): ignoring the unpinned-uses rule")
    nounp(not_t2, "RQ2 SENSITIVITY D2 (all analysed PRs, Tier 2 excluded): ignoring the unpinned-uses rule")

    # ---- RQ1 ----
    say(); say("=" * 70); say("RQ1: per-agent results (all analysed PRs, Tier 2 excluded)"); say("=" * 70)
    ok = not_t2.copy()
    ok["agent_label"] = ok["agent"].fillna("Human")
    rows = []
    for name, g in ok.groupby("agent_label"):
        n = len(g); k_any = int((g.added > 0).sum()); k_m1 = int(((g.medium_added + g.high_added) > 0).sum())
        k_hi = int((g.high_added > 0).sum())
        lo, hi = wilson(k_m1, n)
        rows.append({"group": name, "PRs": n, "any added": f"{k_any} ({100*k_any/n:.1f}%)",
                     "medium/high added": f"{k_m1} ({100*k_m1/n:.1f}%)", "95% CI": f"{100*lo:.1f}-{100*hi:.1f}%",
                     "high added": f"{k_hi} ({100*k_hi/n:.1f}%)", "median score": g.score.median()})
    say(pd.DataFrame(rows).to_string(index=False))
    say(); say("Exploratory: each agent vs human on M1 (Holm-adjusted across agents; NOT in the original protocol)")
    hum = ok[ok.agent_label == "Human"]
    ex = []
    for name, g in ok[ok.agent_label != "Human"].groupby("agent_label"):
        x, y = ((g.medium_added + g.high_added) > 0).values, ((hum.medium_added + hum.high_added) > 0).values
        a_, b_, c_, d_ = int(x.sum()), int((~x).sum()), int(y.sum()), int((~y).sum())
        p_ = stats.fisher_exact([[a_, b_], [c_, d_]])[1]; o_, l_, h_ = or_ci(a_, b_, c_, d_)
        ex.append((name, len(g), 100*a_/(a_+b_), o_, l_, h_, p_))
    adj = holm_adjust(np.array([e[6] for e in ex])) if ex else []
    for e, q in zip(ex, adj):
        say(f"  {e[0]:13} n={e[1]:4} M1={e[2]:.1f}% vs human {100*y.mean():.1f}% | OR={e[3]:.2f} (95% CI {e[4]:.2f}-{e[5]:.2f}) | Fisher p={e[6]:.4f} | Holm p={q:.4f}")
    try:
        f = pd.read_csv("scan_findings.csv").merge(ok[["pr_id", "agent_label"]], on="pr_id")
        for side in ("added", "removed"):
            say(); say(f"Rule categories {side} (number of PRs, by group):")
            t = (f[f.side == side].groupby(["rule", "agent_label"]).pr_id.nunique().unstack(fill_value=0))
            t["total"] = t.sum(axis=1)
            say(t.sort_values("total", ascending=False).head(12).to_string())
    except FileNotFoundError:
        say("(no findings file yet)")

    # ---- rule categories: supply chain, secret exposure, injection, permissions ----
    say(); say("=" * 70); say("RULE CATEGORIES (share of PRs adding at least one finding in the category; Tier 2 and bot PRs excluded)"); say("=" * 70)
    CATS = {
        "supply chain (unpinned, archived or vulnerable actions, unpinned images)":
            {"unpinned-uses", "archived-uses", "unpinned-images", "impostor-commit", "known-vulnerable-actions", "ref-confusion", "stale-action-refs"},
        "credential and secret exposure (artipacked, secrets-inherit, secrets-outside-env)":
            {"artipacked", "secrets-inherit", "secrets-outside-env", "overprovisioned-secrets"},
        "injection (template-injection, github-env)": {"template-injection", "github-env"},
        "permissions and triggers (excessive-permissions, dangerous-triggers)": {"excessive-permissions", "dangerous-triggers"},
    }
    try:
        fa_ = pd.read_csv("scan_findings.csv"); fa_ = fa_[fa_.side == "added"]
        used = set().union(*CATS.values())
        CATS["other rules"] = set(fa_.rule) - used
        for cat, rules in CATS.items():
            flag = ok.pr_id.isin(set(fa_[fa_.rule.isin(rules)].pr_id))
            compare_share(flag[ok.group == "agent"].values, flag[ok.group == "human"].values, cat[:60])
    except FileNotFoundError:
        say("(no findings file)")

    # ---- RQ3(a) ----
    say(); say("=" * 70); say("RQ3(a): are PRs that add high-severity findings still merged?"); say("=" * 70)
    hi = ok[ok.high_added > 0].merged.astype(bool).values
    lo_ = ok[ok.high_added == 0].merged.astype(bool).values
    if len(hi) and len(lo_):
        a, b, c, d = int(hi.sum()), int((~hi).sum()), int(lo_.sum()), int((~lo_).sum())
        p = stats.fisher_exact([[a, b], [c, d]])[1]; o, l, h = or_ci(a, b, c, d)
        say(f"  merged: PRs adding high-severity {a}/{a+b} ({100*a/(a+b):.1f}%) vs others {c}/{c+d} ({100*c/(c+d):.1f}%) "
            f"| Fisher p={p:.4f} | OR={o:.2f} (95% CI {l:.2f}-{h:.2f})")
    else:
        say("  not enough data yet")
    for grp in ("agent", "human"):
        g = ok[ok.group == grp]
        h_, l_ = g[g.high_added > 0].merged, g[g.high_added == 0].merged
        if len(h_) and len(l_):
            say(f"  {grp}: merge rate with high-severity added {100*h_.mean():.1f}% (n={len(h_)}) vs without {100*l_.mean():.1f}% (n={len(l_)})")
    hi2 = ok[ok.high_nounp].merged.astype(bool).values
    lo2 = ok[~ok.high_nounp].merged.astype(bool).values
    if len(hi2) and len(lo2):
        a, b, c, d = int(hi2.sum()), int((~hi2).sum()), int(lo2.sum()), int((~lo2).sum())
        p = stats.fisher_exact([[a, b], [c, d]])[1]; o, l, h = or_ci(a, b, c, d)
        say(f"  ignoring unpinned-uses: PRs adding other high-severity findings merged {a}/{a+b} ({100*a/(a+b):.1f}%) vs others "
            f"{c}/{c+d} ({100*c/(c+d):.1f}%) | Fisher p={p:.4f} | OR={o:.2f} (95% CI {l:.2f}-{h:.2f})")
    say(); say("Saved to analysis_output.txt")

if __name__ == "__main__":
    main()