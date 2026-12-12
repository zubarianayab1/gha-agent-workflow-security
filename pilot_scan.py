import os, re, sys, json, time, subprocess, sysconfig, csv
from collections import Counter
import pandas as pd
import requests
try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing. Run:  py -m pip install pyyaml")

TOKEN = os.environ.get("GITHUB_TOKEN")
if not TOKEN:
    sys.exit("No token found. In this window run:  set GITHUB_TOKEN=your_token")

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
SCRIPTS = sysconfig.get_path("scripts")
ZIZMOR = os.path.join(SCRIPTS, "zizmor.exe")
ACTIONLINT = os.path.join(SCRIPTS, "actionlint.exe")
WEIGHT = {"high": 5, "medium": 3}          # every other severity counts 1

session = requests.Session()
session.headers.update({"Authorization": "Bearer " + TOKEN,
                        "X-GitHub-Api-Version": "2022-11-28"})

def api(url, params=None, raw=False):
    headers = {"Accept": "application/vnd.github.raw+json" if raw
               else "application/vnd.github+json"}
    for attempt in range(6):
        try:
            r = session.get(url, params=params, headers=headers, timeout=60)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code in (403, 429) and r.headers.get("X-RateLimit-Remaining") == "0":
            reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
            print("Rate limit reached, waiting...")
            time.sleep(max(reset - time.time(), 0) + 5)
            continue
        if r.status_code >= 500:
            time.sleep(5 * (attempt + 1))
            continue
        time.sleep(0.1)
        return r
    return None

def pr_shas(repo_url, number):
    r = api(repo_url + "/pulls/" + str(number))
    if r is None or r.status_code != 200:
        return None
    j = r.json()
    return j["base"]["sha"], j["head"]["sha"]

def pr_modified_workflows(repo_url, number):
    files, page = [], 1
    while True:
        r = api(repo_url + "/pulls/" + str(number) + "/files", {"per_page": 100, "page": page})
        if r is None or r.status_code != 200:
            return None
        data = r.json()
        for f in data:
            fn = f.get("filename", "")
            if (fn.startswith(".github/workflows/") and fn.lower().endswith((".yml", ".yaml"))
                    and f.get("status") == "modified"):
                files.append(fn)
        if len(data) < 100 or page >= 10:
            break
        page += 1
    return files

def fetch_text(repo_url, path, sha):
    r = api(repo_url + "/contents/" + path, {"ref": sha}, raw=True)
    if r is None or r.status_code != 200:
        return None
    return r.content.decode("utf-8", errors="replace")

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout, r.stderr

def step_identity(doc, route, snippet):
    """Stable id of the step a finding points to: its name, else the action it uses
    (without the version), else its position among unnamed steps of the job."""
    try:
        if len(route) >= 4 and route[0] == "jobs" and route[2] == "steps":
            steps = doc["jobs"][route[1]]["steps"]
            step = steps[int(route[3])]
            if isinstance(step, dict):
                if step.get("name"):
                    return "name:" + str(step["name"]).strip()
                if step.get("uses"):
                    return "uses:" + str(step["uses"]).split("@")[0]
                if step.get("id"):
                    return "id:" + str(step["id"])
                k = 0
                for i, st in enumerate(steps[:int(route[3]) + 1]):
                    if isinstance(st, dict) and not (st.get("name") or st.get("uses") or st.get("id")):
                        k += 1
                return "run#" + str(k)
        elif len(route) >= 3 and route[0] == "jobs":
            return ""                      # finding on the job itself
        elif len(route) <= 2:
            return ""                      # finding on the workflow itself
    except Exception:
        pass
    # fallback: the text, with version numbers removed
    txt = " ".join(str(snippet).split())
    return "text:" + re.sub(r"@[^\s]+", "", txt)[:80]

def parse_zizmor(text, relpath, doc=None):
    data = json.loads(text) if text.strip() else []
    out = []
    for f in data:
        if f.get("ignored"):
            continue
        det = f.get("determinations", {}) or {}
        locs = f.get("locations") or []
        loc = next((l for l in locs if (l.get("symbolic") or {}).get("kind") == "Primary"),
                   locs[0] if locs else {})
        route = []
        for st in ((loc.get("symbolic") or {}).get("route") or {}).get("route", []):
            route.append(str(st.get("Key", st.get("Index", ""))))
        job = route[1] if len(route) > 1 and route[0] == "jobs" else ""
        snippet = ((loc.get("concrete") or {}).get("feature")) or ""
        out.append({"file": relpath,
                    "rule": f.get("ident", ""),
                    "severity": str(det.get("severity", "Unknown")).lower(),
                    "confidence": str(det.get("confidence", "Unknown")).lower(),
                    "job": job,
                    "step": step_identity(doc, route, snippet)})
    return out

