from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ExecutionConfig:
    source_code: str
    language: str
    timeout: int
    max_memory_mb: int
    max_cpu_cores: int


@dataclass
class ExecutionOutput:
    stdout: str
    stderr: str
    exit_code: int
    execution_time_ms: float
    memory_used_mb: float
    timed_out: bool = False
    compilation_error: bool = False


class BaseExecutor(ABC):
    """Strategy interface for language executors."""

    @abstractmethod
    def get_docker_image(self) -> str:
        """Return the Docker image to use for this language."""
        ...

    @abstractmethod
    def get_file_extension(self) -> str:
        """Return the file extension for source code files."""
        ...

    @abstractmethod
    def get_compile_command(self, filename: str) -> str | None:
        """Return compile command, or None if interpreted language."""
        ...

    @abstractmethod
    def get_run_command(self, filename: str) -> str:
        """Return the command to run the code."""
        ...

    def get_execution_script(self, filename: str) -> str:
        """Generate a shell script that compiles (if needed) and runs the code."""
        compile_cmd = self.get_compile_command(filename)
        run_cmd = self.get_run_command(filename)

        if compile_cmd:
            return (
                f"#!/bin/sh\n"
                f"set -e\n"
                f"cd /code\n"
                f"# Compile\n"
                f"{compile_cmd} 2>&1\n"
                f"if [ $? -ne 0 ]; then\n"
                f"  exit 2\n"
                f"fi\n"
                f"# Run\n"
                f"{run_cmd}\n"
            )
        return (
            f"#!/bin/sh\n"
            f"cd /code\n"
            f"{run_cmd}\n"
        )
