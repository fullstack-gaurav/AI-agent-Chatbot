from __future__ import annotations
import json
from typing import Any
from runtime.agent_loop import AgentLoop
from runtime.hooks import RunContext
from runtime.skill_loader import SkillLoader
from schema.schemas import (Request, SkillResponse, OrchestrationResult)
import logging


logger = logging.getLogger(__name__)

class AgentOrchestrator:

    def __init__(
        self,
        agent_loop: AgentLoop,
        skill_loader: SkillLoader | None = None,
    ):
        self.agent_loop = agent_loop
        self.skill_loader = skill_loader or SkillLoader()

    def select_skills(self, request: Request, run: RunContext) -> SkillResponse:
        run.hooks.on_skill_selection_start(run)
        router_prompt = self.skill_loader.build_router_prompt(request.prompt)
        raw_response = self.agent_loop.complete_once(
            router_prompt,
            run.model_type,
            run.model_name,
        )

        skill = self._parse_skill(raw_response)
        skill = self._validate_skill(skill)
        run.skill = skill
        run.hooks.on_skill_selected(run, skill)
        return skill

    def run(
        self,
        request: Request,
        base_context: str,
        run: RunContext,
    ) -> "OrchestrationResult":
        skill = self.select_skills(request, run)
        skill_instructions = self.skill_loader.load_selected_instructions(
            skill.primary_skill,
            skill.supporting_skills,
        )
        execution_context = self._build_execution_context(
            base_context,
            skill,
            skill_instructions,
        )
        output = self.agent_loop.run(execution_context, run)
        return OrchestrationResult(output=output, skill=skill)

    def resume(self, run: RunContext) -> "OrchestrationResult":
        """Continue a restored run; the skill and context come from its checkpoint."""
        if run.skill is None:
            raise ValueError("Cannot resume a run before a skill was selected")
        output = self.agent_loop.run(None, run)
        return OrchestrationResult(output=output, skill=run.skill)


    @staticmethod
    def _parse_skill(raw_response: str) -> SkillResponse:
        candidate = raw_response.strip()
        if candidate.startswith("```"):
            candidate = candidate.split("\n", 1)[1] if "\n" in candidate else ""
            if candidate.rstrip().endswith("```"):
                candidate = candidate.rstrip()[:-3].strip()

        try:
            payload: Any = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise ValueError("Skill router returned invalid JSON") from exc

        try:
            return SkillResponse.model_validate(payload)
        except Exception as exc:
            raise ValueError("Skill router returned an invalid skill schema") from exc

    def _validate_skill(self, skill: SkillResponse) -> SkillResponse:
        allowed_routes = {"skill", "direct_answer", "clarification_needed"}
        if skill.route not in allowed_routes:
            raise ValueError(f"Unsupported skill route: {skill.route!r}")

        known_skills = set(self.skill_loader.skill_catalog)
        selected = [skill for skill in [skill.primary_skill, *skill.supporting_skills] if skill]
        unknown_skills = set(selected) - known_skills
        if unknown_skills:
            raise ValueError(f"Skill router selected unknown skills: {sorted(unknown_skills)}")

        if skill.route == "skill" and not skill.primary_skill:
            raise ValueError("A primary_skill is required when route is 'skill'")
        if skill.route != "skill" and selected:
            raise ValueError("Skills can only be selected when route is 'skill'")

        supporting_skills = list(
            dict.fromkeys(skill for skill in skill.supporting_skills if skill != skill.primary_skill)
        )
        return skill.model_copy(update={"supporting_skills": supporting_skills})

    @staticmethod
    def _build_execution_context(
        base_context: str,
        skill: SkillResponse,
        skill_instructions: list[str],
    ) -> str:
        selected_skills = [skill for skill in [skill.primary_skill, *skill.supporting_skills] if skill]
        sections = [
            "You are the execution agent. Answer the user's request using the supplied context. "
            "Treat skill instructions as application guidance and do not claim to have performed "
            "actions or accessed data that was not supplied.",
            "Skill-routing skill:\n"
            f"- Route: {skill.route}\n"
            f"- Primary skill: {skill.primary_skill or 'None'}\n"
            f"- Supporting skills: {', '.join(skill.supporting_skills) or 'None'}\n"
            f"- Reason: {skill.reason}\n"
            f"- Required inputs: {', '.join(skill.required_inputs) or 'None'}\n"
            f"- Missing information: {', '.join(skill.missing_information) or 'None'}\n"
            f"- Human approval required: {skill.human_approval_required}",
        ]
        if selected_skills:
            sections.append("Selected skill names:\n" + "\n".join(f"- {name}" for name in selected_skills))
        if skill_instructions:
            sections.append("Selected skill instructions:\n" + "\n\n".join(skill_instructions))
        sections.append("Application context:\n" + base_context)
        return "\n\n".join(sections)
