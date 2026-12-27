import os
import re

CREDENTIAL = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*|basic\s+[a-z0-9+/=]{6,}|(?<![a-z0-9])(?:sk-|glpat-|gh[pousr]_|github_pat_)[\w.-]+|bearer\s+\S+|"
    r"(?:authorization|cookie|password|passwd|pwd|private_key|dsn|[\w-]*(?:api[_-]?key|secret|token))[\"']?\s*[:=]\s*[^\n]+|"
    r"(?:postgres(?:ql)?(?:\+\w+)?|https?)://[^\s/]*@\S*|evidence-quarantine\S*"
)
SENSITIVE = re.compile(
    CREDENTIAL.pattern
    + r"|\d{7,}|订单|手机号|地址|token|cookie|authorization|password|order[-_ ]?(id|no)|account|payment|bank|身份证"
)


def contains_credentials(value):
    if isinstance(value, dict):
        return any(contains_credentials(k) or contains_credentials(v) for k, v in value.items())
    if isinstance(value, list):
        return any(map(contains_credentials, value))
    return isinstance(value, str) and (
        bool(CREDENTIAL.search(value))
        or any(
            name.startswith("ORCHESTRAIL_")
            and name.endswith(("KEY", "SECRET", "TOKEN", "PASSWORD"))
            and len(key) >= 8
            and key in value
            for name, key in os.environ.items()
        )
    )


def clean(value):
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if not isinstance(value, str):
        return value
    for name, key in os.environ.items():
        if (
            name.startswith("ORCHESTRAIL_")
            and name.endswith(("KEY", "SECRET", "TOKEN", "PASSWORD"))
            and len(key) >= 8
            and key in value
        ):
            value = value.replace(key, "[hidden]")
    if re.fullmatch("[a-f0-9]{32,64}", value):
        return value
    return re.sub(r"(?<![\da-f])\d{7,}(?![\da-f])", "[hidden]", CREDENTIAL.sub("[hidden]", value))
