from pydantic import BaseModel, Field
from orchestrail_v2.persistence.models import TaskRow, UserRow, UserAccessRow
from .auth import Key, roles, once
from .errors import responses, fail


class AccessToggleRequest(BaseModel):
    user_id: str
    task_id: str
    can_read_material: bool
    revoked: bool
    revoke_reason: str | None = Field(None, max_length=256)


class AccessResult(BaseModel):
    updated: bool


def install_access(app, broker, Actor, DB):
    @app.post("/v2/_sandbox/access", responses=responses(401, 403, 404, 409, 422))
    def toggle(
        body: AccessToggleRequest, key: Key, actor: Actor, db: DB
    ) -> AccessResult:
        """仅沙箱：项目 OPS 可模拟授权与撤权。"""
        task = db.get(TaskRow, body.task_id)
        user = db.get(UserRow, body.user_id)
        if (
            not task
            or not user
            or task.org_id != actor["org_id"]
            or user.org_id != actor["org_id"]
        ):
            fail(404)
        if "OPS" not in roles(db, actor, task.project_id):
            fail(403, "ROLE_FORBIDDEN")

        changed = False

        def change():
            nonlocal changed
            changed = True
            db.merge(UserAccessRow(**body.model_dump()))

        result = once(
            db,
            db.get(UserRow, actor["id"]),
            key,
            "access",
            task.id,
            body.model_dump_json(),
            {"updated": True},
            change,
        )
        if changed and not broker.pg:
            broker.publish(
                task.id, user.id, revoke=body.revoked or not body.can_read_material
            )
        return result
