import pandas as pd
import pyarrow.parquet as pq

def quarter(s):
    return pd.to_datetime(s, utc=True).dt.tz_convert(None).dt.to_period("Q").astype(str)

# ---------- humans ----------
h = pd.read_csv("human_pr_files.csv")
print("Human rows checked:", len(h))
print(h["status"].value_counts().to_string())
hw = h[h["has_workflow"] == 1].copy()
hw["sts"] = hw["workflow_files"].apply(
    lambda s: set(x.rsplit("|", 1)[-1] for x in str(s).split(";") if x))
hw["has_mod"] = hw["sts"].apply(lambda s: "modified" in s)
print()
print("Human PRs with workflow edits:", len(hw))
print("  with at least one MODIFIED file:", int(hw["has_mod"].sum()))
print("  with ONLY added/removed/renamed files:", int((~hw["has_mod"]).sum()))

hp = pd.read_parquet("human_pull_request.parquet", columns=["id", "merged_at"])
hw = hw.merge(hp, on="id", how="left")
he = hw[hw["has_mod"]].copy()
he["quarter"] = quarter(he["created_at"])
print("Human ELIGIBLE (modified):", len(he), "| merged:", int(he["merged_at"].notna().sum()),
      "| repos:", he["repo_url"].nunique())

# ---------- agents ----------
pr = pd.read_parquet("pull_request.parquet",
                     columns=["id", "agent", "state", "created_at", "merged_at", "repo_url"])
cd = pq.read_table("pr_commit_details.parquet",
                   columns=["pr_id", "filename", "status"]).to_pandas()
is_wf = cd["filename"].str.startswith(".github/workflows/", na=False) & \
        cd["filename"].str.lower().str.endswith((".yml", ".yaml"), na=False)
mod_ids = set(cd[is_wf & (cd["status"] == "modified")]["pr_id"])
del cd
ae = pr[pr["id"].isin(mod_ids) & (pr["state"] == "closed")].copy()
ae["quarter"] = quarter(ae["created_at"])
print()
print("Agent ELIGIBLE (closed, modified):", len(ae), "| merged:", int(ae["merged_at"].notna().sum()),
      "| repos:", ae["repo_url"].nunique())
print(ae["agent"].value_counts().to_string())

# ---------- how concentrated are the humans? ----------
print()
print("Top 5 repos by human eligible PRs:")
print(he["repo_url"].str.replace("https://api.github.com/repos/", "").value_counts().head(5).to_string())

# ---------- matching potential ----------
shared = set(he["repo_url"]) & set(ae["repo_url"])
print()
print("Repos with BOTH eligible agent and human PRs:", len(shared))
print("  agent PRs in those repos:", int(ae["repo_url"].isin(shared).sum()))
print("  human PRs in those repos:", int(he["repo_url"].isin(shared).sum()))
ka = ae.groupby(["repo_url", "quarter"]).size()
kh = he.groupby(["repo_url", "quarter"]).size()
both = ka.index.intersection(kh.index)
print("Repo+quarter cells with both groups:", len(both))
print("  agent PRs in those cells:", int(ka.loc[both].sum()))
print("  human PRs in those cells:", int(kh.loc[both].sum()))
print()
print("Human by quarter:", he["quarter"].value_counts().sort_index().to_dict())
print("Agent by quarter:", ae["quarter"].value_counts().sort_index().to_dict())

he.to_csv("human_eligible.csv", index=False)
ae.to_csv("agent_eligible.csv", index=False)
print()
print("Saved human_eligible.csv and agent_eligible.csv")