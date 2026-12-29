"""Opt-in local RUN diagnostics. Only constants and flags leave the classifier."""

from collections import Counter
import re

# Never keep a match, its groups, or any CLI-supplied strings in diagnostics.
# Signals are deliberately not a diagnosis, e.g. EPERM alone is not proof of a file error.
_RULES = {
    "DENIED": r"\b(?:EACCES|EPERM|EROFS|SQLITE_READONLY|permission denied|operation not permitted|read.only file system|attempt to write a readonly database)\b|权限不足|拒绝访问|不允许的操作",
    "NOT_FOUND": r"\b(?:ENOENT|ENOTDIR|no such file or directory)\b|文件不存在",
    "STORAGE": r"\b(?:ENOSPC|EMFILE|EDQUOT|EISDIR|ELOOP|SQLITE_(?:CANTOPEN|BUSY|LOCKED|IOERR|CORRUPT)|unable to open database file|database is locked|disk i/o error|failed to (?:open|initialize|migrate) (?:the )?database)\b",
    "CONFIG": r"\b(?:Config(?:Json|Parse|Invalid|Validation|Frontmatter)?Error|JSONParseError|Invalid (?:JSONC?|config(?:uration)?|frontmatter)|(?:config(?:uration)?|frontmatter) (?:file )?(?:is )?(?:invalid|not valid|malformed)|failed to (?:parse|load) (?:config|JSON)|JSON parse error|(?:JSON|YAML) parsing failed)\b|配置(?:文件)?(?:解析失败|无效|格式错误)|无法解析配置",
    "INPUT": r"\b(?:stdin (?:is )?(?:missing|empty|closed)|message (?:is )?required|must provide (?:a )?(?:message|prompt)|no (?:message|prompt|input) provided|(?:provide|pass) (?:a )?message|message or pipe|pipe data (?:to|into) stdin)\b|缺少输入|请输入消息",
    "USAGE": r"\b(?:unknown (?:argument|option|flag|command)s?|unrecognized (?:argument|option)s?|missing required (?:argument|option)s?|not enough non-option arguments|invalid (?:argument|option) values?|usage: engineer|unexpected argument|invalid command line)\b|参数错误|未知参数",
    "AGENT": r"\b(?:AgentNotFoundError|invalid agent|unknown agent|no such agent|agent [^\r\n]{0,96}(?:not found|does not exist|not a primary agent|is disabled|is a subagent)|fallback to default agent)\b|智能体不存在|未找到智能体",
    "MODEL": r"\b(?:ProviderModelNotFoundError|ModelNotFoundError|NoSuchModelError|ProviderNotFoundError|model not found|no such (?:model|provider)|unknown (?:model|provider)|invalid (?:model|provider)|(?:model|provider) [^\r\n]{0,96}(?:not found|not available|does not exist|is not supported))\b|模型不存在|不支持的模型|未找到模型|无可用模型",
    "PROVIDER": r"\b(?:ProviderInitError|ProviderInitializationError|failed to (?:load|initialize) (?:the )?provider|provider initialization failed|NoSuchProviderError)\b",
    "AUTH": r"\b(?:AuthenticationError|(?:Provider)?Auth(?:entication|Init|Refresh)?Error|MissingApiKeyError|LoadAPIKeyError|not (?:logged|signed) in|not authenticated|unauthorized|invalid credentials?|authentication (?:required|failed|expired)|(?:login|sign.in) (?:required|failed|expired)|please (?:log in|login|sign in)|engineer auth login|failed to (?:authenticate|refresh|load credentials)|(?:must|need to) (?:log in|login)|(?:api[ _-]?key|token|credential|login session) (?:is )?(?:missing|required|invalid|expired)|missing (?:api[ _-]?key|credentials?))\b|未登录|请(?:先|重新)?登录|登录(?:失效|过期|状态异常|已过期|已失效|失败)|认证(?:失败|异常|过期)|授权(?:失败|过期)|身份验证失败",
    "PROXY": r"\b(?:proxy (?:error|connect|connection|authentication|refused)|tunnel connection failed|invalid proxy|failed to connect to proxy|proxyconnect|ERR_PROXY_CONNECTION_FAILED)\b|代理(?:错误|连接失败)",
    "NETWORK": r"\b(?:ECONNREFUSED|EACCES connect|ENETUNREACH|EHOSTUNREACH|EADDRNOTAVAIL|EPIPE|ENOTFOUND|EAI_AGAIN|ECONNRESET|ETIMEDOUT|ERR_CONNECTION_REFUSED|network (?:error|unreachable|request failed)|unable to connect|connection (?:refused|failed|timed out|reset)|failed to (?:fetch|connect)|fetch failed|certificate verify failed|unable to verify (?:the first )?certificate|socket hang up|TLS handshake failed|ConnectTimeoutError)\b|网络(?:错误|异常)|连接(?:失败|超时)|无法连接",
    "SESSION": r"\b(?:SessionNotFoundError|session (?:creation|initialization) failed|failed to (?:create|open|load) (?:a )?session|session [^\r\n]{0,72}not found)\b|会话(?:创建失败|不存在)",
    "ACCOUNT_CHECK": r"\b(?:unauthenticated|access denied|auth(?:entication)? check failed|authentication failure|(?:token|login|account) validation failed|(?:expired|invalid) token|refresh token failed|invalid_grant|not authorized)\b|登录态|登录信息|未认证|登录验证|身份认证|未授权|登录超时|扫码登录|登录凭证",
    "INIT": r"\b(?:bootstrap failed|initialization failed|failed to initialize|failed to start|could not initialize|install failed|PluginInstallError|PackageInstallFailedError|installation failed)\b|初始化失败|启动失败|安装失败",
    "TRANSPORT": r"\b(?:socket connection|failed to reach|operation timed out|request timed out|url is invalid|invalid url|unable to fetch|failed to load remote|server connection failed|request failed|(?<!proxy )connection error|failed to send request|network is unreachable)\b|请求失败|请求超时|连接错误|服务不可用",
    "POLICY": r"\b(?:permission rejected|not allowed by policy|disallowed by policy|blocked by policy|workspace not trusted|workspace is not trusted|not permitted in this directory|not a valid project)\b|不受信任|无权限|禁止访问",
    "UNEXPECTED": r"\b(?:unexpected error|internal server error|unknown error|unspecified error)\b|未知错误|内部错误",
    "RUNTIME": r"\b(?:TypeError|RangeError|ReferenceError|SyntaxError|ZodError|RuntimeError|AssertionError|UnhandledPromiseRejection|uncaught exception|unhandled rejection|panic:|fatal error|segmentation fault|module not found|cannot find module|cannot find package|failed to spawn|spawn failed|is not a function|undefined is not an object)\b|运行时错误",
}
_LOCATIONS = {
    "LOG": r"/(?:engineer/)?log(?:/|\b)",
    "AUTH_STORE": r"/auth\.json\b",
    "SESSION": r"/(?:sessions?|session_diff)(?:/|\b)",
    "DATABASE": r"\.(?:db|sqlite3?)(?:\b|-)",
    "STATE": r"/state/engineer\b",
    "CACHE": r"/cache/engineer\b",
    "CONFIG": r"/(?:config/engineer|engineer\.jsonc?)\b",
    "ROLE": r"/\.engineer/agents?/",
    "DATA": r"/data/engineer(?:/|\b)",
    "WORK": r"/work/",
}
_OPS = {
    "MKDIR": r"\bmkdir(?:Sync)?\b",
    "CREATE": r"\b(?:creat|create|openat)\b",
    "OPEN": r"\bopen(?:Sync)?\b",
    "READ": r"\b(?:readFile(?:Sync)?|readdir|access|lstat|stat|readlink)\b",
    "WRITE": r"\b(?:writeFile(?:Sync)?|write|rename|unlink|chmod|truncate)\b",
    "SPAWN": r"\b(?:spawn|fork|execve)\b",
    "CONNECT": r"\b(?:connect|socket|bind)\b",
}

