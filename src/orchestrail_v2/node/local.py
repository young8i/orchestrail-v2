"""Offline consumer, strictly limited to LOCAL_TICK runs."""

from sqlalchemy import select, update
from ..persistence import models as m
from . import registry


def pending(factory):
    from ..api import drill190
    from ..api.engine import heartbeat, NODE

    drill = drill190.isolated(factory)
    if drill:
        return drill190.pending(factory, drill)
    if registry.mode() != "LOCAL_TICK":
        return []
    heartbeat(factory)
    with factory.begin() as db:
        from ..api.evidence import purge_replaced

        from ..api.lifecycle import maintenance

        from ..api import lab
        from ..api.control import expired

        for key in tuple(lab.SERVERS):
            current = db.get(m.TestServiceLeaseRow, key)
            if current and (current.status != "HANDOFF" or expired(current.expires_at)):
                lab.release(key)
        maintenance(db)
        purge_replaced(db)
        lease = m.TestServiceLeaseRow
        db.execute(
            update(lease)
            .where(lease.status == "READY", lease.expires_at <= m.utcnow())
            .values(status="STOPPED_EXPIRED")
        )
        commands = db.scalars(
            select(m.OutboxRow.id)
            .join(m.TaskRunRow, m.OutboxRow.run_id == m.TaskRunRow.id)
            .where(
                m.OutboxRow.dispatch_status == "PENDING",
                m.TaskRunRow.dispatch_mode == "LOCAL_TICK",
            )
        ).all()
        runs = db.execute(
            select(m.TaskRow.active_run_id, m.TaskRow.state_version)
            .join(m.TaskRunRow, m.TaskRunRow.id == m.TaskRow.active_run_id)
            .join(m.Execution, m.Execution.run_id == m.TaskRunRow.id)
            .where(
                m.TaskRunRow.node_id == NODE,
                m.TaskRunRow.dispatch_mode == "LOCAL_TICK",
                m.TaskRunRow.status.in_(["RUNNING", "CANCELLING"]),
            )
        ).all()
        return [dict(command=c) for c in commands] + [
            dict(run_id=r, expected=v) for r, v in runs
        ]
