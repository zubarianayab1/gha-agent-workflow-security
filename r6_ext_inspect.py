"""
Read-only look at the Mons workflow-histories files. Run inside C:\\AIDevV3 :
    py r6_ext_inspect.py ext\\workflows.csv.gz.gz ext\\workflows.tar.gz.gz
Writes r6_ext_inspect_output.txt. It does NOT print author names or emails.
"""
import sys, gzip, tarfile, re
import pandas as pd

OUT = []
def log(s=""):
    print(s); OUT.append(str(s))

def open_any(path):
    """Open a file that may be gzip, double gzip, or already plain."""
    try:
        f = gzip.open(path, "rb")
        head = f.peek(2)[:2]
        if head == b"\x1f\x8b":
            f.close()
            return gzip.open(gzip.open(path, "rb"), "rb")
        return f
    except (OSError, EOFError):
        return open(path, "rb")

csv_path, tar_path = sys.argv[1], sys.argv[2]
cols = ["repository", "commit_hash", "author_name", "author_email", "committed_date", "file_path",
        "file_hash", "previous_file_hash", "git_change_type", "valid_yaml", "probably_workflow", "valid_workflow"]
BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|bot@|noreply@github", re.I)

log("CSV: " + csv_path)
tot = 0; chg = {}; vy = pd.Series(dtype=int); modok = 0; bots = 0; repos = set()
dmin = None; dmax = None; first = None
with open_any(csv_path) as h:
    for ch in pd.read_csv(h, usecols=lambda c: c in cols, chunksize=500000, low_memory=False):
        if first is None:
            first = ch.drop(columns=["author_name", "author_email"], errors="ignore").head(3)
            log("  columns found: " + ", ".join(ch.columns))
        tot += len(ch)
        for k, v in ch["git_change_type"].value_counts().items():
            chg[k] = chg.get(k, 0) + int(v)
        ok = (ch["git_change_type"] == "M") & ch["file_hash"].notna() & ch["previous_file_hash"].notna() \
             & ch["valid_yaml"].astype(str).str.lower().eq("true") & ch["probably_workflow"].astype(str).str.lower().eq("true")
        modok += int(ok.sum())
        isbot = ch["author_name"].fillna("").str.contains(BOT) | ch["author_email"].fillna("").str.contains(BOT)
        bots += int((ok & isbot).sum())
        repos.update(ch["repository"].dropna().unique())
        d = pd.to_datetime(ch["committed_date"], errors="coerce", utc=True)
        if d.notna().any():
            dmin = d.min() if dmin is None else min(dmin, d.min())
            dmax = d.max() if dmax is None else max(dmax, d.max())
log("  rows: %d | repositories: %d" % (tot, len(repos)))
log("  change types: " + str(chg))
log("  usable modifications (M, valid yaml, workflow, both hashes): %d, of which bot-like authors: %d" % (modok, bots))
log("  commit dates: %s to %s" % (dmin, dmax))
log("  first rows (no author fields):")
log(first.to_string())
log("")
log("TAR: " + tar_path)
with open_any(tar_path) as h:
    tf = tarfile.open(fileobj=h, mode="r|")
    for i, m in enumerate(tf):
        log("  member %d: %s (%d bytes)" % (i, m.name, m.size))
        if i >= 9:
            break
log("DONE. Send me r6_ext_inspect_output.txt")
open("r6_ext_inspect_output.txt", "w", encoding="utf-8").write("\n".join(OUT))