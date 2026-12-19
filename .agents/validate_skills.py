#!/usr/bin/env python3
"""Validate all NexusOps Antigravity skills in .agents/skills/."""
import sys
from pathlib import Path
import yaml

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def main() -> int:
    if not SKILLS_DIR.exists():
        print("ERROR: .agents/skills directory not found")
        return 1

    seen_names: dict[str, Path] = {}
    errors: list[str] = []
    count = 0

    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        if not skill_dir.is_dir():
            continue
        count += 1
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            errors.append(f"{skill_dir.name}: Missing SKILL.md")
            continue

        text = skill_md.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            errors.append(f"{skill_dir.name}: Missing YAML frontmatter")
            continue

        parts = text.split("---\n", 2)
        if len(parts) < 3:
            errors.append(f"{skill_dir.name}: Malformed YAML frontmatter")
            continue

        try:
            meta = yaml.safe_load(parts[1]) or {}
        except yaml.YAMLError as exc:
            errors.append(f"{skill_dir.name}: Invalid YAML: {exc}")
            continue

        name = meta.get("name")
        desc = meta.get("description")
        body = parts[2].strip()

        if not name:
            errors.append(f"{skill_dir.name}: Missing 'name' in frontmatter")
        elif name in seen_names:
            errors.append(f"{skill_dir.name}: Duplicate skill name '{name}'")
        else:
            seen_names[name] = skill_dir

        if not desc or not str(desc).strip():
            errors.append(f"{skill_dir.name}: Missing 'description' in frontmatter")
        if not body:
            errors.append(f"{skill_dir.name}: Empty instructions body")

    print(f"Scanned {count} skill directories.")
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"ALL {len(seen_names)} SKILLS VALIDATED SUCCESSFULLY.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
