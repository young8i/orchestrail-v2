"""Export the sandbox contract and configured OIDC endpoints without touching a deployment."""

import json
import os
from pathlib import Path
from unittest.mock import patch


def render():
    # Keep the import of the default ASGI app isolated from deployment settings too.
    with patch.dict(
        os.environ,
        {
            "ORCHESTRAIL_DATABASE_URL": "sqlite://",
            "ORCHESTRAIL_ENV": "test",
            "ORCHESTRAIL_EXECUTION": "true",
            "ORCHESTRAIL_ALLOW_SANDBOX_AUTH": "true",
            "ORCHESTRAIL_OIDC_STATE_SECRET": "unused-export-only",
        },
        clear=True,
    ):
        from .app import create_app

        app = create_app("sqlite://", oidc=object())
        schema = app.openapi()
        for path, methods in schema["paths"].items():
            if path.startswith("/v2/auth/oidc/"):
                methods["get"]["description"] = "仅配置 OIDC 后启用，回调由身份提供方发起。"
        app.state.engine.dispose()
        return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    Path("contracts/openapi.json").write_text(render(), encoding="utf-8")
