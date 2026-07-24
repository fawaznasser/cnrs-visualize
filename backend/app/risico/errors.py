from enum import StrEnum


class ErrorCategory(StrEnum):
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    ACCESS_FORBIDDEN = "ACCESS_FORBIDDEN"
    RATE_LIMITED = "RATE_LIMITED"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    PRODUCT_NOT_FOUND = "PRODUCT_NOT_FOUND"
    INVALID_CONTENT_TYPE = "INVALID_CONTENT_TYPE"
    CORRUPT_FILE = "CORRUPT_FILE"
    MISSING_FORECAST_STEPS = "MISSING_FORECAST_STEPS"
    STALE_DATA = "STALE_DATA"
    UNIT_CONVERSION_FAILED = "UNIT_CONVERSION_FAILED"
    CRS_TRANSFORM_FAILED = "CRS_TRANSFORM_FAILED"
    MODEL_EXECUTION_FAILED = "MODEL_EXECUTION_FAILED"
    OUTPUT_VALIDATION_FAILED = "OUTPUT_VALIDATION_FAILED"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"


class PipelineError(RuntimeError):
    def __init__(self, category: ErrorCategory, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.category = category
        self.retryable = retryable

    def as_dict(self) -> dict:
        return {
            "category": self.category.value,
            "message": str(self),
            "retryable": self.retryable,
        }
