## Summary

<!-- Describe what this PR changes and why. Link any related issue (`Fixes #123`). -->

## Testing

<!-- Commands run to verify the change, e.g. `./check.sh`, `python3 -m pytest -q`, or `python3 main.py --only <key> -v --no-snapshot --no-history --no-self-update`. -->

## Checklist

- [ ] Followed [.github/CONTRIBUTING.md](.github/CONTRIBUTING.md) and Conventional Commits format
- [ ] `./check.sh` passes cleanly (or `python3 -m pytest -q` for Python-only changes without `web/` or doc edits)
- [ ] Uses Python 3.11+ standard library only (no third-party PyPI dependencies)
- [ ] Update details return clean package names only (no version strings, arrows, or extra version-probing commands)
- [ ] Unit tests added or updated using `FakeContext` (no live network or real system commands)
- [ ] [README.md](README.md), [config.example.toml](config.example.toml), or `web/src/data/generated-metadata.json` updated if modules, flags, or config keys changed
