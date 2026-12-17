"""
Run my differential zizmor scan and the frozen checklist on the Mons sample, and compare human and
bot-like authors.  Run inside C:\\AIDevV3 after r6_mons_sample.py :
    py r6_mons_run.py            (scan, then analyse)
    py r6_mons_run.py analyze    (only analyse an existing ext_results.csv)
Reads : ext_sample.csv, ext_scan\\
Writes: ext_results.csv, ext_findings.csv, r6_mons_output.txt   (nothing else is changed)
"""
import os, re, sys, json, math, shutil, difflib, itertools, subprocess, collections
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML is missing. Run:  py -m pip install pyyaml")

MODE = sys.argv[1] if len(sys.argv) > 1 else "all"
OUT = []
def log(s=""):
    print(s); OUT.append(str(s))

def find_zizmor():
    p = shutil.which("zizmor")
    if p:
        return [p]
    here = os.path.dirname(sys.executable)
    for c in (os.path.join(here, "Scripts", "zizmor.exe"), os.path.join(here, "zizmor.exe")):
        if os.path.exists(c):
            return [c]
    return [sys.executable, "-m", "zizmor"]
ZIZ = find_zizmor()
SEV = {"High": "high", "Medium": "medium"}

# ---------------------------------------------------------------- scanning
def load_yaml(p):
    try:
        return yaml.safe_load(open(p, encoding="utf-8", errors="replace"))
    except Exception:
        return None

def step_identity(doc, job, idx):
    try:
        steps = doc["jobs"][job]["steps"]
        st = steps[idx]
        if st.get("name"):
            return "n:" + str(st["name"])
        if isinstance(st.get("uses"), str):
            return "u:" + st["uses"].split("@")[0]
        pos = sum(1 for s in steps[:idx + 1] if isinstance(s, dict) and not s.get("name") and not s.get("uses"))
        return "p:%d" % pos
    except Exception:
        return None

