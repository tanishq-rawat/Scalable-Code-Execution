class AppException(Exception):
    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class SubmissionNotFoundError(AppException):
    def __init__(self, submission_id: str):
        super().__init__(
            message=f"Submission {submission_id} not found",
            status_code=404,
        )


class StorageError(AppException):
    def __init__(self, message: str):
        super().__init__(message=f"Storage error: {message}", status_code=502)


class QueueError(AppException):
    def __init__(self, message: str):
        super().__init__(message=f"Queue error: {message}", status_code=502)


class ExecutionError(AppException):
    def __init__(self, message: str):
        super().__init__(message=f"Execution error: {message}", status_code=500)


class UnsupportedLanguageError(AppException):
    def __init__(self, language: str):
        super().__init__(
            message=f"Unsupported language: {language}",
            status_code=400,
        )


class ExecutionTimeoutError(AppException):
    def __init__(self, timeout: int):
        super().__init__(
            message=f"Execution timed out after {timeout} seconds",
            status_code=408,
        )
