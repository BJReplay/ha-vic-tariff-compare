# GitHub Copilot instructions

Read [AGENTS.md](../AGENTS.md) before making or reviewing changes. It is the source of truth for this repository's workflow, catalogue and ranking rules, dashboard behavior, and migration guidance.

- Work on the requested branch; never create a branch just to test. Review the exact diff before every commit. Block any angle-bracketed `scrubbed-url-domain` placeholder, corrupted URL, or unintended metadata change.
- Keep `tests.yml` push-to-`main` only. In `manifest.json`, put `domain` first, `name` second, then the remaining top-level keys alphabetically. Preserve unrelated files and values.
- Add targeted regression tests and be precise about what passed locally, in CI, or in live Home Assistant. Keep display rounding out of ranking, filter before truncating, and distinguish an explicit catalogue refresh from a cached recalculation.
- Prefer the integration-installed Community dashboard. Keep migration instructions accurate for `!include_dir_merge_named`, and do not mistake a restored legacy ranking snapshot for a partial installation.
