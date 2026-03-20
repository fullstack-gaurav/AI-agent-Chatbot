from __future__ import annotations
from pathlib import Path
import yaml
from config.constant import SKILL_REPOSITORY
from util.prompt import SKILL_PROMPT
import logging

logger = logging.getLogger(__name__)

class SkillLoader:
    def __init__(self, skill_repository: dict[str, str | Path] | None = None):
        self._repository = skill_repository or SKILL_REPOSITORY
        self.skill_catalog = self._read_all_skills()

    def _read_all_skills(self) -> dict[str, dict]:
        catalog: dict[str, dict] = {}
        for configured_name, configured_path in self._repository.items():
            path = Path(configured_path)
            content = path.read_text(encoding="utf-8")
            frontmatter, _ = self._extract_frontmatter(content, path)
            metadata = yaml.safe_load(frontmatter) or {}

            name = metadata.get("name")
            description = metadata.get("description")
            if not isinstance(name, str) or not name.strip():
                raise ValueError(f"Skill {configured_name!r} at {path} has no name")
            if not isinstance(description, str) or not description.strip():
                raise ValueError(f"Skill {name!r} at {path} has no description")

            catalog[name] = {
                "description": description.strip(),
                "metadata": metadata.get("metadata", {}),
                "path": path,
            }
        return catalog

    def load_selected_instructions(
        self,
        primary_skill: str | None,
        supporting_skills: list[str],
    ) -> list[str]:
                
        selected = list(dict.fromkeys(skill for skill in [primary_skill, *supporting_skills] if skill))
        instructions: list[str] = []
        
        for name in selected:
            skill = self.skill_catalog[name]
            content = Path(skill["path"]).read_text(encoding="utf-8")
            body = self._extract_frontmatter(content, Path(skill["path"]))[1]
            
            if body.strip():
                instructions.append(f"## Skill: {name}\n{body.strip()}")        
        return instructions

    @staticmethod
    def _extract_frontmatter(content: str, path: Path) -> tuple[str, str]:
        if not content.startswith("---"):
            raise ValueError(f"Skill file {path} must begin with YAML frontmatter")
        parts = content.split("---", 2)        

        if len(parts) < 3:
            raise ValueError(f"Skill file {path} has incomplete YAML frontmatter")        
        return parts[1], parts[2]

    def build_router_prompt(self, user_prompt: str) -> str:
        descriptions = "\n".join(
            f"- {name}: {skill['description']}"
            for name, skill in self.skill_catalog.items()
        )
        return SKILL_PROMPT.format(
            user_prompt=user_prompt,
            skill_descriptions=descriptions,
        )
