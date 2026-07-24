import json
import os
from pathlib import Path

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.security import redact_url


def observe_authorized_browser(
    *,
    profile_directory: Path,
    url: str,
    output_path: Path,
    seconds: int = 30,
) -> dict:
    if os.getenv("DEWETRA_PLAYWRIGHT_OBSERVATION_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Set DEWETRA_PLAYWRIGHT_OBSERVATION_ENABLED=true to explicitly enable observation mode",
        )
    if not profile_directory.exists():
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, "Authenticated browser profile does not exist")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Playwright is optional and is not installed. Install it only for authorized observation mode.",
        ) from exc

    observations = []
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile_directory),
            headless=False,
        )
        page = context.pages[0] if context.pages else context.new_page()

        def record_request(request):
            observations.append({
                "event": "request",
                "method": request.method,
                "url": redact_url(request.url),
                "resource_type": request.resource_type,
            })

        def record_response(response):
            observations.append({
                "event": "response",
                "status": response.status,
                "url": redact_url(response.url),
                "content_type": response.headers.get("content-type"),
            })

        page.on("request", record_request)
        page.on("response", record_response)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(max(1, seconds) * 1000)
        context.close()

    report = {
        "authorized_profile": str(profile_directory),
        "target_url": redact_url(url),
        "observation_count": len(observations),
        "secrets_redacted": True,
        "observations": observations,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
