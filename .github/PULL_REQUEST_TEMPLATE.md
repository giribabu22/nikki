## Summary

<!-- Describe what this PR changes and why. -->

Fixes #

## Type of Change

- [ ] Bug fix
- [ ] New feature
- [ ] Accessibility improvement
- [ ] Performance / packaging / CI
- [ ] Documentation

## Testing

Describe how you verified these changes:

- [ ] `ruff check .` passes
- [ ] `python -m pytest` passes (`QT_QPA_PLATFORM=offscreen` on headless/CI)
- [ ] `python scripts/build_package.py --format check` passes (if packaging or assets were touched)

## Checklist

- [ ] My code follows the project style (`line-length = 120`, Python 3.11+, Ruff rules in `pyproject.toml`).
- [ ] I added or updated tests in `tests/` for my changes.
- [ ] If I changed commands, actions, modes, voices, or modules, I ran `python scripts/update_readme_reference.py`.
- [ ] No `.env`, `data/`, `.browser_profile*/`, or personal files are included in this PR.
- [ ] Any new dependencies respect the MIT / third-party license boundaries in `THIRD_PARTY_NOTICES.md`.
