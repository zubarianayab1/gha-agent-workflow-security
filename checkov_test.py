import os, subprocess

d = sorted(os.listdir("scan_files"))[0]
path = os.path.join("scan_files", d, "after")
print("Testing on:", path)
r = subprocess.run(["py", "-3.12", "-m", "checkov.main", "-d", path, "--framework", "github_actions",
                    "-o", "json", "--quiet", "--skip-download"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
print("exit code:", r.returncode)
open("checkov_test.json", "w", encoding="utf-8").write(r.stdout)
print("STDOUT (first 2500 characters):")
print(r.stdout[:2500])
print("STDERR (first 600 characters):")
print(r.stderr[:600])