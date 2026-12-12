import os, requests, time
h = {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
     "Accept": "application/vnd.github+json"}
r = requests.get("https://api.github.com/rate_limit", headers=h, timeout=30)
print("rate limit:", r.status_code, r.json().get("resources", {}).get("core"))
for u in ["https://api.github.com/repos/oven-sh/bun/pulls/16091/files?per_page=100",
          "https://api.github.com/repos/antiwork/shortest/pulls/230/files?per_page=100",
          "https://api.github.com/repos/dotnet/docs/pulls/44125/files?per_page=100"]:
    t = time.time()
    try:
        r = requests.get(u, headers=h, timeout=60)
        print(u.split("repos/")[1][:40], r.status_code, round(time.time() - t, 1), "s",
              r.text[:150].replace("\n", " "))
    except Exception as e:
        print(u.split("repos/")[1][:40], "EXCEPTION", type(e).__name__, str(e)[:150])