"""GET /documents/workflows*: the workflow visibility rule against real Postgres."""

import pytest

from tests.integration.sqla_phase4a.conftest import (
    Db,
    ExecApi,
    MakeUser,
    Member,
    chain,
    node,
)

pytestmark = pytest.mark.integration

_PLAINTEXT_TOKEN = "super-secret-jira-token-123"


async def _doc(exec_api: ExecApi, who: Member, workflow_id: str) -> int:
    resp = await exec_api.client.get(f"/documents/workflows/{workflow_id}", headers=who.headers)
    return resp.status_code


async def _listed_ids(exec_api: ExecApi, who: Member) -> set[str]:
    resp = await exec_api.client.get("/documents/workflows?limit=200", headers=who.headers)
    assert resp.status_code == 200, resp.text
    return {item["id"] for item in resp.json()["items"]}


async def test_private_workflow_is_404_for_a_non_owner(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(member)
    assert await _doc(exec_api, member, wf) == 200
    assert await _doc(exec_api, other, wf) == 404


async def test_assigned_end_user_can_open_unassigned_cannot(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    assigned = await make_user()
    stranger = await make_user()
    wf = await db.seed_workflow(member)
    await db.assign(wf, assigned.id, member.id)
    assert await _doc(exec_api, assigned, wf) == 200
    assert await _doc(exec_api, stranger, wf) == 404
    assert wf in await _listed_ids(exec_api, assigned)


async def test_admin_opens_everything_and_lists_it(
    db: Db, admin: Member, member: Member, exec_api: ExecApi
) -> None:
    wf = await db.seed_workflow(member)
    assert await _doc(exec_api, admin, wf) == 200
    assert wf in await _listed_ids(exec_api, admin)


async def test_list_excludes_other_users_private_workflows(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(member)
    assert wf in await _listed_ids(exec_api, member)
    assert wf not in await _listed_ids(exec_api, other)


async def test_public_workflow_opens_by_id_but_is_not_listed_for_a_non_owner(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    """The by-id rule is wider than the list: any signed-in user may open a public page."""
    other = await make_user()
    wf = await db.seed_workflow(member, is_public=True)
    assert await _doc(exec_api, other, wf) == 200
    assert wf not in await _listed_ids(exec_api, other)


async def test_jira_api_token_is_never_returned(db: Db, member: Member, exec_api: ExecApi) -> None:
    nodes, edges = chain(node("j", "jira", apiToken=_PLAINTEXT_TOKEN, jiraUrl="https://x.example"))
    wf = await db.seed_workflow(member, nodes=nodes, edges=edges)
    resp = await exec_api.client.get(f"/documents/workflows/{wf}", headers=member.headers)
    assert resp.status_code == 200, resp.text
    assert _PLAINTEXT_TOKEN not in resp.text
