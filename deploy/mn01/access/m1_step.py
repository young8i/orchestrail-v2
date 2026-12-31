"""One synchronous D2 probe. Never enumerate preflight probes or create an app."""

import signal
import os

from injection import clean_environment, require
from m1_project import authorize, pin
from orchestrail_v2.diagnostics import private_requests
from orchestrail_v2.infra.gitlab import GenericGitLabAdapter
from orchestrail_v2.infra.gitlab_transition import named_actor


class WindowExpired(BaseException):
    """Leave the entire request loop, including transport retries."""


def deadline(*_):
    raise WindowExpired


def verify(data, ask):
    clean_environment()
    require("SSLKEYLOGFILE" not in os.environ)
    repo = pin(data)
    key = repo["repo_key"]
    (actor,) = data["users"]
    adapter = GenericGitLabAdapter(data)
    with adapter.http, private_requests():
        require(
            not adapter.write_enabled
            and not adapter.http.trust_env
            and not adapter.http.follow_redirects
        )
        authorize(data, ask, network=True)
        origin = data["origin"] + "/api/v4/"
        human = origin + "users/" + str(data["users"][actor])

        def outgoing(request):
            require(
                request.method == "GET"
                and str(request.url).startswith(origin)
                and "cookie" not in request.headers
                and "authorization" not in request.headers
            )

        def incoming(response):
            headers = response.headers
            require(
                not headers.get("x-next-page")
                and not headers.get("x-prev-page")
                and headers.get("x-page", "1")
                == headers.get("x-total-pages", "1")
                == "1"
                and not headers.get("location")
                and set(response.links) <= {"first", "last"}
            )
            if str(response.url) == human and response.status_code == 200:
                response.read()
                person = response.json()
                require(
                    named_actor(person.get("username"))
                    and person.get("is_admin") is False
                )

        adapter.http.event_hooks["request"].append(outgoing)
        adapter.http.event_hooks["response"].append(incoming)
        # Same strict adapter.verify as infra.preflight.gitlab, scoped to a single
        # key and actor. No timeout thread that could keep sending after return.
        previous = signal.signal(signal.SIGALRM, deadline)
        try:
            signal.alarm(60)
            return adapter.verify(key, actor) is True
        except WindowExpired:
            return False
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
