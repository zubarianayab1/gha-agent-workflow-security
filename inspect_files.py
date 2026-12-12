import pyarrow.parquet as pq

for name in ["pull_request", "human_pull_request", "pr_commit_details"]:
    f = pq.ParquetFile(name + ".parquet")
    print("=====", name, "rows:", f.metadata.num_rows)
    for field in f.schema_arrow:
        print("  ", field.name, "-", field.type)