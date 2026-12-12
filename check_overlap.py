import pandas as pd
import pyarrow.parquet as pq

pr = pd.read_parquet("pull_request.parquet", columns=["id", "repo_url", "created_at"])
hp = pd.read_parquet("human_pull_request.parquet", columns=["id", "repo_url", "created_at", "state"])
cd = pq.read_table("pr_commit_details.parquet", columns=["pr_id", "filename"]).to_pandas()

is_wf = cd["filename"].str.startswith(".github/workflows/", na=False) & \
        cd["filename"].str.lower().str.endswith((".yml", ".yaml"), na=False)
wf_ids = set(cd[is_wf]["pr_id"])

agent = pr[pr["id"].isin(wf_ids)]
print("Example agent repo_url:", agent["repo_url"].iloc[0])
print("Example human repo_url:", hp["repo_url"].iloc[0])

agent_repos = set(agent["repo_url"])
human_repos = set(hp["repo_url"])
shared = agent_repos & human_repos

print()
print("Repos with agent workflow PRs:", len(agent_repos))
print("Repos in human table:", len(human_repos))
print("Shared repos:", len(shared))
print("Agent workflow PRs in shared repos:", agent["repo_url"].isin(shared).sum())
print("Human PRs in shared repos:", hp["repo_url"].isin(shared).sum())
print()
print("Agent PR dates:", agent["created_at"].min(), "to", agent["created_at"].max())
print("Human PR dates:", hp["created_at"].min(), "to", hp["created_at"].max())