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


def secrets():
    for name, value in os.environ.items():
        if len(value) >= 8 and (
            name == "ORCHESTRAIL_GITLAB_USERS"
            or name.startswith(("ORCHESTRAIL_GITLAB_TOKEN_", "ORCHESTRAIL_GITLAB_OBSERVER"))
            or (
                name.startswith(("ORCHESTRAIL_", "CLEAN_", "QUARANTINE_"))
                and name.endswith(("KEY", "SECRET", "TOKEN", "PASSWORD"))
            )
        ):
            yield value


def contains_credentials(value):
    if isinstance(value, dict):
        return any(contains_credentials(k) or contains_credentials(v) for k, v in value.items())
    if isinstance(value, list):
        return any(map(contains_credentials, value))
    return isinstance(value, str) and (
        bool(CREDENTIAL.search(value)) or any(key in value for key in secrets())
    )


def clean(value):
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if not isinstance(value, str):
        return value
    for key in secrets():
        value = value.replace(key, "[REDACTED]")
    if re.fullmatch("[a-f0-9]{32,64}", value):
        return value
    return re.sub(r"(?<![\da-f])\d{7,}(?![\da-f])", "[REDACTED]", CREDENTIAL.sub("[REDACTED]", value))
