import pandas as pd
import pyarrow.parquet as pq

pr = pd.read_parquet("pull_request.parquet", columns=["id", "agent", "user"])
cd = pq.read_table("pr_commit_details.parquet",
                   columns=["pr_id", "sha", "author", "committer", "message", "filename"]).to_pandas()
wf = cd[cd["filename"].str.startswith(".github/workflows/", na=False)]
c = wf.drop_duplicates(["pr_id", "sha"]).merge(pr, left_on="pr_id", right_on="id")
c["merge"] = c["message"].str.match(r"(?i)^merge ", na=False)
print("workflow-touching commits:", len(c), "| merge-like:", int(c["merge"].sum()))
c["same"] = c["author"].str.lower() == c["user"].str.lower()
for agent, g in c[~c["merge"]].groupby("agent"):
    print("=====", agent, "| commits:", len(g), "| author equals PR user:", int(g["same"].sum()))
    print(g["author"].value_counts().head(6).to_string())
    print("PR users:", g["user"].value_counts().head(3).to_dict())