# Logging from optional background services can also occur on successful runs.
# Keep a small, fixed set of source labels and exact per-line counts to distinguish
# those from a terminal error. Never include a service name from the CLI itself.
_SOURCES = {
    "CATALOG": r"\bservice=(?:models?(?:\.dev)?|catalog)\b",
    "LOGIN": r"\bservice=(?:auth|authentication|login|account)\b",
    "PROVIDER": r"\bservice=(?:provider|sdk|llm)\b",
    "SESSION": r"\bservice=(?:session|storage|database|db)\b",
    "STARTUP": r"\bservice=(?:config|plugin|bootstrap|installation|project|instance)\b",
    "DEFAULT": r"\bservice=default\b",
    "LOG": r"^\s*(?:error|warn|failed)\s+\d{4}-\d\d-\d\d",
    "TERMINAL": r"^\s*(?:(?:\w*Error|fatal|warning|error):|错误[：:])",
}


def _patterns(items):
    return {label: re.compile(expr.encode(), re.I) for label, expr in items.items()}


_REASONS = _patterns(_RULES)
_PLACES = _patterns(_LOCATIONS)
_OPERATIONS = _patterns(_OPS)
_ORIGINS = _patterns(_SOURCES)
_ANSI = re.compile(rb"\x1b\[[0-9;?]{0,40}[a-zA-Z]")
_FS = {"DENIED", "NOT_FOUND", "STORAGE"}


