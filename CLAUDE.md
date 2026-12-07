@AGENTS.md

## Claude Code

- Project skills live in `.agents/skills/` (for example `planner-pr-workflow`). Read the
  relevant `SKILL.md` there when AGENTS.md names a skill.
- Use the repository's `.venv` (Python 3.12, `tools/requirements.txt`) for checks, for
  example `PYTHONPATH=tools:tests .venv/bin/python -m unittest <module>`.
- Calc checks need LibreOffice (`soffice` or `SOFFICE_BIN`). Tests that need it are
  skipped when it is absent; name the skipped count in PR evidence.
