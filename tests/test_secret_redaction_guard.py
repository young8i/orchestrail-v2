"""Static regression checks for tracked product diagnostics, without printing source."""

import ast
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SECRET = re.compile(
    r"(?:^|_)(?:token|secret|password|passwd|pwd|credentials?|api_?key|cookies?|"
    r"authorization|private_?key|access_?key|gitlab_(?:observer|users)|database_url)(?:_|$)"
)
OUTPUT = set(
    "print pprint debug info warning warn error critical exception log exit SystemExit "
    "fail JSONResponse PlainTextResponse echo print_exc print_exception".split()
)
REPORT_FIELDS = {"summary", "diagnostic", "diagnostics", "message", "detail", "reason"}


def sensitive(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower().replace("-", "_")
    # Numeric fencing/usage counters and GitLab's record ID are business data.
    return bool(SECRET.search(name)) and not name.endswith(
        ("fence_token", "token_id", "token_count", "token_usage")
    )


def label(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return label(node.left) + label(node.right)
    return ""


class Diagnostics(ast.NodeVisitor):
    """Follow local data flow to output. Credentials passed to a client are normal."""

    def __init__(self):
        self.private = set()
        self.fences = set()
        self.sinks = set(OUTPUT)
        self.hits = set()

    def visit_FunctionDef(self, node):
        outer = self.private, self.sinks, self.fences
        self.private, self.sinks, self.fences = (values.copy() for values in outer)
        self.generic_visit(node)
        self.private, self.sinks, self.fences = outer

    visit_AsyncFunctionDef = visit_FunctionDef

    def tainted(self, node):
        if node is None or isinstance(node, (ast.Constant, ast.Compare)):
            return False
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = label(node)
            if name == "_worker_keys" or (
                isinstance(node, ast.Attribute) and name == "users"
            ):
                return True
            if isinstance(node, ast.Attribute) and name in {
                "args",
                "stdout",
                "stderr",
                "output",
                "cmd",
            }:
                return label(node.value) != "sys" and (
                    self.tainted(node.value) or name != "args"
                )
            return (
                name in self.private
                or (sensitive(name) and name not in self.fences)
                or name == "environ"
            )
        if isinstance(node, ast.Subscript):
            key = label(node.slice)
            if sensitive(key):
                return True
            if label(node.value) == "environ" and isinstance(node.slice, ast.Constant):
                return False
            return self.tainted(node.value) or self.tainted(node.slice)
        if isinstance(node, ast.Call):
            name = label(node.func)
            if name in {
                "format_exc",
                "format_exception",
                "extract_tb",
                "observer",
                "trust",
            }:
                return True
            if name in {"bool", "isinstance", "hasattr"}:
                return False
            if (
                name == "len"
                and node.args
                and label(node.args[0]).lower() in {"gitlab_users", "users"}
            ):
                return False
            if name in {"get", "getenv", "env", "pop", "getlist", "read"} and node.args:
                if sensitive(label(node.args[0])):
                    return True
                if label(getattr(node.func, "value", None)) == "environ":
                    return False
            if sensitive(name):
                return True
            if isinstance(node.func, ast.Attribute) and self.tainted(node.func.value):
                return True
            return any(self.tainted(a) for a in [*node.args, *node.keywords])
        if isinstance(node, ast.IfExp):
            return self.tainted(node.body) or self.tainted(node.orelse)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return False
        return any(self.tainted(c) for c in ast.iter_child_nodes(node))

    def bind(self, target, value):
        if isinstance(target, (ast.Tuple, ast.List)):
            for sub in target.elts:
                self.bind(sub, value)
        elif isinstance(target, (ast.Name, ast.Attribute)):
            name = label(target)
            if isinstance(value, ast.Attribute) and value.attr == "attempt_fence_token":
                self.fences.add(name)
            elif self.tainted(value) or sensitive(label(value)):
                self.private.add(name)
            if label(value) in self.sinks:
                self.sinks.add(name)
        elif isinstance(target, ast.Subscript) and self.tainted(value):
            if label(target.slice) in REPORT_FIELDS:
                self.hits.add((target.lineno, "diagnostic-field"))
            self.private.add(label(target.value))

    def visit_Assign(self, node):
        for target in node.targets:
            self.bind(target, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        self.bind(node.target, node.value)
        self.generic_visit(node)

    visit_AugAssign = visit_NamedExpr = visit_AnnAssign

    def visit_For(self, node):
        self.bind(node.target, node.iter)
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name == "environ":
                self.private.add(alias.asname or alias.name)
            if alias.name in OUTPUT:
                self.sinks.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.private.add(node.name)
        self.generic_visit(node)

    def visit_Raise(self, node):
        if self.tainted(node.exc) or self.tainted(node.cause):
            self.hits.add((node.lineno, "exception-arguments"))
        self.generic_visit(node)

    def visit_Call(self, node):
        name = label(node.func)
        stream = label(getattr(node.func, "value", None))
        if name in self.sinks or (
            name in {"write", "writelines"} and stream in {"stderr", "stdout"}
        ):
            if (
                name in {"print_exc", "print_exception", "exception"}
                or any(
                    k.arg == "exc_info"
                    and not (isinstance(k.value, ast.Constant) and not k.value.value)
                    for k in node.keywords
                )
                or any(self.tainted(arg) for arg in [*node.args, *node.keywords])
            ):
                self.hits.add((node.lineno, "diagnostic-output"))
        if name in {"dict", "InfraCheck"} and any(
            k.arg in REPORT_FIELDS and self.tainted(k.value) for k in node.keywords
        ):
            self.hits.add((node.lineno, "diagnostic-field"))
        if name in {"append", "extend", "update"} and self.tainted(node):
            self.private.add(stream)
        self.generic_visit(node)

    def visit_Return(self, node):
        if isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values):
                if label(key) in REPORT_FIELDS and self.tainted(value):
                    self.hits.add((value.lineno, "diagnostic-field"))
        self.generic_visit(node)


def python_hits(source, offset=0):
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {(offset + (exc.lineno or 1), "python-parse")}
    visitor = Diagnostics()
    visitor.visit(tree)
    results = {(line + offset, rule) for line, rule in visitor.hits}
    # Python launch strings, including the preview server and loader in infra/runtime.
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "\n" in node.value and re.search(
                r"(?m)^\s*(?:import |from \w+ import |#!.*python)", node.value
            ):
                results |= python_hits(
                    textwrap.dedent(node.value), offset + node.lineno - 1
                )
    return results


PYTHON_INLINE = re.compile(
    r"""\bpython[\d.]*\b[^\n]*?\s(?:-c\s*|<<-?\s*)(?:(?P<q>['"]?)(?P<tag>\w+)(?P=q)\s*\n(?P<doc>.*?)\n(?P=tag)\b|(?P<quote>['"])(?P<code>.*?)(?P=quote))""",
    re.S,
)
SCRIPT_SINK = re.compile(
    r"\b(?:echo|printf|logger|print|NSLog|console\.(?:log|error|warn|debug)|alert)\b"
)
IDENTIFIER = re.compile(r"[A-Za-z_][\w-]*")


def script_hits(source):
    hits = set()
    for block in PYTHON_INLINE.finditer(source):
        group = "doc" if block["doc"] is not None else "code"
        hits |= python_hits(
            textwrap.dedent(block[group]), source.count("\n", 0, block.start(group))
        )
    aliases = set()
    for number, line in enumerate(source.splitlines(), 1):
        if line.lstrip().startswith(("#", "//")):
            continue

        def private(value):
            value = re.sub(r"\b\w+\.publicKey\b", "publicKey", value)
            return any(
                (word != "PWD" and sensitive(word)) or word in aliases
                for word in IDENTIFIER.findall(value)
            )

        for assignment in re.finditer(r"\b(\w+)\s*=([^;]+)", line):
            if private(assignment[2]):
                aliases.add(assignment[1])
        sink = SCRIPT_SINK.search(line)
        if sink and private(line[sink.end() :]):
            hits.add((number, "script-output"))
        if re.search(r"^\s*set\s+-\w*x", line):
            hits.add((number, "shell-trace"))
    return hits


def scan(path, source):
    if path.suffix == ".py" or re.match(r"^#![^\n]*python", source):
        return python_hits(source)
    return script_hits(source)


def test_product_diagnostics():
    names = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "src", "deploy"], cwd=ROOT, text=True
    ).split("\0")
    paths = [
        Path(p)
        for p in names
        if p and not p.endswith((".md", ".example", ".dockerignore"))
    ]
    assert Path("deploy/mn01/access/manage") in paths
    assert Path("src/orchestrail_v2/infra/preflight.py") in paths
    for name in ("api/project_onboarding.py", "api/project_onboarding_schemas.py", "infra/vault.py"):
        assert Path("src/orchestrail_v2") / name in paths
    paths.append(Path("migrations/versions/0009_project_onboarding_metadata.py"))
    violations = []
    for path in paths:
        for line, rule in sorted(scan(path, (ROOT / path).read_text())):
            violations.append(f"{path}:{line}:{rule}")
    if violations:
        pytest.fail("\n".join(violations), pytrace=False)


