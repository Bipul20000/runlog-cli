# Changelog

## 0.1.0 (2026-12-13)
- Initial release implementing Phases 0-7:
  - SQLite WAL store with migrations (`bbx/store`)
  - Command recorder (`bb run`) with pty/pipe capture, redaction, and resource sampling
  - Anomaly detectors (`crash`, `fatal_log`, `error_burst`, `memory_leak`), timestamp normalization, and incident reports
  - Portable Bash 3.2+ collectors and probes (`git_state.sh`, `sysinfo.sh`, `ports.sh`, `probe/http.sh`, `probe/tcp.sh`)
  - FastAPI dashboard (`bb ui`) with SSE live updates and Host/Origin protection
  - Pandas/NumPy analytics (`bb stats`) and JUnit XML ingestion
  - Toolbox commands (`bb ports`, `bb net`, `bb doctor`, `bb guard`, `bb bisect`, `bb replay`)
  - Plugin system (`bb plugins`), `bb daemon`, `bb export` / `bb import`
