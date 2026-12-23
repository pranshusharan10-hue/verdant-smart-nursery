# Verdant QA Suite (Section A)

One-command PowerShell runner using an **isolated** Docker Compose project (`verdant-qa`) with separate broker, network, throwaway volume (`verdant-qa_nursery_data`), and loopback ports (`28000` API, `25173` Web). Your running `smart-nursery` stack, `.env`, and `nursery_data` volume are never touched.

## Commands
- Full suite (unit tests + frontend build + isolated Compose + all Playwright specs):
  ```powershell
  .\qa\run-qa.ps1
  ```
- Quick repeatable subset (`@quick`):
  ```powershell
  .\qa\run-qa.ps1 -Suite quick
  ```
- Keep the isolated QA stack running afterward for inspection:
  ```powershell
  .\qa\run-qa.ps1 -KeepStack
  ```
- Skip unit tests and frontend rebuild when iterating on specs:
  ```powershell
  .\qa\run-qa.ps1 -SkipUnit -SkipBuild
  ```

Raw traces, screenshots on failure, HTML report, JSON results, and logs are saved under `qa/artifacts/` (ignored via `qa/.gitignore`).
