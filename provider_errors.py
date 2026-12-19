class ProviderError(Exception):
  def __init__(self, message: str, status_code: int | None = None, retryable: bool = False, retry_after: float | None = None):
    super().__init__(message)
    self.status_code = status_code
    self.retryable = retryable
    self.retry_after = retry_after