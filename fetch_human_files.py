import os, sys, time, csv
import pandas as pd
import pyarrow.parquet as pq
import requests

TOKEN = os.environ.get("GITHUB_TOKEN")
if not TOKEN:
    sys.exit("No token found. In this window run:  set GITHUB_TOKEN=your_token")

limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
OUT = "human_pr_files.csv"
FINAL = {"ok", "truncated", "http_404", "http_410", "http_451"}

# keep only final results; failed checks are removed so they get redone
if os.path.exists(OUT):
    old = pd.read_csv(OUT)
    keep = old[old["status"].isin(FINAL)]
    print("Existing rows:", len(old), "| kept:", len(keep), "| will redo:", len(old) - len(keep))
    keep.to_csv(OUT, index=False)
    done = set(keep["id"])
else:
    done = set()

print("Loading data (about a minute)...")
pr = pd.read_parquet("pull_request.parquet", columns=["id", "repo_url"])
cd = pq.read_table("pr_commit_details.parquet", columns=["pr_id", "filename"]).to_pandas()
is_wf = cd["filename"].str.startswith(".github/workflows/", na=False) & \
        cd["filename"].str.lower().str.endswith((".yml", ".yaml"), na=False)
agent_repos = set(pr[pr["id"].isin(set(cd[is_wf]["pr_id"]))]["repo_url"])
del cd

hp = pd.read_parquet("human_pull_request.parquet",
                     columns=["id", "number", "repo_url", "state", "created_at"])
todo = hp[hp["repo_url"].isin(agent_repos) & (hp["state"] == "closed")].sort_values("id")
todo = todo[~todo["id"].isin(done)]
if limit:
    todo = todo.head(limit)
print("Human PRs to check now:", len(todo), "| already done:", len(done))

session = requests.Session()
session.headers.update({
    "Authorization": "Bearer " + TOKEN,
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
})
last_error = ""

def wait_for_reset(r):
    reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
    wait = max(reset - time.time(), 0) + 5
    print("Rate limit reached. Waiting about", int(wait / 60) + 1, "minutes...")
    time.sleep(wait)

def get(url, params=None):
    global last_error
    for attempt in range(6):
        try:
            r = session.get(url, params=params, timeout=60)
        except requests.RequestException as e:
            last_error = type(e).__name__
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code in (403, 429) and r.headers.get("X-RateLimit-Remaining") == "0":
            wait_for_reset(r)
            continue
        if r.status_code >= 500:
            last_error = "http_" + str(r.status_code)
            time.sleep(5 * (attempt + 1))
            continue
        rem = r.headers.get("X-RateLimit-Remaining")
        if rem is not None and int(rem) < 3:
            wait_for_reset(r)
        return r
    return None

def check(row):
    url = row.repo_url + "/pulls/" + str(row.number) + "/files"
    found = []
    page = 1
    status = "ok"
    while True:
        r = get(url, {"per_page": 100, "page": page})
        if r is None:
            return [], None
        if r.status_code != 200:
            return [], "http_" + str(r.status_code)
        data = r.json()
        for f in data:
            fn = f.get("filename", "")
            if fn.startswith(".github/workflows/") and fn.lower().endswith((".yml", ".yaml")):
                found.append(fn + "|" + f.get("status", ""))
        if len(data) < 100:
            break
        page += 1
        if page > 10:
            status = "truncated"
            break
    return found, status

new_file = not os.path.exists(OUT)
n = hits = failed = consecutive = 0
with open(OUT, "a", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    if new_file:
        w.writerow(["id", "number", "repo_url", "created_at", "has_workflow", "workflow_files", "status"])
    for row in todo.itertuples(index=False):
        found, status = check(row)
        if status is None:
            failed += 1
            consecutive += 1
            print("  could not check PR", row.number, "in", row.repo_url.split("repos/")[1], "->", last_error)
            if consecutive >= 15:
                print("Too many failures in a row. Check your internet connection, then run again.")
                break
            continue
        consecutive = 0
        w.writerow([row.id, row.number, row.repo_url, row.created_at,
                    int(len(found) > 0), ";".join(found), status])
        fh.flush()
        n += 1
        hits += int(len(found) > 0)
        if n % 25 == 0:
            print("checked", n, "| with workflow edits so far:", hits)
        time.sleep(0.1)

print("Done. Checked", n, "| with workflow edits:", hits, "| could not check:", failed)
if failed:
    print("The failed ones were NOT saved, so the next run will try them again.")