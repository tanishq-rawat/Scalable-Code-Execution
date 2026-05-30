from app.executors.base import BaseExecutor
from app.executors.languages import (
    PythonExecutor,
    JavaExecutor,
    CppExecutor,
    NodeExecutor,
)
from app.common.exceptions import UnsupportedLanguageError


class ExecutorFactory:
    """
    Factory Pattern for creating language executors.

    Adding a new language requires:
    1. Create a new executor class extending BaseExecutor
    2. Register it in _executors dict below
    """

    _executors: dict[str, type[BaseExecutor]] = {
        "python": PythonExecutor,
        "java": JavaExecutor,
        "cpp": CppExecutor,
        "javascript": NodeExecutor,
    }

    @classmethod
    def create(cls, language: str) -> BaseExecutor:
        executor_class = cls._executors.get(language)
        if not executor_class:
            raise UnsupportedLanguageError(language)
        return executor_class()

    @classmethod
    def register(cls, language: str, executor_class: type[BaseExecutor]) -> None:
        cls._executors[language] = executor_class

    @classmethod
    def supported_languages(cls) -> list[str]:
        return list(cls._executors.keys())
