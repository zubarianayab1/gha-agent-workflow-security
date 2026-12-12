import os, re, itertools
import numpy as np
import pandas as pd
try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML is missing. Run:  py -m pip install pyyaml")

OUT = open("checklist_output.txt", "w", encoding="utf-8")
def say(*a):
    s = " ".join(str(x) for x in a); print(s); OUT.write(s + "\n")

RULE_NAMES = {"R1": "wider permissions", "R2": "new risky trigger (pull_request_target / workflow_run)",
              "R3": "new action without a pinned commit hash", "R4": "new event text inside a run script",
              "R5": "new 'secrets: inherit'"}
SHA = re.compile(r"[0-9a-f]{40}")
EXPR = re.compile(r"\$\{\{\s*([^}]*?)\s*\}\}")

def triggers(doc):
    on = doc.get(True, doc.get("on")) if isinstance(doc, dict) else None
    if isinstance(on, str): return {on}
    if isinstance(on, list): return set(map(str, on))
    if isinstance(on, dict): return set(map(str, on.keys()))
    return set()

def perm_level(p):
    if p is None: return 2                      # not set: broad default
    if isinstance(p, str): return 3 if p == "write-all" else (1 if p == "read-all" else 2)
    if isinstance(p, dict):
        v = [str(x) for x in p.values()]
        return 2 if "write" in v else (1 if "read" in v else 0)
    return 2

def job_levels(doc):
    wf = doc.get("permissions") if isinstance(doc, dict) else None
    out = {}
    for jid, j in ((doc or {}).get("jobs") or {}).items():
        if isinstance(j, dict):
            out[jid] = perm_level(j["permissions"] if "permissions" in j else wf)
    return out, perm_level(wf)

def action_refs(doc):
    refs = []
    for jid, j in ((doc or {}).get("jobs") or {}).items():
        if not isinstance(j, dict): continue
        if isinstance(j.get("uses"), str): refs.append(j["uses"])
        for st in j.get("steps") or []:
            if isinstance(st, dict) and isinstance(st.get("uses"), str): refs.append(st["uses"])
    return refs

def untrusted_exprs(doc):
    out = set()
    for jid, j in ((doc or {}).get("jobs") or {}).items():
        if not isinstance(j, dict): continue
        for st in j.get("steps") or []:
            if isinstance(st, dict) and isinstance(st.get("run"), str):
                for e in EXPR.findall(st["run"]):
                    e = " ".join(e.split())
                    if "github.event." in e or "github.head_ref" in e:
                        out.add(e)
    return out

def inherit_jobs(doc):
    return {jid for jid, j in ((doc or {}).get("jobs") or {}).items()
            if isinstance(j, dict) and j.get("secrets") == "inherit"}

def rules_fired(b, a):
    """b, a: parsed YAML (before, after). Returns the set of checklist rules that fire on the change."""
    fired = set()
    if not isinstance(b, dict) or not isinstance(a, dict): return fired
    lb, wb = job_levels(b); la, wa = job_levels(a)
    if wa > wb or any(lv > lb.get(j, 0 if j not in lb else lb[j]) and (j in lb or lv >= 2) for j, lv in la.items()):
        fired.add("R1")
    if (triggers(a) & {"pull_request_target", "workflow_run"}) - triggers(b):
        fired.add("R2")
    nb = {r.split("@")[0] for r in action_refs(b)}
    for r in action_refs(a):
        name, _, ref = r.partition("@")
        if name.startswith("./") or name.startswith("docker://"): continue
        if name not in nb and not SHA.fullmatch(ref): fired.add("R3")
    if untrusted_exprs(a) - untrusted_exprs(b): fired.add("R4")
    if inherit_jobs(a) - inherit_jobs(b): fired.add("R5")
    return fired

def load(path):
    try: return yaml.safe_load(open(path, encoding="utf-8"))
    except Exception: return None

def pr_rules(pr_id):
    base = os.path.join("scan_files", str(pr_id))
    fired = set()
    bdir = os.path.join(base, "before")
    for root, _, files in os.walk(bdir):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), bdir)
            fired |= rules_fired(load(os.path.join(bdir, rel)), load(os.path.join(base, "after", rel)))
    return fired

def prf(pred, y):
    pred, y = np.asarray(pred, bool), np.asarray(y, bool)
    tp = int((pred & y).sum()); fp = int((pred & ~y).sum()); fn = int((~pred & y).sum())
    p = tp / (tp + fp) if tp + fp else 0.0; r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f