def scan_dir(side_dir):
    """zizmor on one directory; returns (ok, Counter of finding keys)"""
    try:
        r = subprocess.run(ZIZ + ["--offline", "--format", "json", "--no-progress", side_dir],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    except Exception:
        return False, None
    txt = (r.stdout or "").strip()
    if not txt:
        return (not os.path.isdir(side_dir)), collections.Counter()
    try:
        data = json.loads(txt)
    except Exception:
        return False, None
    docs = {}
    c = collections.Counter()
    for f in data:
        locs = f.get("locations") or []
        loc = next((l for l in locs if l.get("symbolic", {}).get("kind") == "Primary"), locs[0] if locs else None)
        if loc is None:
            continue
        sym = loc.get("symbolic", {})
        path = (sym.get("key", {}).get("Local", {}) or {}).get("verbatim_path", "")
        rel = os.path.relpath(path, side_dir).replace("\\", "/") if path else ""
        route = (sym.get("route", {}) or {}).get("route", [])
        job = step = None
        for i, part in enumerate(route):
            if part.get("Key") == "jobs" and i + 1 < len(route):
                job = route[i + 1].get("Key")
            if part.get("Key") == "steps" and i + 1 < len(route) and "Index" in route[i + 1]:
                if path not in docs:
                    docs[path] = load_yaml(path)
                step = step_identity(docs[path], job, route[i + 1]["Index"]) if docs[path] else None
        if job is not None and step is None and any(p.get("Key") == "steps" for p in route):
            step = re.sub(r"@\S+", "", (loc.get("concrete", {}) or {}).get("feature", ""))
        sev = f.get("determinations", {}).get("severity", "Low")
        c[(f["ident"], rel, job or "", step or "", sev)] += 1
    return True, c

def lines_changed(b_dir, a_dir):
    n = 0
    for root, _, files in os.walk(a_dir):
        for fn in files:
            pa = os.path.join(root, fn)
            pb = os.path.join(b_dir, os.path.relpath(pa, a_dir))
            A = open(pa, encoding="utf-8", errors="replace").read().splitlines()
            B = open(pb, encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(pb) else []
            n += sum(1 for l in difflib.unified_diff(B, A, lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---"))
    return n

def scan_one(row):
    pid = row["id"]
    base = os.path.join("ext_scan", pid)
    okb, fb = scan_dir(os.path.join(base, "before"))
    oka, fa = scan_dir(os.path.join(base, "after"))
    if not (okb and oka):
        return dict(pr_id=pid, status="fail"), []
    added = fa - fb; removed = fb - fa
    sc = collections.Counter()
    for (ident, rel, job, step, sev), n in added.items():
        sc[sev] += n
    rec = dict(pr_id=pid, status="ok", medium_added=sc["Medium"], high_added=sc["High"], added=sum(added.values()),
               removed=sum(removed.values()), lines_changed=lines_changed(os.path.join(base, "before"), os.path.join(base, "after")))
    fl = [dict(pr_id=pid, side="added", rule=k[0], severity=SEV.get(k[4], "low"), n=n) for k, n in added.items()]
    return rec, fl

def do_scan():
    s = pd.read_csv("ext_sample.csv")
    log("zizmor command: " + " ".join(ZIZ))
    try:
        v = subprocess.run(ZIZ + ["--version"], capture_output=True, encoding="utf-8", errors="replace").stdout.strip()
    except Exception as e:
        raise SystemExit("zizmor could not be started: %s" % e)
    log("zizmor version: " + v)
    recs, fls = [], []
    rows = s.to_dict("records")
    with ThreadPoolExecutor(max_workers=4) as ex:
        for i, (rec, fl) in enumerate(ex.map(scan_one, rows)):
            recs.append(rec); fls += fl
            if (i + 1) % 100 == 0:
                print("  scanned %d of %d" % (i + 1, len(rows)), flush=True)
    res = s.merge(pd.DataFrame(recs), left_on="id", right_on="pr_id")
    res.to_csv("ext_results.csv", index=False)
    pd.DataFrame(fls, columns=["pr_id", "side", "rule", "severity", "n"]).to_csv("ext_findings.csv", index=False)
    log("scan done: ok %d, failed %d" % ((res.status == "ok").sum(), (res.status != "ok").sum()))

# ---------------------------------------------------------------- frozen checklist (copied from checklist.py)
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
    base = os.path.join("ext_scan", str(pr_id))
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
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)

def woolf(a, b, c, d):
    if min(a, b, c, d) == 0:
        a, b, c, d = a + .5, b + .5, c + .5, d + .5
    o = a * d / (b * c); se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    return o, o * math.exp(-1.96 * se), o * math.exp(1.96 * se)

def boot_or(df, col, B=2000):
    t = pd.DataFrame({"repo": df.repository, "a1": ((df.is_bot == 1) & (df[col] == 1)).astype(int),
                      "a0": ((df.is_bot == 1) & (df[col] == 0)).astype(int),
                      "h1": ((df.is_bot == 0) & (df[col] == 1)).astype(int),
                      "h0": ((df.is_bot == 0) & (df[col] == 0)).astype(int)})
    m = t.groupby("repo")[["a1", "a0", "h1", "h0"]].sum().values
    rng = np.random.default_rng(1); v = []
    for _ in range(B):
        s = m[rng.integers(0, len(m), len(m))].sum(axis=0) + .5
        v.append(s[0] * s[3] / (s[1] * s[2]))
    return np.percentile(v, [2.5, 97.5])

def fisher_p(a, b, c, d):
    try:
        from scipy.stats import fisher_exact
        return fisher_exact([[a, b], [c, d]])[1]
    except Exception:
        return float("nan")

def compare(name, df, col):
    a = int(df[(df.is_bot == 1)][col].sum()); an = int((df.is_bot == 1).sum())
    h = int(df[(df.is_bot == 0)][col].sum()); hn = int((df.is_bot == 0).sum())
    o, lo, hi = woolf(a, an - a, h, hn - h); blo, bhi = boot_or(df, col)
    log("%s" % name)
    log("  bot-like %d/%d (%.1f%%)  human %d/%d (%.1f%%)" % (a, an, 100 * a / max(an, 1), h, hn, 100 * h / max(hn, 1)))
    log("  OR %.2f (%.2f-%.2f) Fisher p=%.3f | repo-bootstrap %.2f-%.2f" % (o, lo, hi, fisher_p(a, an - a, h, hn - h), blo, bhi))

def do_analyze():
    res = pd.read_csv("ext_results.csv"); fnd = pd.read_csv("ext_findings.csv")
    d = res[res.status == "ok"].copy()
    d["is_bot"] = (d.group == "bot").astype(int)
    for c in ["medium_added", "high_added", "added", "lines_changed"]:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    d["m1"] = ((d.medium_added + d.high_added) > 0).astype(int)
    d["any"] = (d.added > 0).astype(int)
    d["y"] = (d.high_added > 0).astype(int)
    hi2 = fnd[(fnd.severity == "high") & (fnd.rule != "unpinned-uses")]
    d["y2"] = d.pr_id.isin(set(hi2.pr_id)).astype(int)
    d["created"] = pd.to_datetime(d.created_at, utc=True)
    log("MONS WORKFLOW-HISTORIES DATASET: MY METHOD ON A SECOND DATASET")
    log("=" * 78)
    log("Sample: %d scanned changes (human %d, bot-like %d) from %d repositories, %s to %s" % (
        len(d), (d.is_bot == 0).sum(), d.is_bot.sum(), d.repository.nunique(), d.created.min().date(), d.created.max().date()))
    log("Method: zizmor offline scan of the file before and after each change, findings added by the change (same as for AIDev)")
    log("")
    log("PART A: HOW OFTEN A CHANGE ADDS A FINDING (bot-like authors vs human authors)")
    log("-" * 78)
    compare("PR adds >= 1 medium or high finding (M1)", d, "m1")
    compare("PR adds >= 1 high finding", d, "y")
    compare("PR adds >= 1 finding of any severity", d, "any")
    log("  findings added per change (mean): bot-like %.2f, human %.2f" % (d[d.is_bot == 1].added.mean(), d[d.is_bot == 0].added.mean()))
    log("")
    log("PART B: WHICH RULES (changes adding the finding; AIDev: unpinned-uses 189 PRs, next rule 86)")
    log("-" * 78)
    okids = set(d.pr_id)
    f = fnd[fnd.pr_id.isin(okids)].drop_duplicates(["pr_id", "rule"])
    for r, n in f.rule.value_counts().head(8).items():
        log("  %4d changes  %s" % (n, r))
    log("")
    log("PART C: THE FROZEN CHECKLIST (rules R1-R4 chosen on AIDev, no retraining) ON THIS SAMPLE")
    log("-" * 78)
    fired = {pid: pr_rules(pid) for pid in d.pr_id}
    for r in ("R1", "R2", "R3", "R4", "R5"):
        d[r] = d.pr_id.map(lambda p: r in fired[p])
    d["chk"] = d[["R1", "R2", "R3", "R4"]].any(axis=1)
    d = d.sort_values("created").reset_index(drop=True)
    cut = int(round(0.7 * len(d)))
    log("  %-34s %5s %6s %6s %6s %8s   F1 95%% CI" % ("subset / label", "pos", "prec", "recall", "F1", "flagged"))
    rng = np.random.default_rng(7)
    def row(name, sub, ycol):
        y = sub[ycol].values.astype(bool); p = sub.chk.values
        if y.sum() == 0:
            log("  %-34s no positives" % name); return
        pr, rc, f1 = prf(p, y); bs = []
        for _ in range(1000):
            i = rng.integers(0, len(sub), len(sub)); bs.append(prf(p[i], y[i])[2])
        lo, hi = np.percentile(bs, [2.5, 97.5])
        log("  %-34s %5d %6.2f %6.2f %6.2f %7.1f%%   %.2f-%.2f" % (name, y.sum(), pr, rc, f1, 100 * p.mean(), lo, hi))
    row("all, main label", d, "y")
    row("latest 30%, main label", d.iloc[cut:], "y")
    row("human only, main label", d[d.is_bot == 0], "y")
    row("bot-like only, main label", d[d.is_bot == 1], "y")
    row("all, label without unpinned-uses", d, "y2")
    row("latest 30%, label w/o unpinned-uses", d.iloc[cut:], "y2")
    wa = d.copy(); wa["chk"] = True
    for nm, sub, yc in (("warn on every change, main", wa, "y"), ("warn on every change, no-unpinned", wa, "y2")):
        pr, rc, f1 = prf(np.ones(len(sub), bool), sub[yc].values.astype(bool))
        log("  %-34s %5d %6.2f %6.2f %6.2f %7.1f%%" % (nm, sub[yc].sum(), pr, rc, f1, 100.0))
    log("  Reference on AIDev: checklist F1 0.67 (chronological), 0.80 (random), 0.21 (no unpinned-uses); warn on every PR 0.26")
    log("")
    log("DONE. Send me r6_mons_output.txt")
    open("r6_mons_output.txt", "w", encoding="utf-8").write("\n".join(OUT))

if MODE in ("all", "scan"):
    do_scan()
if MODE in ("all", "analyze"):
    do_analyze()