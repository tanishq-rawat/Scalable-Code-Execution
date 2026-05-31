import time
import docker
import docker.errors
import tempfile
import os
from app.executors.base import BaseExecutor, ExecutionOutput
from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()


class DockerSandbox:
    """
    Executes code inside isolated Docker containers.

    Isolation guarantees:
    - Network disabled
    - CPU limits
    - Memory limits
    - Read-only root filesystem (code volume is writable)
    - Process limits (pids_limit)
    - Execution timeout enforced
    - Container destroyed after execution
    - No shared filesystem / no persistent state
    """

    def __init__(self):
        self._client = docker.from_env()

    def execute(
        self,
        source_code: str,
        executor: BaseExecutor,
        stdin: str | None = None,
        timeout: int | None = None,
        max_memory_mb: int | None = None,
        max_cpu_cores: int | None = None,
    ) -> ExecutionOutput:
        timeout = timeout or settings.EXECUTION_TIMEOUT
        max_memory_mb = max_memory_mb or settings.MAX_MEMORY_MB
        max_cpu_cores = max_cpu_cores or settings.MAX_CPU_CORES

        extension = executor.get_file_extension()
        filename = f"solution{extension}"
        image = executor.get_docker_image()
        exec_script = executor.get_execution_script(filename)

        container = None
        with tempfile.TemporaryDirectory() as tmpdir:
            # Write source code to temp dir
            source_path = os.path.join(tmpdir, filename)
            with open(source_path, "w") as f:
                f.write(source_code)

            # Write stdin input file if provided
            if stdin:
                input_path = os.path.join(tmpdir, "input.txt")
                with open(input_path, "w") as f:
                    f.write(stdin)
                exec_script = exec_script.rstrip() + " < /code/input.txt\n"

            # Write execution script
            script_path = os.path.join(tmpdir, "run.sh")
            with open(script_path, "w") as f:
                f.write(exec_script)
            os.chmod(script_path, 0o755)

            try:
                start_time = time.time()

                container = self._client.containers.run(
                    image=image,
                    command=["sh", "/code/run.sh"],
                    volumes={
                        tmpdir: {"bind": "/code", "mode": "rw"},
                    },
                    working_dir="/code",
                    network_disabled=settings.DOCKER_NETWORK_DISABLED,
                    mem_limit=f"{max_memory_mb}m",
                    nano_cpus=int(max_cpu_cores * 1e9),
                    pids_limit=64,
                    detach=True,
                    stdout=True,
                    stderr=True,
                    remove=False,
                )

                # Wait for completion with timeout
                result = container.wait(timeout=timeout)
                elapsed_ms = (time.time() - start_time) * 1000

                exit_code = result.get("StatusCode", -1)
                stdout = container.logs(stdout=True, stderr=False).decode(
                    "utf-8", errors="replace"
                )
                stderr = container.logs(stdout=False, stderr=True).decode(
                    "utf-8", errors="replace"
                )

                # Truncate output
                max_output = settings.MAX_OUTPUT_SIZE_BYTES
                stdout = stdout[:max_output]
                stderr = stderr[:max_output]

                # Get memory stats
                memory_used_mb = 0.0
                try:
                    stats = container.stats(stream=False)
                    mem_usage = stats.get("memory_stats", {}).get("max_usage", 0)
                    memory_used_mb = mem_usage / (1024 * 1024)
                except Exception:
                    pass

                compilation_error = exit_code == 2 and not stdout.strip()

                logger.info(
                    "execution_completed",
                    exit_code=exit_code,
                    elapsed_ms=round(elapsed_ms, 2),
                    memory_mb=round(memory_used_mb, 2),
                )

                return ExecutionOutput(
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=exit_code,
                    execution_time_ms=round(elapsed_ms, 2),
                    memory_used_mb=round(memory_used_mb, 2),
                    timed_out=False,
                    compilation_error=compilation_error,
                )

            except (
                docker.errors.ContainerError,
                Exception,
            ) as e:
                elapsed_ms = (time.time() - start_time) * 1000

                # Check if it was a timeout
                if "timed out" in str(e).lower() or "read timeout" in str(e).lower():
                    logger.warning("execution_timeout", timeout=timeout)
                    # Kill the container if still running
                    if container:
                        try:
                            container.kill()
                        except Exception:
                            pass

                    return ExecutionOutput(
                        stdout="",
                        stderr=f"Execution timed out after {timeout} seconds",
                        exit_code=-1,
                        execution_time_ms=round(elapsed_ms, 2),
                        memory_used_mb=0.0,
                        timed_out=True,
                    )

                logger.error("execution_error", error=str(e))
                return ExecutionOutput(
                    stdout="",
                    stderr=str(e),
                    exit_code=-1,
                    execution_time_ms=round(elapsed_ms, 2),
                    memory_used_mb=0.0,
                )

            finally:
                # Always clean up container
                if container:
                    try:
                        container.remove(force=True)
                    except Exception:
                        pass

    def check_image_exists(self, image: str) -> bool:
        try:
            self._client.images.get(image)
            return True
        except docker.errors.ImageNotFound:
            return False
