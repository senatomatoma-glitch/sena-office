# MINT Office: non-security efficiency improvements (2026-12-14)

- Normal 5-minute Office/Secret collection retains the source refresh cadence,
  but skips the full Python/Node regression suites on scheduled events.
  Source-code push/dispatch still runs tests before collection. Test-only pushes
  run the dedicated read-only sync-tests workflow, not both external collectors.
- Nook availability computes rows from the latest iCal feeds, reads current target
  values, and skips unchanged bulk writes. A small change is submitted as a
  single batch of contiguous changed ranges. A large change, too many spans,
  or failure to read current values falls back to the prior full write.
  The 25-minute gate timestamp is still advanced after an unchanged successful
  comparison so the five-minute cron does not re-fetch feeds unnecessarily.
- Shared Airbnb calculations have moved into a pure helper module to reduce
  cross-business editing risk; network reads remain in the Office source module.
- Business source quality is recorded separately from workflow success. Missing
  Airbnb summaries/ledger data and homecare reconciliation mismatches are not
  represented as verified success; unavailable vacancy is not treated as vacant.
  The existing check cadence and failed-source fallback behavior are preserved.

Read-only verification: python3 -m unittest discover -s tests -p 'test_*.py';
node --test tests/test_sync_status.cjs tests/test_privacy_mask.cjs.

- The Office generator also migrates its legacy inline encrypted data into a
  separate versioned asset (\`assets/office-enc.js\`). The next successful sync
  performs the migration even when the sheet content is unchanged. The HTML
  loads this script before existing app logic and the URL changes with the
  semantic payload digest, avoiding stale data due to browser cache.
  Both outputs are committed together by the common publisher.
  Previously published snapshots remain encrypted; no PIN appears in the asset.

- Nook availability rejects malformed iCal events rather than silently publishing false vacancies. Empty exports need a second confirming read and cannot newly open previously blocked future nights without independent source verification.

- Each Nook attempt now has a structured, non-sensitive `NOOK_AVAIL_HEALTH` log and a GitHub Actions step-summary. Scheduled gate skips are explicitly `deferred`, not a fresh verification, while unchanged comparisons and checked writes are `verified`. Nook failures annotate the Actions run without aborting independently healthy Office data publication.

- A compact per-business source-quality strip appears only after Office login. It distinguishes verified/partial/unavailable business sources, highlights homecare reconciliation counts, and labels Airbnb insights as a dated snapshot. All values are rendered via text nodes, not injected HTML.

- iCal parsing now rejects invalid explicit end dates, reversed booking dates, and date-only zero-length intervals rather than silently shortening reservations. Descriptions cannot masquerade as DTSTART lines. Same-day timed events and single-day events with omitted DTEND remain covered by regression tests.
- Homecare discrepancy review explains when `月別集計` matches the independently summed `請求データ` billing rows; where they disagree, the panel explicitly calls for both sources to be checked. Raw financial data is never changed automatically.

- `nook-ical-smoke.yml` runs when the Nook parser/config or the verification workflow changes (or via manual dispatch). It reads the private iCal feeds under `DRY_RUN=1` and `GATE_MINUTES=0`, validating live source formatting and row generation without changing the booking sheet or gate state. It requires `GOOGLE_SA_JSON` and reports results in the Actions summary.

- The common Git publisher now separates Office generator dependencies from Secret generator dependencies. A long Secret run is no longer discarded solely because an Office report/parser changed mid-collection. Changed Secret source files, published Secret ciphertext, shared publisher logic, or Office files while publishing Office continue to fail closed. Synthetic concurrent commits verify both safe and rejected races.

- Secret Sync now saves an encrypted, successfully validated collection cache even if the final Git publication fails. It never attempts cache persistence when the collection itself failed or the workflow was canceled. The cache key continues to include the source-file hash, run ID, and attempt, so incompatible code versions do not share the same saved cache. The underlying publish job still reports failure; no failure is masked.
