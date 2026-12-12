import subprocess, sysconfig, os

sc = sysconfig.get_path("scripts")
folder = r"C:\AIDevV3\scantest\.github\workflows"
os.makedirs(folder, exist_ok=True)
path = os.path.join(folder, "test.yml")

wf = """name: test
on: pull_request_target
permissions: write-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: someuser/some-action@main
      - run: echo "${{ github.event.pull_request.title }}"
"""
open(path, "w", encoding="utf-8").write(wf)

for exe, args in [("zizmor.exe", ["--format", "json", path]),
                  ("actionlint.exe", ["-format", "{{json .}}", path])]:
    r = subprocess.run([os.path.join(sc, exe)] + args, capture_output=True, text=True)
    print("=====", exe, "exit code:", r.returncode)
    print("STDOUT:", r.stdout[:1800])
    print("STDERR:", r.stderr[:600])