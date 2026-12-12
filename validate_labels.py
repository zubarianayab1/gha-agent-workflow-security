import re, math, os
import numpy as np
import pandas as pd
from scipy import stats

SIG = {
    "Copilot": r"copilot-swe-agent|co-authored-by:[^\n]*copilot|copilot coding agent",
    "Devin": r"devin\.ai|devin-ai-integration|app\.devin",
    "Cursor": r"cursor\.com|cursoragent|cursor agent|co-authored-by:[^\n]*cursor",
    "Claude_Code": r"claude code|noreply@anthropic\.com|co-authored-by:[^\n]*claude",
    "OpenAI_Codex": r"chatgpt\.com/codex|openai codex|codex",
}
SIG = {k: re.compile(v, re.I) for k, v in SIG.items()}

def signatures(text):
    t = text if isinstance(text, str) else ""
    return {k for k, rx in SIG.items() if rx.search(t)}

def is_bot_account(user):
    u = str(user).lower()
    return u.endswith("[bot]") or u in {"copilot", "cursoragent"}

def or_ci(a, b, c, d):
    if min(a, b, c, d) == 0:
        a, b, c, d = a + .5, b + .5, c + .5, d + .5
    o = (a * d) / (b * c); se = math.sqrt(1/a + 1/b + 1/c + 1/d)
    return o, math.exp(math.log(o) - 1.96*se), math.exp(math.log(o) + 1.96*se)

def m1_compare(df, label):
    ag, hu = df[df.group == "agent"], df[df.group == "human"]
    if len(ag) == 0 or len(hu) == 0:
        print(f"  {label}: not enough data"); return
    x = ((ag.medium_added + ag.high_added) > 0).values; y = ((hu.medium_added + hu.high_added) > 0).values
    a, b, c, d = int(x.sum()), int((~x).sum()), int(y.sum()), int((~y).sum())
    p = stats.fisher_exact([[a, b], [c, d]])[1]; o, lo, hi = or_ci(a, b, c, d)
    print(f"  {label}: agent {a}/{a+b} ({100*a/(a+b):.1f}%) vs human {c}/{c+d} ({100*c/(c+d):.1f}%) | "
          f"Fisher p={p:.4f} | OR={o:.2f} (95% CI {lo:.2f}-{hi:.2f})")

def build(res, pr, hp, commits):
    """res: scan_results; pr/hp: PR tables; commits: pr_id, author, committer, message"""
    ok = res[res.status == "ok"].copy()
    msg = commits.assign(txt=commits["message"].fillna("") + " " + commits["author"].fillna("") + " " + commits["committer"].fillna(""))
    msg = msg.groupby("pr_id")["txt"].apply(lambda s: " ".join(s)).rename("commit_text").reset_index()
    a = ok[ok.group == "agent"].merge(pr, left_on="pr_id", right_on="id", suffixes=("", "_pr")) \
          .merge(msg, on="pr_id", how="left")
    a["text"] = a["title"].fillna("") + " " + a["body"].fillna("") + " " + a["commit_text"].fillna("")
    a["bot_account"] = a["user"].apply(is_bot_account)
    a["sigs"] = a["text"].apply(signatures)
    a["self_sig"] = [g in s for g, s in zip(a["agent"], a["sigs"])]
    a["evidence"] = a["bot_account"] | a["self_sig"]
    h = ok[ok.group == "human"].merge(hp, left_on="pr_id", right_on="id", suffixes=("", "_pr"))
    h["text"] = h["title"].fillna("") + " " + h["body"].fillna("")
    h["bot_account"] = h["user"].apply(is_bot_account)
    h["sigs"] = h["text"].apply(signatures)
    h["flagged"] = h["bot_account"] | (h["sigs"].apply(len) > 0)
    return a, h

def report(a, h):
    print("=" * 70); print("AGENT-LABELLED PRs: does bot metadata or a signature confirm the label?"); print("=" * 70)
    rows = []
    for name, g in a.groupby("agent"):
        n = len(g)
        rows.append({"agent": name, "PRs": n,
                     "bot account": f"{int(g.bot_account.sum())} ({100*g.bot_account.mean():.0f}%)",
                     "own signature": f"{int(g.self_sig.sum())} ({100*g.self_sig.mean():.0f}%)",
                     "either (confirmed)": f"{int(g.evidence.sum())} ({100*g.evidence.mean():.0f}%)",
                     "no evidence": int((~g.evidence).sum())})
    print(pd.DataFrame(rows).to_string(index=False))
    print(); print("=" * 70); print("HUMAN-LABELLED PRs: any bot or agent signs?"); print("=" * 70)
    print(f"  Human PRs analysed: {len(h)} | bot-like account: {int(h.bot_account.sum())} | "
          f"agent signature in title/body: {int((h.sigs.apply(len) > 0).sum())} | flagged in total: {int(h.flagged.sum())}")
    fl = h[h.flagged]
    for r in fl.head(25).itertuples():
        print("   ", r.repo, "#" + str(r.number), "| user:", r.user, "| matches:", sorted(r.sigs) or "bot account")
    return fl

def main():
    import pyarrow.parquet as pq
    res = pd.read_csv("scan_results.csv")
    pr = pd.read_parquet("pull_request.parquet", columns=["id", "user", "title", "body"])
    hp = pd.read_parquet("human_pull_request.parquet", columns=["id", "user", "title", "body"])
    ids = set(res[(res.status == "ok") & (res.group == "agent")].pr_id)
    commits = pq.read_table("pr_commit_details.parquet", columns=["pr_id", "author", "committer", "message"]).to_pandas()
    commits = commits[commits.pr_id.isin(ids)]
    a, h = build(res, pr, hp, commits)
    fl = report(a, h)
    fl[["pr_id", "repo", "number", "user", "sigs"]].assign(sigs=lambda d: d.sigs.apply(lambda s: ";".join(sorted(s)))).to_csv("flagged_human_prs.csv", index=False)
    a[["pr_id", "agent", "bot_account", "self_sig", "evidence"]].to_csv("agent_label_evidence.csv", index=False)

    # sensitivity: main M1 comparison with questionable labels removed
    base = res[(res.status == "ok")].copy()
    for c in ["medium_added", "high_added"]:
        base[c] = base[c].fillna(0)
    if os.path.exists("tier2_flags.csv"):
        base = base.merge(pd.read_csv("tier2_flags.csv")[["pr_id", "tier2"]], on="pr_id", how="left")
    else:
        base["tier2"] = np.nan
    base = base[(base.matched == 1) & (base.tier2 != 1)]
    flagged_h = set(fl.pr_id); good_a = set(a[a.evidence].pr_id)
    print(); print("=" * 70); print("SENSITIVITY: main M1 comparison (matched pool, Tier 2 excluded)"); print("=" * 70)
    m1_compare(base, "as in the main analysis")
    m1_compare(base[~base.pr_id.isin(flagged_h)], "without flagged human PRs")
    m1_compare(base[(base.group == "human") | base.pr_id.isin(good_a)], "agent PRs with confirming evidence only")
    m1_compare(base[(~base.pr_id.isin(flagged_h)) & ((base.group == "human") | base.pr_id.isin(good_a))],
               "both restrictions")
    print(); print("Saved flagged_human_prs.csv and agent_label_evidence.csv")

if __name__ == "__main__":
    main()