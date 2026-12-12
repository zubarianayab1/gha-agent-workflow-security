import pandas as pd

# Agents whose own commits carry a recognisable account name
AGENT_AUTHORS = {"Copilot": {"copilot"},
                 "Devin": {"devin-ai-integration[bot]"},
                 "Cursor": {"cursoragent"}}

def flag_tier2(commits):
    """commits: one row per commit that touches a workflow file; columns pr_id, agent, author, message.
    A PR is Tier 2 (hybrid) if a non-merge workflow commit was made by a human.
    Only decidable for agents in AGENT_AUTHORS."""
    c = commits.copy()
    c["is_merge"] = c["message"].fillna("").str.match(r"(?i)^merge ")
    c["author_l"] = c["author"].fillna("").str.lower()
    def human(row):
        names = AGENT_AUTHORS.get(row["agent"])
        if names is None:
            return False
        return (row["author_l"] not in names) and (not row["author_l"].endswith("[bot]"))
    c["human_edit"] = c.apply(human, axis=1) & ~c["is_merge"]
    g = c.groupby(["pr_id", "agent"]).agg(n_workflow_commits=("is_merge", lambda s: int((~s).sum())),
                                          n_human_commits=("human_edit", "sum")).reset_index()
    g["determinable"] = g["agent"].isin(AGENT_AUTHORS.keys()).astype(int)
    g["tier2"] = (g["n_human_commits"] > 0).astype(float)
    g.loc[g["determinable"] == 0, "tier2"] = float("nan")
    return g

if __name__ == "__main__":
    import pyarrow.parquet as pq
    pr = pd.read_parquet("pull_request.parquet", columns=["id", "agent"])
    cd = pq.read_table("pr_commit_details.parquet",
                       columns=["pr_id", "sha", "author", "message", "filename"]).to_pandas()
    wf = cd[cd["filename"].str.startswith(".github/workflows/", na=False)]
    c = wf.drop_duplicates(["pr_id", "sha"]).merge(pr, left_on="pr_id", right_on="id")
    flags = flag_tier2(c)
    flags.to_csv("tier2_flags.csv", index=False)
    print("Saved tier2_flags.csv")
    print()
    summ = flags.groupby("agent").agg(PRs=("pr_id", "nunique"), determinable=("determinable", "max"),
                                      tier2_PRs=("tier2", "sum"))
    print(summ.to_string())
    print()
    print("(tier2_PRs is only meaningful where determinable = 1)")