class Classifier:
    """Drain the entire pipe but inspect at most 64 KiB in bounded lines."""

    LIMIT = 65536
    MAX_LINE = 8192

    def __init__(self):
        self._remaining = self.LIMIT
        self._pending = bytearray()
        self._skip = False
        self._cut = False
        self._causes = set()
        self._places = set()
        self._ops = set()
        self._counts = Counter()
        self._terminal = set()

    def _line(self):
        if self._pending:
            line = _ANSI.sub(b"", self._pending)
            self._pending.clear()
            signals = {name for name, pat in _REASONS.items() if pat.search(line)}
            self._causes.update(signals)
            if line.strip():
                source = next(
                    (label for label, pat in _ORIGINS.items() if pat.search(line)),
                    "OTHER",
                )
                self._counts["SRC_" + source] += 1
                self._counts.update(signals or {"UNCLASSIFIED"})
                if source == "TERMINAL":
                    self._terminal.update(signals or {"UNKNOWN"})
            if signals & _FS:
                for name, pat in _PLACES.items():
                    if pat.search(line):
                        self._places.add(name)
                        break
                self._ops.update(
                    name for name, pat in _OPERATIONS.items() if pat.search(line)
                )

    def feed(self, block):
        length = min(len(block), self._remaining)
        self._remaining -= length
        start = 0
        while start < length:
            end = block.find(b"\n", start, length)
            stop = length if end < 0 else end
            if not self._skip:
                if len(self._pending) + stop - start > self.MAX_LINE:
                    self._cut = self._skip = True
                    self._pending.clear()
                else:
                    self._pending.extend(block[start:stop])
            if end >= 0:
                self._line()
                self._skip = False
            start = stop + 1
        if length < len(block):
            # Never classify a prefix cut in the middle of a token.
            self._cut = True
            self._pending.clear()

    def finish(self):
        self._line()
        known = sorted(self._causes)
        return {
            "stderr_seen": int(self._remaining < self.LIMIT),
            "stderr_cut": int(self._cut),
            "reason": ("MIXED" if len(known) > 1 else known[0] if known else "UNKNOWN"),
            "signals": known,
            "locations": sorted(self._places),
            "operations": sorted(self._ops),
            "terminal": sorted(self._terminal),
            "counts": dict(self._counts),
        }