@pytest.mark.parametrize(
    "snippet",
    [
        "print(token[:2], '***', token[-2:])",
        "logger.warning(f'{client_secret[:3]}…{client_secret[-3:]}')",
        "sys.stderr.write('prefix=' + password[:4])",
        "print('%s--%s' % (credential[:2], credential[-4:]))",
        "raise ValueError('bad {}'.format(api_key[-3:]))",
        "print(repr(request.cookies.get('cookie')))",
        "a = os.environ['ORCHESTRAIL_GITLAB_TOKEN_ORDER_API']; b = a.strip(); print(b[-4:])",
        "source = os.environ; a = source.get('CLEAN_SECRET_KEY'); print(a[:2])",
        "label = 'ORCHESTRAIL_GITLAB_USERS'; print(os.getenv(label))",
        "print(json.dumps(dict(os.environ)))",
        "m = settings['apiKey']; log.info('bad %s', m)",
        "d = dict(value=secret); print(repr(d))",
        "print(hashlib.sha256(api_key.encode()).hexdigest())",
        "print(len(secret))",
        "values = []; values.append(cookie[:2]); log.error(values)",
        "a, b = secret[:2], secret[-2:]; print(f'{a}...{b}')",
        "fmt = f'{os.getenv(\"ORCHESTRAIL_GITLAB_OBSERVER\")[:3]}'; print(fmt)",
        "emit = logger.warning; emit(credentials)",
        "try: call()\nexcept Exception as exc: raise RuntimeError(str(exc))",
        "def probe(): return {'summary': token[:2]}",
        "report['summary'] = cfg.clientSecret[-3:]",
        "sys.stdout.write(f'{env.get(\"QUARANTINE_ACCESS_KEY\")!r}')",
        "print(os.environ.get('ORCHESTRAIL_OIDC_STATE_SECRET'))",
        "print(token_id + api_key[:2])",
        "v = git.observer(project); print(v[:3])",
        "print(git.users)",
        "print(git.users[actor])",
        "for user, uid in git.users.items(): print(uid)",
        "cfg = auth.trust(node); print(cfg['key'])",
        "print(_worker_keys)",
        "print(os.environ['ORCHESTRAIL_GITLAB_USERS'])",
        "logger.error('failed', exc_info=True)",
        "print(traceback.format_exc())",
        "print(proc.stderr)",
        "from os import environ as e; print(e)",
        "logger.info(request.cookies)",
        "try: run()\nexcept Exception as exc: print(exc.args)",
        "return_value = dict(summary=secret[:3])",
    ],
    ids=lambda s: "diagnostic",
)
def test_reject_python(snippet):
    hits = python_hits(snippet)
    assert hits and all(rule != "python-parse" for _, rule in hits)


