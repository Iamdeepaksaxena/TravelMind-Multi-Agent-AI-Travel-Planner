"""Project-wide exception that records where the original error happened."""
import sys


class CustomException(Exception):
    """An error message enriched with the underlying error, file and line."""

    def __init__(self, message: str, error_detail: Exception | None = None):
        self.error_message = self._build_message(message, error_detail)
        super().__init__(self.error_message)

    @staticmethod
    def _build_message(message: str, error_detail: Exception | None) -> str:
        """Combine message, cause and traceback location into one string."""
        _, _, tb = sys.exc_info()
        if tb is None:
            return message if error_detail is None else f"{message} | Error: {error_detail}"

        while tb.tb_next:  # walk to the frame where the error was raised
            tb = tb.tb_next
        return (
            f"{message} | Error: {error_detail} | "
            f"File: {tb.tb_frame.f_code.co_filename} | Line: {tb.tb_lineno}"
        )

    def __str__(self) -> str:
        return self.error_message
