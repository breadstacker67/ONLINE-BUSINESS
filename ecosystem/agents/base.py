from __future__ import annotations

from ..llm import LLM
from ..state import World


class Agent:
    id = "agent"
    name = "Agent"
    role = ""

    def __init__(self, world: World, llm: LLM) -> None:
        self.world = world
        self.llm = llm

    def log(self, text: str) -> None:
        self.world.log(self.id, text)

    def report(self, **fields) -> None:
        self.world.report(self.id, name=self.name, role=self.role, **fields)

    def run(self) -> dict:
        raise NotImplementedError