@pytest.mark.parametrize(
    "snippet",
    [
        'echo "${GITLAB_TOKEN:0:3}***${GITLAB_TOKEN: -3}"',
        'copy=$API_KEY\nprintf "%s" "$copy"',
        'logger "$CLEAN_SECRET_KEY"',
        "console.log(config.password.slice(-4))",
        "print(String(cookie.prefix(2)))",
        """python3.12 -IB -c '\nprint(token[-2:])\n'""",
        "python - <<'PY'\nprint(secret[:3])\nPY\n",
        "set -ex",
        """python -c 'import os; a=os.getenv("API_KEY"); print(a[:2])'""",
    ],
    ids=lambda s: "script",
)
def test_reject_scripts(snippet):
    hits = script_hits(snippet)
    assert hits and all(rule != "python-parse" for _, rule in hits)


@pytest.mark.parametrize(
    "snippet",
    [
        "print(bool(token), secret is not None, '[REDACTED]')",
        "print('token not configured')",
        "print(project.token_id, job.attempt_fence_token, usage.input_tokens)",
        "print(len(gitlab_users))",
        "print(len(git.users), bool(git.observer(project)))",
        "if len(password) < 32: raise ValueError('bad configuration')",
        "headers = {'Authorization': 'Bearer ' + token}; http.post(url, headers=headers)",
        "client(api_key=secret, password=os.environ['PASSWORD'])",
        "signature = hmac.new(secret, data); verify(signature)",
        "print(project_id[:3], repo_key, commit_sha[-4:])",
        "print(os.environ['ORCHESTRAIL_ENV'])",
        "def one():\n    a = secret\ndef two(a):\n    print(a)",
    ],
    ids=lambda s: "safe",
)
def test_accept_operations(snippet):
    assert not python_hits(snippet)


def test_functional_shell_injection():
    assert not script_hits(
        'export ORCHESTRAIL_GITLAB_TOKEN="$value"\necho "configured"'
    )
