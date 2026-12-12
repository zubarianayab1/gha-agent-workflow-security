import os, sys, time
from collections import Counter
import pandas as pd

import pilot_scan as ps          # re-uses the tested scanning and matching code
from pilot_scan import api, scan_pair, diff, score

RESULTS = "scan_results.csv"
FINDINGS = "scan_findings.csv"
FINAL = {"ok", "no_modified_workflow", "gone", "file_missing", "scan_failed", "too_many_files"}
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else None

def pr_info(repo_url, number):
    """returns (base_sha, head_sha, merged_flag) or (None, None, code)"""
    r = api(repo_url + "/pulls/" + str(number))
    if r is None:
        return None, None, "network"
    if r.status_code in (404, 410, 451):
        return None, None, "gone"
    if r.status_code != 200:
        return None, None, "http_" + str(r.status_code)
    j = r.json()
    return j["base"]["sha"], j["head"]["sha"], "ok"

def pr_files(repo_url, number):
    """returns (list of (path, changes), code)"""
    files, page = [], 1
    while True:
        r = api(repo_url + "/pulls/" + str(number) + "/files", {"per_page": 100, "page": page})
        if r is None:
            return None, "network"
        if r.status_code in (404, 410, 451):
            return None, "gone"
        if r.status_code != 200:
            return None, "http_" + str(r.status_code)
        data = r.json()
        for f in data:
            fn = f.get("filename", "")
            if (fn.startswith(".github/workflows/") and fn.lower().endswith((".yml", ".yaml"))
                    and f.get("status") == "modified"):
                files.append((fn, int(f.get("changes", 0))))
        if len(data) < 100 or page >= 30:
            break
        page += 1
    return files, "ok"

def fetch(repo_url, path, sha):
    r = api(repo_url + "/contents/" + path, {"ref": sha}, raw=True)
    if r is None:
        return None, "network"
    if r.status_code in (404, 410, 451):
        return None, "missing"
    if r.status_code != 200:
        return None, "http_" + str(r.status_code)
    return r.content.decode("utf-8", errors="replace"), "ok"

def quarter(s):
    return pd.to_datetime(s, utc=True).dt.tz_convert(None).dt.to_period("Q").astype(str)

def build_queue():
    ae = pd.read_csv("agent_eligible.csv")
    nums = pd.read_parquet("pull_request.parquet", columns=["id", "number"])
    ae = ae.merge(nums, on="id", how="left").assign(group="agent")
    he = pd.read_csv("human_eligible.csv").assign(group="human", agent="Human")
    cols = ["id", "number", "repo_url", "created_at", "merged_at", "agent", "group"]
    q = pd.concat([ae[cols], he[cols]], ignore_index=True)
    q["quarter"] = quarter(q["created_at"])
    cells = q.groupby(["repo_url", "quarter"])["group"].nunique()
    both = set(cells[cells == 2].index)
    q["matched"] = [int((r, qq) in both) for r, qq in zip(q["repo_url"], q["quarter"])]
    q = q.sample(frac=1, random_state=42).sort_values("matched", ascending=False, kind="stable")
    return q

def append(path, rows):
    if not rows:
        return
    df = pd.DataFrame(rows)
    df.to_csv(path, mode="a", header=not os.path.exists(path), index=False)

def main():
    q = build_queue()
    done = set(pd.read_csv(RESULTS)["pr_id"]) if os.path.exists(RESULTS) else set()
    todo = q[~q["id"].isin(done)]
    if LIMIT:
        todo = todo.head(LIMIT)
    print("Queue:", len(q), "| already done:", len(done), "| to do now:", len(todo),
          "| matched-pool PRs first:", int(q["matched"].sum()))

    t0 = time.time()
    n = transient = 0
    stat = Counter()
    last_t = streak = 0
    for row in todo.itertuples(index=False):
        streak = streak + 1 if transient > last_t else 0
        last_t = transient
        if streak >= 15:
            print('Too many download problems in a row. Check your internet connection, then run again.')
            break
        base = {"pr_id": row.id, "group": row.group, "agent": row.agent,
                "repo": row.repo_url.replace("https://api.github.com/repos/", ""),
                "number": int(row.number), "quarter": row.quarter,
                "created_at": row.created_at, "merged": int(pd.notna(row.merged_at)),
                "matched": row.matched}
        b, h, code = pr_info(row.repo_url, row.number)
        if code != "ok":
            if code == "gone":
                append(RESULTS, [{**base, "status": "gone"}]); stat["gone"] += 1; n += 1
            else:
                transient += 1; print("  will retry later:", base["repo"], base["number"], code)
            continue
        files, code = pr_files(row.repo_url, row.number)
        if files is None:
            if code == "gone":
                append(RESULTS, [{**base, "status": "gone"}]); stat["gone"] += 1; n += 1
            else:
                transient += 1; print("  will retry later:", base["repo"], base["number"], code)
            continue
        if not files:
            append(RESULTS, [{**base, "status": "no_modified_workflow"}]); stat["no_modified_workflow"] += 1; n += 1
            continue

        added, removed, d_err, nfiles, lines, status, retry = Counter(), Counter(), 0, 0, 0, "ok", False
        for rel, changes in files:
            before, c1 = fetch(row.repo_url, rel, b)
            after, c2 = fetch(row.repo_url, rel, h)
            if "network" in (c1, c2) or any(c.startswith("http_") for c in (c1, c2)):
                retry = True; break
            if before is None or after is None:
                status = "file_missing"; continue
            rb = os.path.join("scan_files", str(row.id), "before")
            ra = os.path.join("scan_files", str(row.id), "after")
            for root, text in ((rb, before), (ra, after)):
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w", encoding="utf-8", newline="").write(text)
            res, st = scan_pair(rb, ra, rel)
            if res is None:
                status = "scan_failed"; continue
            fb, fa, eb, ea = res
            a, r_ = diff(fb, fa)
            added += a; removed += r_
            d_err += ea - eb; nfiles += 1; lines += changes
        if retry:
            transient += 1; print("  will retry later:", base["repo"], base["number"], "download problem"); continue
        if nfiles == 0:
            append(RESULTS, [{**base, "status": status}]); stat[status] += 1; n += 1
            continue
        frows = []
        for side, cnt in (("added", added), ("removed", removed)):
            for k, c in cnt.items():
                frows.append({"pr_id": row.id, "side": side, "file": k[0], "rule": k[1], "job": k[2],
                              "step": k[3], "severity": k[4], "n": c})
        append(FINDINGS, frows)
        append(RESULTS, [{**base, "status": status, "files_scanned": nfiles, "lines_changed": lines,
                          "added": sum(added.values()), "removed": sum(removed.values()),
                          "high_added": sum(c for k, c in added.items() if k[4] == "high"),
                          "medium_added": sum(c for k, c in added.items() if k[4] == "medium"),
                          "score": score(added) - score(removed), "delta_actionlint": d_err}])
        stat[status] += 1; n += 1
        if n % 25 == 0:
            mins = (time.time() - t0) / 60
            print("done", n, "this run |", dict(stat), "|", round(mins, 1), "min")
    print("Finished this run:", n, "PRs |", dict(stat), "| to retry next run:", transient)

if __name__ == "__main__":
    main()