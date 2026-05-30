from app.executors.base import BaseExecutor


class PythonExecutor(BaseExecutor):
    def get_docker_image(self) -> str:
        return "codeexec-python:latest"

    def get_file_extension(self) -> str:
        return ".py"

    def get_compile_command(self, filename: str) -> str | None:
        return None  # Interpreted language

    def get_run_command(self, filename: str) -> str:
        return f"python3 {filename}"


class JavaExecutor(BaseExecutor):
    def get_docker_image(self) -> str:
        return "codeexec-java:latest"

    def get_file_extension(self) -> str:
        return ".java"

    def get_compile_command(self, filename: str) -> str | None:
        return f"javac {filename}"

    def get_run_command(self, filename: str) -> str:
        class_name = filename.replace(".java", "")
        return f"java {class_name}"


class CppExecutor(BaseExecutor):
    def get_docker_image(self) -> str:
        return "codeexec-cpp:latest"

    def get_file_extension(self) -> str:
        return ".cpp"

    def get_compile_command(self, filename: str) -> str | None:
        return f"g++ -o /code/solution {filename} -std=c++17"

    def get_run_command(self, filename: str) -> str:
        return "/code/solution"


class NodeExecutor(BaseExecutor):
    def get_docker_image(self) -> str:
        return "codeexec-node:latest"

    def get_file_extension(self) -> str:
        return ".js"

    def get_compile_command(self, filename: str) -> str | None:
        return None  # Interpreted language

    def get_run_command(self, filename: str) -> str:
        return f"node {filename}"
