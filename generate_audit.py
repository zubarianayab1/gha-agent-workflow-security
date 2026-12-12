import os, json, html
import pandas as pd
try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML is missing. Run:  py -m pip install pyyaml")

RULES = ["unpinned-uses", "artipacked", "excessive-permissions", "template-injection", "self-repository"]
PER_RULE = 10
NOTE = {
 "unpinned-uses": "The action is referenced by a tag or branch (for example @v4 or @main), not by a full 40-character commit hash. Mark REAL if the 'uses' line has no 40-character hash.",
 "artipacked": "A checkout step does not set 'persist-credentials: false', so the repository token may stay on disk and leak through uploaded artifacts. Mark REAL if the checkout step has no persist-credentials: false.",
 "excessive-permissions": "The job or workflow has no explicit 'permissions:' block, or grants broad permissions such as write-all. Mark REAL if permissions are missing or broad.",
 "template-injection": "A run script contains a ${{ ... }} expression built from data that an outsider can control (PR title, branch name, issue text, comment, and so on). Mark REAL if such an expression is inside a run: script.",
 "self-repository": "See the zizmor documentation for this rule (link on the card). Mark REAL only if the described situation is really present.",
}

def step_context(doc, job, step_id):
    try:
        if not job:   # workflow-level
            keep = {"on": doc.get("on", doc.get(True)), "permissions": doc.get("permissions")}
            return {k: v for k, v in keep.items() if v is not None}
        j = doc["jobs"][job]
        if not step_id:
            return {k: v for k, v in j.items() if k != "steps"}
        steps = j.get("steps", [])
        kind, _, val = step_id.partition(":") if ":" in step_id else (step_id.split("#")[0], "", step_id.split("#")[-1])
        k = 0
        for st in steps:
            if not isinstance(st, dict):
                continue
            if kind == "name" and str(st.get("name", "")).strip() == val: return st
            if kind == "uses" and str(st.get("uses", "")).split("@")[0] == val: return st
            if kind == "id" and str(st.get("id", "")) == val: return st
            if kind == "run" and not (st.get("name") or st.get("uses") or st.get("id")):
                k += 1
                if str(k) == val: return st
        return {"(step not found)": step_id}
    except Exception:
        return {"(could not read the file)": ""}

def context_text(pr_id, side, rel, job, step_id):
    folder = "after" if side == "added" else "before"
    path = os.path.join("scan_files", str(pr_id), folder, rel)
    try:
        doc = yaml.safe_load(open(path, encoding="utf-8"))
        txt = yaml.dump(step_context(doc, job, step_id), sort_keys=False, allow_unicode=True)
    except Exception:
        txt = "(file not available)"
    return txt[:900]

def main():
    res = pd.read_csv("scan_results.csv")
    f = pd.read_csv("scan_findings.csv")
    excl = set(pd.read_csv("flagged_human_prs.csv").pr_id) if os.path.exists("flagged_human_prs.csv") else set()
    f = f[(f.side == "added") & ~f.pr_id.isin(excl)].merge(res[["pr_id", "repo", "number", "group", "agent"]], on="pr_id")
    parts = []
    for rule in RULES:
        g = f[f.rule == rule]
        parts.append(g.sample(min(PER_RULE, len(g)), random_state=42))
    s = pd.concat(parts).sample(frac=1, random_state=7).reset_index(drop=True)
    cards = []
    for i, r in enumerate(s.itertuples(), 1):
        ctx = context_text(r.pr_id, r.side, r.file, "" if pd.isna(r.job) else r.job, "" if pd.isna(r.step) else r.step)
        cards.append({"n": i, "rule": r.rule, "sev": r.severity, "who": ("Human" if r.group == "human" else r.agent),
                      "link": f"https://github.com/{r.repo}/pull/{r.number}/files", "repo": f"{r.repo} #{r.number}",
                      "file": r.file, "job": "" if pd.isna(r.job) else r.job, "step": "" if pd.isna(r.step) else r.step,
                      "note": NOTE.get(r.rule, "See the zizmor documentation (link on the card)."),
                      "doc": "https://docs.zizmor.sh/audits/#" + r.rule, "ctx": ctx, "pr_id": int(r.pr_id)})
    json.dump(cards, open("audit_sample.json", "w"))
    body = []
    for c in cards:
        body.append(f'''<div class="card"><h3>#{c["n"]} &nbsp; {html.escape(c["rule"])} <span class="sev">({html.escape(c["sev"])})</span></h3>
<p><b>PR:</b> <a href="{c["link"]}" target="_blank">{html.escape(c["repo"])}</a> &nbsp; <b>Author:</b> {html.escape(str(c["who"]))}<br>
<b>File:</b> {html.escape(c["file"])} &nbsp; <b>Job:</b> {html.escape(c["job"]) or "(workflow level)"} &nbsp; <b>Step:</b> {html.escape(c["step"]) or "(none)"}</p>
<pre>{html.escape(c["ctx"])}</pre>
<p class="note"><b>What to check:</b> {html.escape(c["note"])} <a href="{c["doc"]}" target="_blank">rule documentation</a></p>
<label><input type="radio" name="q{c["n"]}" value="Y"> Real issue</label>
<label><input type="radio" name="q{c["n"]}" value="N"> False alarm</label>
<label><input type="radio" name="q{c["n"]}" value="?"> Can't tell</label></div>''')
    rules_js = json.dumps([c["rule"] for c in cards])
    page = f'''<!doctype html><html><head><meta charset="utf-8"><title>Manual check of 50 findings</title>
<style>body{{font-family:Arial,sans-serif;max-width:900px;margin:20px auto;padding:0 12px}}
.card{{border:1px solid #bbb;border-radius:6px;padding:10px 14px;margin:14px 0}}
pre{{background:#f4f4f4;padding:8px;overflow:auto;white-space:pre-wrap}} .sev{{color:#a00;font-weight:normal}}
.note{{font-size:14px;color:#333}} label{{margin-right:18px}} button{{font-size:16px;padding:8px 16px}}
#out{{width:100%;height:120px}}</style></head><body>
<h2>Manual check of {len(cards)} findings</h2>
<p>For each card: open the PR link, look at the YAML shown, and decide whether the warning describes a real issue. Take your time; this is the validity check for the scanner.</p>
{"".join(body)}
<hr><button onclick="done()">Finish and copy my answers</button>
<p>Answered: <span id="cnt">0</span> of {len(cards)}</p>
<textarea id="out" readonly></textarea>
<script>
var rules={rules_js};
function done(){{var s=[];var n=0;for(var i=1;i<={len(cards)};i++){{var v=document.querySelector('input[name=q'+i+']:checked');s.push(i+':'+rules[i-1]+':'+(v?v.value:'-'));if(v)n++;}}
document.getElementById('cnt').innerText=n;var t=s.join('\\n');var o=document.getElementById('out');o.value=t;o.select();
try{{document.execCommand('copy');}}catch(e){{}}}}
document.addEventListener('change',function(){{var n=0;for(var i=1;i<={len(cards)};i++){{if(document.querySelector('input[name=q'+i+']:checked'))n++;}}document.getElementById('cnt').innerText=n;}});
</script></body></html>'''
    open("audit.html", "w", encoding="utf-8").write(page)
    print("Wrote audit.html with", len(cards), "findings. Rules:", s.rule.value_counts().to_dict())

if __name__ == "__main__":
    main()