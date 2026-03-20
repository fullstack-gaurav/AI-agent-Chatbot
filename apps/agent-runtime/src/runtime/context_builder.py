from typing import List

from config.db_connection import db_connect
from schema.schemas import Request

class ContextBuilder:

    def __init__(self, max_history: int = 1):
        self.max_history = max_history

    def build(self, request: Request) -> str:
        history = self._load_conversation_history(request)
        history = self._conversation_summarisation(history)
        skills = self._load_skill(request)
        tools = self._load_tool(request)

        return self._assemble(request.prompt, history, skills, tools)

    def _load_conversation_history(self, request: Request) -> List[str]:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT request FROM llm_message
                WHERE user_id = %s AND run_id <> %s
                ORDER BY id DESC LIMIT %s
                """,
                (request.user_id, request.run_id, self.max_history),
            ).fetchall()
        return [row["request"] for row in reversed(rows)]

    def _conversation_summarisation(self, history: List[str]) -> List[str]:        
        return history

    def _load_skill(self, request: Request) -> List[str]:        
        return []

    def _load_tool(self, request: Request) -> List[str]:
        return []

    def _assemble(self, prompt: str, history: List[str], skills: List[str], tools: List[str]) -> str:
        sections = []
        if history:
            sections.append("Previous conversation:\n" + "\n".join(f"- {h}" for h in history))
        if skills:
            sections.append("Skills:\n" + "\n".join(f"- {s}" for s in skills))
        if tools:
            sections.append("Tools:\n" + "\n".join(f"- {t}" for t in tools))
        sections.append(f"Current request:\n{prompt}")
        return "\n\n".join(sections)
