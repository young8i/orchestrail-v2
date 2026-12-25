from . import schemas as s
from .errors import CODES


def configure_schema(app, sandbox):
    schema = app.openapi()
    if sandbox:
        schema["components"]["securitySchemes"]["SandboxActor"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Actor-Id",
            "description": "仅 dev/test 且显式开启沙箱认证",
        }
        for path, item in schema["paths"].items():
            for operation in item.values():
                if "security" in operation and path != "/v2/auth/logout":
                    operation["security"].append({"SandboxActor": []})
    stream = schema["paths"]["/v2/tasks/{task_id}/events"]["get"]
    stream["x-sse-events"] = {}
    for name, model in s.SSE_DATA.items():
        schema["components"]["schemas"][model.__name__] = model.model_json_schema()
        stream["x-sse-events"][name] = {"$ref": f"#/components/schemas/{model.__name__}"}
    schema["components"]["schemas"]["Error"]["properties"]["code"]["enum"] = [
        code for codes in CODES.values() for code in codes
    ]
    schema["x-error-codes"] = {str(k): v for k, v in CODES.items()}