def parse_actionlint(text):
    return json.loads(text) if text.strip() else []

def fkey(f):
    return (f["file"], f["rule"], f["job"], f["step"], f["severity"])

def diff(before, after):
    cb = Counter(fkey(f) for f in before)
    ca = Counter(fkey(f) for f in after)
    return ca - cb, cb - ca            # added, removed (identical findings counted separately)

def score(counter):
    return sum(WEIGHT.get(k[4], 1) * n for k, n in counter.items())

def scan_pair(root_b, root_a, rel):
    zb = run([ZIZMOR, "--offline", "--format", "json", os.path.join(root_b, rel)])
    za = run([ZIZMOR, "--offline", "--format", "json", os.path.join(root_a, rel)])
    lb = run([ACTIONLINT, "-format", "{{json .}}", os.path.join(root_b, rel)])
    la = run([ACTIONLINT, "-format", "{{json .}}", os.path.join(root_a, rel)])
    def load(root):
        try:
            return yaml.safe_load(open(os.path.join(root, rel), encoding="utf-8"))
        except Exception:
            return None
    try:
        fb = parse_zizmor(zb[1], rel, load(root_b))
        fa = parse_zizmor(za[1], rel, load(root_a))
        eb, ea = parse_actionlint(lb[1]), parse_actionlint(la[1])
    except json.JSONDecodeError:
        msg = (zb[2] + za[2] + lb[2] + la[2])[:300].replace("\n", " ")
        return None, "scan_failed: " + msg
    return (fb, fa, len(eb), len(ea)), "ok"

if __name__ == "__main__":
    ae = pd.read_csv("agent_eligible.csv")
    nums = pd.read_parquet("pull_request.parquet", columns=["id", "number"])
    ae = ae.merge(nums, on="id", how="left")
    he = pd.read_csv("human_eligible.csv")
    half = N // 2
    sample = pd.concat([ae.sample(half, random_state=42).assign(group="agent"),
                        he.sample(N - half, random_state=42).assign(group="human")])
    print("Pilot sample:", len(sample), "PRs")

    results, findings = [], []
    for row in sample.itertuples(index=False):
        base = {"pr_id": row.id, "group": row.group,
                "agent": getattr(row, "agent", "Human"),
                "repo": row.repo_url.replace("https://api.github.com/repos/", ""),
                "number": int(row.number)}
        shas = pr_shas(row.repo_url, row.number)
        files = pr_modified_workflows(row.repo_url, row.number) if shas else None
        if not shas or files is None:
            results.append({**base, "status": "api_failed"}); print(base["repo"], base["number"], "-> api_failed"); continue
        if not files:
            results.append({**base, "status": "no_modified_workflow"}); print(base["repo"], base["number"], "-> no modified workflow"); continue

        added_all, removed_all, d_err, nfiles, status = Counter(), Counter(), 0, 0, "ok"
        for rel in files:
            before = fetch_text(row.repo_url, rel, shas[0])
            after = fetch_text(row.repo_url, rel, shas[1])
            if before is None or after is None:
                status = "fetch_failed"; continue
            rb = os.path.join("pilot_files", str(row.id), "before")
            ra = os.path.join("pilot_files", str(row.id), "after")
            for root, text in ((rb, before), (ra, after)):
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w", encoding="utf-8", newline="").write(text)
            res, st = scan_pair(rb, ra, rel)
            if res is None:
                status = st; continue
            fb, fa, eb, ea = res
            a, r_ = diff(fb, fa)
            added_all += a; removed_all += r_
            d_err += ea - eb
            nfiles += 1
            for k, n in a.items():
                findings.append({"pr_id": row.id, "side": "added", "file": k[0], "rule": k[1], "job": k[2], "step": k[3], "severity": k[4], "n": n})
            for k, n in r_.items():
                findings.append({"pr_id": row.id, "side": "removed", "file": k[0], "rule": k[1], "job": k[2], "step": k[3], "severity": k[4], "n": n})
        if nfiles == 0:
            results.append({**base, "status": status}); print(base["repo"], base["number"], "->", status); continue
        s = score(added_all) - score(removed_all)
        high = sum(n for k, n in added_all.items() if k[4] == "high")
        results.append({**base, "status": status, "files_scanned": nfiles,
                        "added": sum(added_all.values()), "removed": sum(removed_all.values()),
                        "high_added": high, "score": s, "delta_actionlint": d_err})
        print(base["repo"], base["number"], "->", status, "| files", nfiles,
              "| added", sum(added_all.values()), "| removed", sum(removed_all.values()), "| score", s)

    pd.DataFrame(results).to_csv("pilot_results.csv", index=False)
    pd.DataFrame(findings).to_csv("pilot_findings.csv", index=False)
    print("Saved pilot_results.csv and pilot_findings.csv")