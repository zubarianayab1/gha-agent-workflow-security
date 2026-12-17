"""
Pick a sample of modified workflow files from the Mons workflow-histories dataset and save the
before/after YAML in the same layout as scan_files.  Run inside C:\\AIDevV3 :
    py r6_mons_sample.py ext\\workflows.csv.gz.gz ext\\workflows.tar.gz.gz
Writes: ext_sample.csv, folder ext_scan\\<id>\\before\\... and \\after\\...   (no author names or emails are saved)
"""
import sys, os, re, gzip, tarfile
import numpy as np
import pandas as pd

csv_path, tar_path = sys.argv[1], sys.argv[2]
N_HUMAN, N_BOT, PER_REPO, SEED = 600, 400, 3, 42
T0, T1 = 1751328000, 1774483200          # 1 Jul 2025 to 26 Mar 2026 (epoch seconds), the period of the AIDev PRs
BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|bot@|noreply@github", re.I)
cols = ["repository", "commit_hash", "author_name", "author_email", "committed_date", "file_path",
        "file_hash", "previous_file_hash", "git_change_type", "valid_yaml", "probably_workflow"]


def open_any(path):
    try:
        f = gzip.open(path, "rb")
        if f.peek(2)[:2] == b"\x1f\x8b":
            f.close()
            return gzip.open(gzip.open(path, "rb"), "rb")
        return f
    except (OSError, EOFError):
        return open(path, "rb")


parts = []
with open_any(csv_path) as h:
    for ch in pd.read_csv(h, usecols=lambda c: c in cols, chunksize=500000, low_memory=False):
        ts = pd.to_numeric(ch["committed_date"], errors="coerce")
        ok = (ch["git_change_type"] == "M") & ch["file_hash"].notna() & ch["previous_file_hash"].notna() \
            & ch["valid_yaml"].astype(str).str.lower().eq("true") & ch["probably_workflow"].astype(str).str.lower().eq("true") \
            & (ch["file_hash"] != ch["previous_file_hash"]) & ts.between(T0, T1) \
            & ch["file_path"].fillna("").str.startswith(".github/workflows/")
        c = ch[ok].copy()
        c["bot"] = (c["author_name"].fillna("").str.contains(BOT) | c["author_email"].fillna("").str.contains(BOT)
                    | c["author_email"].fillna("").str.contains(BOT))
        c["ts"] = ts[ok]
        parts.append(c.drop(columns=["author_name", "author_email"]))
d = pd.concat(parts, ignore_index=True)
print("eligible modified workflow changes in the period: %d (bot-like %d, other %d)" % (len(d), d.bot.sum(), (~d.bot).sum()))

rng = np.random.default_rng(SEED)
picked = []
for isbot, n in ((False, N_HUMAN), (True, N_BOT)):
    g = d[d.bot == isbot].sample(frac=1.0, random_state=int(rng.integers(0, 10**6)))
    g = g.groupby("repository", sort=False).head(PER_REPO)        # at most 3 per repository
    g = g.head(n).copy()
    g["group"] = "bot" if isbot else "human"
    picked.append(g)
s = pd.concat(picked, ignore_index=True)
s["id"] = ["m%04d" % i for i in range(len(s))]
s["created_at"] = pd.to_datetime(s["ts"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
print("sample: %d changes (human %d, bot-like %d) from %d repositories" % (
    len(s), (s.group == "human").sum(), (s.group == "bot").sum(), s.repository.nunique()))

need = set(s.file_hash) | set(s.previous_file_hash)
store = {}
with open_any(tar_path) as h:
    tf = tarfile.open(fileobj=h, mode="r|")
    for m in tf:
        name = m.name.split("/")[-1]
        if m.isfile() and name in need:
            store[name] = tf.extractfile(m).read()
            if len(store) == len(need):
                break
print("files found in the archive: %d of %d" % (len(store), len(need)))

rows = []
for r in s.itertuples():
    b, a = store.get(r.previous_file_hash), store.get(r.file_hash)
    if b is None or a is None or len(a) > 300000 or len(b) > 300000:
        continue
    rel = re.sub(r'[<>:"|?*]', "_", r.file_path)
    for side, data in (("before", b), ("after", a)):
        p = os.path.join("ext_scan", r.id, side, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(data)
    rows.append(dict(id=r.id, repository=r.repository, commit_hash=r.commit_hash, group=r.group,
                     created_at=r.created_at, file_path=rel, file_hash=r.file_hash, previous_file_hash=r.previous_file_hash))
out = pd.DataFrame(rows)
out.to_csv("ext_sample.csv", index=False)
print("saved %d changes with both files to ext_sample.csv and ext_scan\\ (human %d, bot-like %d, repositories %d)" % (
    len(out), (out.group == "human").sum(), (out.group == "bot").sum(), out.repository.nunique()))
print("DONE. Send me this output.")