import os, json, time, subprocess
import pandas as pd

CHUNK = 40                                   # PR folders per Checkov call
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")   # read and write UTF-8, not the Windows default
KEEP = ("check_id", "check_name", "file_abs_path", "file_path", "resource", "job", "file_line_range")

def parse_docs(text):
    """Checkov prints one JSON report per -d folder, one after another: read them all."""
    dec = json.JSONDecoder(); i = 0; n = len(text); docs = []
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        obj, i = dec.raw_decode(text, i)
        docs.append(obj)
    return docs

def flatten(docs):
    """merge the reports and remove exact duplicates (a report may repeat the results of earlier folders)"""
    fc, pe, ver, seen, raw = [], [], "?", set(), 0
    for d in docs:
        for it in (d if isinstance(d, list) else [d]):
            if not isinstance(it, dict) or it.get("check_type") != "github_actions":
                continue
            res = it.get("results") or {}
            for c in res.get("failed_checks") or []:
                raw += 1
                rec = {k: c.get(k) for k in KEEP}
                key = (rec["file_abs_path"], rec["check_id"], rec["resource"],
                       tuple(rec["job"] or []), tuple(rec["file_line_range"] or []))
                if key in seen:
                    continue
                seen.add(key); fc.append(rec)
            for p in res.get("parsing_errors") or []:
                if p not in pe:
                    pe.append(p)
            ver = (it.get("summary") or {}).get("checkov_version", ver)
    return {"check_type": "github_actions",
            "results": {"failed_checks": fc, "parsing_errors": pe},
            "summary": {"checkov_version": ver, "parsing_errors": len(pe), "raw_failed_checks": raw}}

if __name__ == "__main__":
    res = pd.read_csv("scan_results.csv")
    ok = res[res.status == "ok"]
    if os.path.exists("flagged_human_prs.csv"):
        ok = ok[~ok.pr_id.isin(set(pd.read_csv("flagged_human_prs.csv").pr_id))]
    ids = [str(i) for i in ok.sort_values("matched", ascending=False, kind="stable").pr_id
           if os.path.isdir(os.path.join("scan_files", str(i)))]
    os.makedirs("checkov_out", exist_ok=True)
    nchunks = (len(ids) + CHUNK - 1) // CHUNK
    print("PRs to scan:", len(ids), "| batches of", CHUNK, "->", nchunks, "batches")
    t0 = time.time(); fails = 0

    for n in range(nchunks):
        out = os.path.join("checkov_out", f"chunk_{n:03d}.json")
        if os.path.exists(out + ".ids"):
            continue                               # already done in an earlier run
        dirs = ids[n * CHUNK:(n + 1) * CHUNK]
        cmd = ["py", "-3.12", "-m", "checkov.main"]
        for d in dirs:
            cmd += ["-d", os.path.join("scan_files", d)]
        cmd += ["--framework", "github_actions", "-o", "json", "--quiet", "--skip-download"]
        t = time.time()
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)
        try:
            docs = parse_docs(r.stdout)
            if not docs:
                raise ValueError("no JSON output")
            flat = flatten(docs)
            json.dump(flat, open(out, "w", encoding="utf-8"))
            open(out + ".ids", "w").write("\n".join(dirs))
            fails = 0
            print(f"batch {n + 1}/{nchunks} done in {time.time() - t:.0f} s | reports {len(docs)} | "
                  f"failed checks raw {flat['summary']['raw_failed_checks']} -> unique {len(flat['results']['failed_checks'])} | total {(time.time() - t0) / 60:.1f} min", flush=True)
        except Exception as e:
            fails += 1
            print(f"batch {n + 1}/{nchunks} FAILED (exit code {r.returncode}): {e}")
            print("  output starts with:", r.stdout[:300].replace("\n", " "))
            print("  output ends with:  ", r.stdout[-300:].replace("\n", " "))
            print("  error text ends with:", r.stderr[-300:].replace("\n", " "))
            if fails >= 3:
                print("Three failures in a row. Stopping; send me the messages above.")
                break
    print("Finished. You can run: py checkov_analysis.py")