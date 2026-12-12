import pandas as pd
import pyarrow.parquet as pq

print("Loading PR table...")
pr = pd.read_parquet("pull_request.parquet",
    columns=["id", "number", "agent", "user", "state", "created_at", "merged_at", "repo_url"])

print("Loading commit details (this can take a minute)...")
cd = pq.read_table("pr_commit_details.parquet",
    columns=["pr_id", "sha", "filename", "status", "additions", "deletions"]).to_pandas()

is_wf = cd["filename"].str.startswith(".github/workflows/", na=False) & \
        cd["filename"].str.lower().str.endswith((".yml", ".yaml"), na=False)
wf = cd[is_wf].copy()

print()
print("Commit-detail rows:", len(cd))
print("Workflow-file rows:", len(wf))
print("Distinct PRs with workflow edits:", wf["pr_id"].nunique())

m = pr.merge(wf, left_on="id", right_on="pr_id", how="inner")
prs = m.drop_duplicates("id")
print()
print("AGENT PRs that edit a workflow file:", prs["id"].nunique(), "of", len(pr))
print("Distinct repositories:", prs["repo_url"].nunique())
print()
print("By agent:")
print(prs["agent"].value_counts().to_string())
print()
print("By state:")
print(prs["state"].value_counts().to_string())
print("Merged:", prs["merged_at"].notna().sum())
print()
print("File status in workflow rows:")
print(m["status"].value_counts().to_string())
g = m.groupby("id")["status"].agg(lambda s: set(s))
print()
print("PRs with at least one added workflow file:", sum("added" in x for x in g))
print("PRs with at least one modified workflow file:", sum("modified" in x for x in g))
print("PRs with ONLY added files:", sum(x == {"added"} for x in g))

print()
hp = pd.read_parquet("human_pull_request.parquet", columns=["state", "repo_url", "agent"])
print("HUMAN table rows:", len(hp))
print(hp["state"].value_counts().to_string())
print("Distinct repos in human table:", hp["repo_url"].nunique())
print("Values in human 'agent' column:", hp["agent"].value_counts(dropna=False).head(5).to_dict())