def main():
    res = pd.read_csv("scan_results.csv")
    ok = res[res.status == "ok"].copy()
    if os.path.exists("flagged_human_prs.csv"):
        ok = ok[~ok.pr_id.isin(set(pd.read_csv("flagged_human_prs.csv").pr_id))]
    if os.path.exists("tier2_flags.csv"):
        ok = ok.merge(pd.read_csv("tier2_flags.csv")[["pr_id", "tier2"]], on="pr_id", how="left")
        ok = ok[ok.tier2 != 1]
    ok["high_added"] = ok["high_added"].fillna(0)
    ok["y"] = ok["high_added"] > 0
    ok["created"] = pd.to_datetime(ok["created_at"], utc=True)
    ok = ok.sort_values("created").reset_index(drop=True)
    say("PRs used:", len(ok), "| agent", int((ok.group == "agent").sum()), "| human", int((ok.group == "human").sum()),
        "| PRs adding a high-severity finding (label):", int(ok.y.sum()))
    fired = [pr_rules(i) for i in ok.pr_id]
    for r in RULE_NAMES:
        ok[r] = [r in f for f in fired]
    say(); say("How often each checklist rule fires (all PRs):")
    for r, n in RULE_NAMES.items():
        hit = ok[r]
        say(f"  {r} {n}: fires on {int(hit.sum())} PRs | of those, {int((hit & ok.y).sum())} add a high-severity finding")

    cut = int(round(0.7 * len(ok)))
    tr, te = ok.iloc[:cut], ok.iloc[cut:]
    say(); say(f"Temporal split: train = earliest 70% ({len(tr)} PRs, up to {tr.created.max().date()}), "
              f"test = latest 30% ({len(te)} PRs, from {te.created.min().date()})")
    best, best_f = None, -1
    for k in range(1, 6):
        for sub in itertools.combinations(RULE_NAMES, k):
            pred = tr[list(sub)].any(axis=1)
            f = prf(pred, tr.y)[2]
            if f > best_f + 1e-12: best, best_f = sub, f
    say("Rules chosen on the training set (max F1 =", round(best_f, 3), "):", ", ".join(best))

    pc = te[list(best)].any(axis=1).values
    b1 = np.ones(len(te), bool); b2 = (te.group == "agent").values; y = te.y.values
    say(); say("RESULTS ON THE TEST SET (rules frozen):")
    say(f"  positives in test set: {int(y.sum())} of {len(te)} ({100*y.mean():.1f}%)")
    for name, pred in (("Checklist", pc), ("Baseline B1: warn on every PR", b1), ("Baseline B2: warn on agent PRs", b2)):
        p, r, f = prf(pred, y)
        say(f"  {name:34} precision={p:.3f} recall={r:.3f} F1={f:.3f} | review effort (share flagged)={100*pred.mean():.1f}%")
    fb = {"B1": prf(b1, y)[2], "B2": prf(b2, y)[2]}
    bname = max(fb, key=fb.get); bpred = b1 if bname == "B1" else b2
    rng = np.random.default_rng(42); diffs = []
    n = len(te)
    for _ in range(2000):
        idx = rng.integers(0, n, n)
        diffs.append(prf(pc[idx], y[idx])[2] - prf(bpred[idx], y[idx])[2])
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    say(f"  F1 difference (checklist minus best baseline {bname}): {prf(pc, y)[2]-fb[bname]:+.3f} | paired bootstrap 95% CI [{lo:+.3f}, {hi:+.3f}]")
    say("  H0 'checklist F1 is not higher than the best baseline' is " + ("REJECTED" if lo > 0 else "NOT rejected") + " (CI lower bound " + ("> 0" if lo > 0 else "<= 0") + ")")

    say(); say("SENSITIVITY: all five rules together (no selection)")
    pall = te[list(RULE_NAMES)].any(axis=1).values
    p, r, f = prf(pall, y); say(f"  precision={p:.3f} recall={r:.3f} F1={f:.3f} | flagged {100*pall.mean():.1f}%")
    ok_m1 = ((ok.medium_added.fillna(0) + ok.high_added) > 0)
    te_m1 = ok_m1.iloc[cut:].values
    p, r, f = prf(pc, te_m1)
    say(f"SENSITIVITY: label = any medium/high finding added, chosen rules: precision={p:.3f} recall={r:.3f} F1={f:.3f}")
    def ablation(frame, yv, chosen, title):
        say(); say("ABLATION (" + title + "): F1 of each rule alone, and with each chosen rule removed")
        for r in RULE_NAMES:
            p_, r_, f_ = prf(frame[r].values, yv)
            say(f"  {r} alone: precision={p_:.3f} recall={r_:.3f} F1={f_:.3f}")
        full = prf(frame[list(chosen)].any(axis=1).values, yv)[2]
        say(f"  chosen set ({', '.join(chosen)}): F1={full:.3f}")
        for r in chosen:
            rest = [x for x in chosen if x != r]
            if rest:
                p_, r_, f_ = prf(frame[rest].any(axis=1).values, yv)
                say(f"  without {r}: precision={p_:.3f} recall={r_:.3f} F1={f_:.3f} (change {f_-full:+.3f})")
    ablation(te, y, best, "chronological test set")

    # ---- harder test: label ignores the unpinned-uses rule (so R3 cannot simply restate the label) ----
    if os.path.exists("scan_findings.csv"):
        f0 = pd.read_csv("scan_findings.csv")
        f0 = f0[(f0.side == "added") & (f0.severity == "high") & (f0.rule != "unpinned-uses")]
        ok["y2"] = ok.pr_id.isin(set(f0.pr_id))
        tr2, te2 = ok.iloc[:cut], ok.iloc[cut:]
        best2, bf2 = None, -1
        for k in range(1, 6):
            for sub in itertools.combinations(RULE_NAMES, k):
                f = prf(tr2[list(sub)].any(axis=1), tr2.y2)[2]
                if f > bf2 + 1e-12: best2, bf2 = sub, f
        y2 = te2.y2.values; pc2 = te2[list(best2)].any(axis=1).values
        say(); say("HARDER TEST: label = high-severity finding OTHER than unpinned-uses")
        say(f"  positives in test set: {int(y2.sum())} of {len(te2)} | rules chosen on training set: {', '.join(best2)}")
        for name, pred in (("Checklist", pc2), ("Baseline B1: warn on every PR", np.ones(len(te2), bool)),
                           ("Baseline B2: warn on agent PRs", (te2.group == "agent").values)):
            p, r, f = prf(pred, y2)
            say(f"  {name:34} precision={p:.3f} recall={r:.3f} F1={f:.3f} | flagged {100*pred.mean():.1f}%")
    # ---- sensitivity: random 70/30 split inside each group, so human PRs are in the test set too ----
    rng2 = np.random.default_rng(42)
    test_idx = []
    for g, gdf in ok.groupby("group"):
        idx = rng2.permutation(gdf.index.values)
        test_idx += list(idx[int(round(0.7 * len(idx))):])
    te3 = ok.loc[sorted(test_idx)]; tr3 = ok.drop(index=te3.index)
    best3, bf3 = None, -1
    for k in range(1, 6):
        for sub in itertools.combinations(RULE_NAMES, k):
            f = prf(tr3[list(sub)].any(axis=1), tr3.y)[2]
            if f > bf3 + 1e-12: best3, bf3 = sub, f
    y3 = te3.y.values; pc3 = te3[list(best3)].any(axis=1).values
    b13 = np.ones(len(te3), bool); b23 = (te3.group == "agent").values
    say(); say(f"SENSITIVITY: random stratified 70/30 split (test = {len(te3)} PRs: agent {int((te3.group=='agent').sum())}, human {int((te3.group=='human').sum())}; positives {int(y3.sum())})")
    say("  rules chosen on training set:", ", ".join(best3))
    for name, pred in (("Checklist", pc3), ("Baseline B1: warn on every PR", b13), ("Baseline B2: warn on agent PRs", b23)):
        p, r, f = prf(pred, y3)
        say(f"  {name:34} precision={p:.3f} recall={r:.3f} F1={f:.3f} | flagged {100*pred.mean():.1f}%")
    fb3 = {"B1": prf(b13, y3)[2], "B2": prf(b23, y3)[2]}; bn3 = max(fb3, key=fb3.get)
    bp3 = b13 if bn3 == "B1" else b23
    d3 = []; n3 = len(te3)
    for _ in range(2000):
        ii = rng2.integers(0, n3, n3)
        d3.append(prf(pc3[ii], y3[ii])[2] - prf(bp3[ii], y3[ii])[2])
    l3, h3 = np.percentile(d3, [2.5, 97.5])
    say(f"  F1 difference vs best baseline {bn3}: {prf(pc3, y3)[2]-fb3[bn3]:+.3f} | paired bootstrap 95% CI [{l3:+.3f}, {h3:+.3f}]")
    ablation(te3, y3, best3, "random-split test set")
    for g in ("agent", "human"):
        m = (te3.group == g).values
        if m.sum() and y3[m].sum():
            p, r, f = prf(pc3[m], y3[m]); say(f"  checklist within {g} PRs only: precision={p:.3f} recall={r:.3f} F1={f:.3f} (n={int(m.sum())}, positives {int(y3[m].sum())})")
    say(); say("Saved to checklist_output.txt")

if __name__ == "__main__":
    main()