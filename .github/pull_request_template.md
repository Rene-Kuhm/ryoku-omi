## Summary

- What changed and why

## Verification

- [ ] `make check` passes (`ruff`, `mypy`, `pytest`)
- [ ] Tested against live `ryoku-omi.service` (if applicable)

## Security & Policy Impact

- [ ] No arbitrary shell execution added (`shell=False` and allowlist preserved)
- [ ] No secrets or machine-specific credentials committed
