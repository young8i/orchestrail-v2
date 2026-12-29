"""Durable node health, scheduling and browser selections (0006)."""

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, false
from sqlalchemy.orm import mapped_column as column


class Selection:
    browser_runner = column(
        String(32), nullable=False, server_default="playwright_chromium"
    )
    browser_profile_policy = column(String(32), nullable=True)


class Binding(Selection):
    execution_node_id = column(String(64), nullable=True)


class Dispatch(Selection):
    dispatch_mode = column(String(16), nullable=False, server_default="LOCAL_TICK")
    workflow_id = column(String(128), nullable=True)
    temporal_namespace = column(String(64), nullable=True)
    last_dispatched_at = column(DateTime(timezone=True), nullable=True)
    last_node_error = column(JSON, nullable=True)
    last_browser_error = column(JSON, nullable=True)


class Registry:
    org_id = column(String(64), nullable=True)  # NULL denotes legacy LOCAL_TICK only
    deployment_mode = column(
        String(24), nullable=False, server_default="LOCAL_ISOLATED"
    )
    status = column(String(16), nullable=False, server_default="ONLINE")
    draining = column(Boolean, nullable=False, server_default=false())
    temporal_task_queue = column(String(96), nullable=True)
    max_concurrency = column(Integer, nullable=False, server_default="1")
    active_runs = column(Integer, nullable=False, server_default="0")
    browser_runners = column(JSON, nullable=False, server_default="[]")
    active_lease_ids = column(JSON, nullable=False, server_default="[]")
    docker_ready = column(Boolean, nullable=False, server_default=false())
    preview_proxy_endpoint = column(String(256), nullable=True)
