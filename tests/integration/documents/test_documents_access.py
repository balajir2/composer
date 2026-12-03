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
    resp = await exec_api.client.get("/documents/workflows?limit=100", headers=who.headers)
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


async def _can_edit(exec_api: ExecApi, who: Member, workflow_id: str) -> bool:
    resp = await exec_api.client.get(f"/documents/workflows/{workflow_id}", headers=who.headers)
    assert resp.status_code == 200, resp.text
    return bool(resp.json()["canEdit"])


async def _put_status(exec_api: ExecApi, who: Member, workflow_id: str) -> int:
    got = await exec_api.client.get(f"/workflows/{workflow_id}", headers=who.headers)
    assert got.status_code == 200, got.text
    body = got.json()
    resp = await exec_api.client.put(
        f"/workflows/{workflow_id}",
        json={
            "name": body["name"],
            "nodes": body["nodes"],
            "edges": body["edges"],
            "isPublic": body["isPublic"],  # PUT replaces every field; keep the page public
        },
        headers=who.headers,
    )
    return resp.status_code


async def test_can_edit_follows_the_put_rule_for_every_kind_of_viewer(
    db: Db, admin: Member, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    """canEdit is true exactly when PUT /workflows/{id} would accept the caller."""
    assigned = await make_user()
    viewer = await make_user()
    wf = await db.seed_workflow(member, is_public=True)
    await db.assign(wf, assigned.id, member.id)

    expected = {"owner": True, "assigned": True, "admin": True, "public viewer": False}
    people = {"owner": member, "assigned": assigned, "admin": admin, "public viewer": viewer}
    for label, who in people.items():
        assert await _can_edit(exec_api, who, wf) is expected[label], label
        put = await _put_status(exec_api, who, wf)
        assert (put == 200) is expected[label], (label, put)
        if not expected[label]:
            assert put == 403


async def test_owner_assignee_and_admin_get_can_edit_true(
    db: Db, admin: Member, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    assigned = await make_user()
    wf = await db.seed_workflow(member)
    await db.assign(wf, assigned.id, member.id)
    assert await _can_edit(exec_api, member, wf) is True
    assert await _can_edit(exec_api, assigned, wf) is True
    assert await _can_edit(exec_api, admin, wf) is True


async def test_non_owner_of_a_public_workflow_gets_can_edit_false(
    db: Db, member: Member, make_user: MakeUser, exec_api: ExecApi
) -> None:
    other = await make_user()
    wf = await db.seed_workflow(member, is_public=True)
    assert await _can_edit(exec_api, other, wf) is False


async def test_put_and_documents_share_one_edit_helper(
    db: Db,
    member: Member,
    make_user: MakeUser,
    exec_api: ExecApi,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Flip the shared helper and both routes follow; neither re-implements the rule."""
    import src.api.documents as documents_api
    import src.api.workflows as workflows_api

    async def deny(*_args: object, **_kwargs: object) -> bool:
        return False

    other = await make_user()
    wf = await db.seed_workflow(member)
    assert workflows_api.can_edit_workflow is documents_api.can_edit_workflow
    monkeypatch.setattr(workflows_api, "can_edit_workflow", deny)
    monkeypatch.setattr(documents_api, "can_edit_workflow", deny)
    assert await _can_edit(exec_api, member, wf) is False
    assert await _put_status(exec_api, member, wf) == 403
    assert other.id != member.id
