# gha-agent-workflow-security# Security Findings in AI-Agent-Authored GitHub Actions Workflow Changes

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
