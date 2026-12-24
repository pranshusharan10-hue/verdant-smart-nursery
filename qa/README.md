# Verdant automated checks

One-command PowerShell runner using an **isolated** Docker Compose project (`verdant-qa`) with separate broker, network, throwaway volume (`verdant-qa_nursery_data`), and loopback ports (`28000` API, `25173` Web). Your running `smart-nursery` stack, `.env`, and `nursery_data` volume are never touched.

## First run from the repository root

```powershell
.\qa\verify-release.ps1
```

This installs the locked frontend and test packages and all three browser engines. It uses a fresh project name and the QA ports above. Chromium runs every case. Firefox and WebKit run the critical subset. The automated accessibility scan runs only in Chromium. Run one suite at a time on these ports. The alert pagination test seeds rows only in the disposable QA database.

The runner refuses to reuse an existing volume, network or container. If a previous run used `-KeepStack`, preserve it and choose a new project name once the QA ports are free. Custom names must begin with `verdant-qa-`.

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
