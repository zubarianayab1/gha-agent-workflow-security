# gha-agent-workflow-security

## Security Findings in AI-Agent-Authored GitHub Actions Workflow Changes

Scripts and results for the paper "Security Findings in AI-Agent-Authored GitHub Actions Workflow Changes: A Comparative Empirical Study of Agent and Human Edits" by Zubaria Nayab (NUST College of E&ME).

Data: AIDev v3, DOI 10.5281/zenodo.16919272 (download it separately).
Tools: zizmor 1.33.1, actionlint 1.7.12, Checkov 3.4.12.

## Run order

1. fetch_human_files.py, eligibility.py : find eligible human and agent PRs
2. full_scan.py : scan each PR before and after with zizmor and actionlint
3. tier2.py, validate_labels.py : find human-edited agent PRs, check bot labels
4. analysis.py : main statistics (analysis_output.txt)
5. analysis_before.py : same, with bot PRs kept (analysis_output_before.txt)
6. checklist.py : pre-merge checklist (checklist_output.txt)
7. run_checkov.py, checkov_analysis.py : Checkov comparison (checkov_output.txt)
8. generate_audit.py : sample for the manual check of 50 findings

## Result files

- analysis_output.txt, analysis_output_before.txt, checklist_output.txt, checkov_output.txt : output of the scripts above
- scan_results.csv : one row per scanned PR
- scan_findings.csv : findings added and removed by each PR
- tier2_flags.csv : agent PRs that later received human workflow edits
- flagged_human_prs.csv : human-labelled PRs that were bots or agent-signed
- checkov_flags.csv : Checkov failed checks added or removed per PR
- manual_audit_results.txt : author's judgments for the 50 audited findings
  (Y = real issue, N = false alarm, ? = unclear)

## Other scripts

pilot_scan.py (also used by full_scan.py), diag.py, inspect_authors.py,
inspect_files.py, count_workflow_prs.py, check_overlap.py, scantest.py and
checkov_test.py are helper and test scripts.

## Notes

Set the environment variable GITHUB_TOKEN to a GitHub access token before
running the scripts that call the GitHub API. The data files (.parquet) and the
scanned workflow files are not included because of their size.
## R-6 additions

Run order for the revision:
- r6_inspect.py : inspect the data used for the revision (output: r6_inspect_output.txt)
- r6_extra_analysis.py : repository-clustered odds ratios (Mantel-Haenszel, bootstrap), step-rename check, and Checkov, actionlint and ML baselines on the same test split (output: r6_extra_output.txt)
- r6_semgrep_replication.py : Semgrep (p/github-actions) run on the same before/after files, and the approach of reference [18] (output: r6_semgrep_output.txt; raw results are not included because of their size)
- r6_ext_inspect.py, r6_mons_sample.py, r6_mons_run.py : frozen checklist on a second public dataset, the Workflow Histories dataset (Cardoen, Mens, Decan), Zenodo record 20340547, version 2026-05-22 (download it separately; outputs: r6_ext_inspect_output.txt, r6_mons_output.txt; sample and results: ext_sample.csv, ext_findings.csv, ext_results.csv)

R-6 result and audit files:
- agent_eligible.csv, human_eligible.csv, human_pr_files.csv, agent_label_evidence.csv : eligible PRs and label evidence
- pilot_results.csv, pilot_findings.csv : pilot scan
- checkov_all.json : raw Checkov results
- audit.html, audit_sample.json : the 50 audited findings
- manual_audit_results_blind.txt : author's blind round
- manual_audit_rater2.txt, manual_audit_rater3.txt : two independent peer raters (anonymised)
  
In ext_sample.csv and ext_results.csv, group = human means "not bot-like" (not verified as human), and group = bot means bot-like author

Scanner versions: zizmor 1.33.1 (offline mode), actionlint 1.7.12, Checkov 3.4.12 (Python 3.12), Semgrep 1.189.0 with the registry rule set p/github-actions.
