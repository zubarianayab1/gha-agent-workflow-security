import os, csv, json, sys

folder = os.getcwd()
out = []

def log(s=""):
    print(s)
    out.append(str(s))

log("Folder: " + folder)
log("")
for root, dirs, files in os.walk(folder):
    # go only two levels deep
    if root[len(folder):].count(os.sep) > 1:
        continue
    for name in sorted(files):
        low = name.lower()
        if not low.endswith((".csv", ".json", ".jsonl", ".txt", ".py", ".parquet")):
            continue
        path = os.path.join(root, name)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        log("FILE: " + os.path.relpath(path, folder) + "  (" + str(size) + " bytes)")
        try:
            if low.endswith(".csv"):
                with open(path, newline="", encoding="utf-8", errors="replace") as f:
                    r = csv.reader(f)
                    header = next(r, [])
                    log("  columns: " + ", ".join(header))
                    for i, row in enumerate(r):
                        if i >= 2:
                            break
                        log("  row" + str(i + 1) + ": " + " | ".join(x[:40] for x in row))
            elif low.endswith(".json"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    log("  keys: " + ", ".join(list(d.keys())[:30]))
                elif isinstance(d, list) and d:
                    log("  list of " + str(len(d)))
                    if isinstance(d[0], dict):
                        log("  keys: " + ", ".join(list(d[0].keys())[:30]))
            elif low.endswith(".jsonl"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    first = json.loads(f.readline())
                if isinstance(first, dict):
                    log("  keys: " + ", ".join(list(first.keys())[:30]))
            elif low.endswith(".txt"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    for i, line in enumerate(f):
                        if i >= 3:
                            break
                        log("  " + line.rstrip()[:120])
        except Exception as e:
            log("  (could not read: " + str(e)[:80] + ")")
        log("")

with open("r6_inspect_output.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(out))
log("Saved r6_inspect_output.txt")