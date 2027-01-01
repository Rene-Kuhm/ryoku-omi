# Contributing to Ryoku Omi

Thank you for helping improve Ryoku Omi.

## Architecture Principles

- **Hexagonal boundaries:** Keep `daemon/src/omi/domain/` free of subprocess calls, network I/O, and concrete ML SDK imports. Concrete integrations live under `daemon/src/omi/adapters/` and implement protocols from `omi.domain.ports`.
- **Safe execution:** All local OS actions must pass through `omi.domain.policy` and execute with `shell=False` and validated arguments.
- **Data-driven NLU:** Add Rioplatense phonetic fixes, voseo mappings, idioms, and web shortcuts in `daemon/src/omi/data/rioplatense_kb.json` rather than hardcoding them in adapters.

## Development Workflow

```bash
# Install dev dependencies (pytest, ruff, mypy)
cd daemon && uv sync --extra dev

# Run full quality gate
make check
```

## Commit Convention

Use [Conventional Commits](https://www.conventionalcommits.org/):
- `feat(scope): ...`
- `fix(scope): ...`
- `docs(scope): ...`
- `refactor(scope): ...`
- `test(scope): ...`
- `ci(scope): ...`

## Pull Request Checklist

- [ ] `make check` passes (`ruff check`, `ruff format --check`, `mypy`, `pytest`)
- [ ] New voice commands or policy rules include unit tests covering both matches and rejected unsafe inputs
- [ ] Documentation updated when adding commands, config keys, or IPC messages
