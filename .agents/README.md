# NexusOps Skills Management System

## Structure
- `.agents/skills/<skill-name>/SKILL.md` — Antigravity-compatible workspace skills.
- `.agents/rules/nexusops-engineering.md` — Project-wide engineering & security rules.
- `.agents/SKILLS_CATALOG.md` — Index of all workspace skills.
- `.agents/validate_skills.py` — Automated skill quality & frontmatter validator.

## Managing Skills
- **Add:** Create `.agents/skills/<name>/SKILL.md` with YAML frontmatter (`name`, `description`) and update `SKILLS_CATALOG.md`.
- **Edit:** Update `SKILL.md` and run `python3 .agents/validate_skills.py`.
- **Disable:** Rename `SKILL.md` to `SKILL.md.disabled` (or remove from `.agents/skills/`).
- **Remove:** Delete the skill directory and remove its row from `SKILLS_CATALOG.md`.
