import os
import re
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.audit import AuditLog
from app.models.auth import User
from app.models.workspace import WorkspaceInvitation
from app.schemas.workspace import Role
from app.security.passwords import verify_password

pytestmark = pytest.mark.integration
ORIGIN = "http://localhost:8080"
MAILPIT_API = os.getenv("MAILPIT_API_URL", "http://mailpit:8025/api/v1")


def register(client, email: str, password: str = "long-test-password-93"):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Integration User", "password": password},
    )
    assert response.status_code == 201, response.text
    return response


def bearer(response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def invitation_token_from_mail(recipient: str) -> str:
    with httpx.Client(timeout=3) as client:
        for _ in range(30):
            messages = client.get(f"{MAILPIT_API}/messages").raise_for_status().json()["messages"]
            for item in messages:
                message_id = item.get("ID", item.get("Id", item.get("id")))
                if message_id is None:
                    continue
                message = client.get(f"{MAILPIT_API}/message/{message_id}").raise_for_status().json()
                if recipient.lower() not in str(message).lower():
                    continue
                text = str(message.get("Text", message.get("text", "")))
                match = re.search(r"/invitations/accept#token=([A-Za-z0-9_-]+)", text)
                if match:
                    return match.group(1)
            time.sleep(0.1)
    raise AssertionError(f"No invitation email received for {recipient}")


def test_registration_duplicate_password_hash_and_audit(client, integration_connection):
    email = f"{UUID(int=1)}-{id(client)}@example.com"
    response = register(client, email)
    user_id = UUID(response.json()["user"]["id"])
    with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
        user = db.get(User, user_id)
        assert user is not None
        assert user.password_hash != "long-test-password-93"
        assert verify_password(user.password_hash, "long-test-password-93")
        assert db.scalar(
            select(AuditLog.id).where(
                AuditLog.actor_user_id == user_id,
                AuditLog.action == "auth.register",
            )
        )
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"email": email.upper(), "full_name": "Duplicate", "password": "long-test-password-93"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "email_exists"
    assert "httponly" in response.headers["set-cookie"].lower()


def test_login_invalid_password_and_rate_limiting_audit(client, integration_connection):
    email = f"bad-login-{id(client)}@example.com"
    register(client, email)
    bad = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "wrong-password"},
    )
    assert bad.status_code == 401
    assert bad.json()["detail"]["code"] == "invalid_credentials"

    with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
        failed = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "auth.login_failed",
                AuditLog.metadata_json["email"].as_string() == email,
            )
        )
        assert failed is not None
        assert "password" not in failed.metadata_json

    for _ in range(settings.login_rate_limit - 1):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "incorrect-password"},
        )
        assert response.status_code == 401
    limited = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "incorrect-password"},
    )
    assert limited.status_code == 429


def test_ip_rate_limit_uses_the_client_address(client):
    email = f"ip-limit-{id(client)}@example.com"
    register(client, email)

    for attempt in range(settings.login_rate_limit):
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": f"unknown-{attempt}-{id(client)}@example.com",
                "password": "incorrect-password",
            },
        )
        assert response.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "long-test-password-93"},
    )
    assert blocked.status_code == 429

    with TestClient(client.app, client=("192.0.2.254", 45001)) as second_client:
        allowed = second_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "long-test-password-93"},
        )
    assert allowed.status_code == 200


def test_login_refresh_rotation_reuse_revokes_family(client):
    email = f"refresh-{id(client)}@example.com"
    register(client, email)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "long-test-password-93"},
    )
    assert login.status_code == 200
    original_refresh = client.cookies.get("flowforge_refresh")
    assert original_refresh

    rotated = client.post("/api/v1/auth/refresh", headers={"Origin": ORIGIN})
    assert rotated.status_code == 200
    replacement = client.cookies.get("flowforge_refresh")
    assert replacement and replacement != original_refresh

    with TestClient(
        client.app,
        client=("127.0.0.199", 45000),
        cookies={"flowforge_refresh": original_refresh},
    ) as replay_client:
        replay = replay_client.post("/api/v1/auth/refresh", headers={"Origin": ORIGIN})
    assert replay.status_code == 401
    assert replay.json()["detail"]["code"] == "refresh_reuse"
    assert client.get("/api/v1/auth/me", headers=bearer(rotated)).status_code == 401


def test_invalid_expired_tokens_and_refresh_origin(client):
    email = f"token-{id(client)}@example.com"
    register(client, email)
    invalid = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid"})
    assert invalid.status_code == 401

    expired = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "sid": "00000000-0000-0000-0000-000000000002",
            "ver": 0,
            "iat": datetime.now(UTC) - timedelta(minutes=2),
            "exp": datetime.now(UTC) - timedelta(minutes=1),
            "type": "access",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired}"},
    ).status_code == 401

    csrf = client.post("/api/v1/auth/refresh", headers={"Origin": "https://attacker.invalid"})
    assert csrf.status_code == 403


def test_logout_revokes_access_and_clears_refresh_cookie(client):
    login = register(client, f"logout-{id(client)}@example.com")
    logout = client.post("/api/v1/auth/logout", headers=bearer(login))
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me", headers=bearer(login)).status_code == 401
    assert "max-age=0" in logout.headers["set-cookie"].lower()


def test_password_change_revokes_old_access_and_rotates_session(client):
    email = f"password-{id(client)}@example.com"
    login = register(client, email)
    changed = client.post(
        "/api/v1/auth/change-password",
        headers=bearer(login),
        json={
            "current_password": "long-test-password-93",
            "new_password": "another-long-password-94",
        },
    )
    assert changed.status_code == 200
    assert client.get("/api/v1/auth/me", headers=bearer(login)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer(changed)).status_code == 200
    assert client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "long-test-password-93"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "another-long-password-94"},
    ).status_code == 200


def test_profile_update_persists_and_audits(client, integration_connection):
    registration = register(client, f"profile-{id(client)}@example.com")
    response = client.patch(
        "/api/v1/auth/me",
        headers=bearer(registration),
        json={"full_name": "Updated Display Name"},
    )
    assert response.status_code == 200
    assert response.json()["full_name"] == "Updated Display Name"
    assert client.get("/api/v1/auth/me", headers=bearer(registration)).json()[
        "full_name"
    ] == "Updated Display Name"

    with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
        assert db.scalar(
            select(AuditLog.id).where(
                AuditLog.actor_user_id == UUID(registration.json()["user"]["id"]),
                AuditLog.action == "auth.profile_updated",
            )
        )

    invalid = client.patch(
        "/api/v1/auth/me",
        headers=bearer(registration),
        json={"full_name": "   "},
    )
    assert invalid.status_code == 422


def test_workspace_owner_listing_permissions_and_tenant_isolation(client):
    owner = register(client, f"owner-{id(client)}@example.com")
    created = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Audit Team"},
    )
    assert created.status_code == 201
    workspace_id = created.json()["id"]
    assert created.json()["role"] == Role.OWNER.value
    listed = client.get("/api/v1/workspaces", headers=bearer(owner))
    assert any(workspace["id"] == workspace_id for workspace in listed.json())
    assert client.get(
        f"/api/v1/workspaces/{workspace_id}",
        headers=bearer(owner),
    ).status_code == 200

    outsider = register(client, f"outsider-{id(client)}@example.com")
    denied = client.get(
        f"/api/v1/workspaces/{workspace_id}",
        headers=bearer(outsider),
    )
    assert denied.status_code == 404
    assert denied.json()["detail"]["code"] == "workspace_not_found"


def test_nonmember_cannot_use_any_workspace_scoped_endpoint(client):
    owner = register(client, f"routes-owner-{id(client)}@example.com")
    outsider_email = f"routes-outsider-{id(client)}@example.com"
    outsider = register(client, outsider_email)
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Tenant boundary"},
    ).json()
    invitation = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": f"member-{id(client)}@example.com", "role": "viewer"},
    )
    assert invitation.status_code == 201
    member_email = invitation.json()["email"]
    member_token = invitation_token_from_mail(member_email)
    member = register(client, member_email)
    assert client.post(
        "/api/v1/invitations/accept",
        headers=bearer(member),
        json={"token": member_token},
    ).status_code == 200
    member_row = next(
        row
        for row in client.get(
            f"/api/v1/workspaces/{workspace['id']}/members",
            headers=bearer(owner),
        ).json()
        if row["email"] == member_email
    )

    workspace_id = workspace["id"]
    member_id = member_row["member_id"]
    denied = [
        client.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(outsider)),
        client.patch(
            f"/api/v1/workspaces/{workspace_id}",
            headers=bearer(outsider),
            json={"name": "Unauthorized"},
        ),
        client.delete(f"/api/v1/workspaces/{workspace_id}", headers=bearer(outsider)),
        client.get(
            f"/api/v1/workspaces/{workspace_id}/members",
            headers=bearer(outsider),
        ),
        client.post(
            f"/api/v1/workspaces/{workspace_id}/invitations",
            headers=bearer(outsider),
            json={"email": "victim@example.com", "role": "viewer"},
        ),
        client.patch(
            f"/api/v1/workspaces/{workspace_id}/members/{member_id}",
            headers=bearer(outsider),
            json={"role": "operator"},
        ),
        client.delete(
            f"/api/v1/workspaces/{workspace_id}/members/{member_id}",
            headers=bearer(outsider),
        ),
    ]
    assert [response.status_code for response in denied] == [404] * len(denied)
    assert client.get("/api/v1/workspaces", headers=bearer(outsider)).json() == []
    assert client.post(
        "/api/v1/invitations/accept",
        headers=bearer(outsider),
        json={"token": member_token},
    ).status_code == 404


def test_workspace_update_archive_and_member_removal(client, integration_connection):
    owner = register(client, f"lifecycle-owner-{id(client)}@example.com")
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Before update"},
    ).json()
    updated = client.patch(
        f"/api/v1/workspaces/{workspace['id']}",
        headers=bearer(owner),
        json={"name": "After update"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "After update"

    guest = register(client, f"lifecycle-guest-{id(client)}@example.com")
    invitation = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": guest.json()["user"]["email"], "role": "viewer"},
    ).json()
    assert invitation["delivery_status"] == "sent"
    assert "invitation_token" not in invitation
    token = invitation_token_from_mail(guest.json()["user"]["email"])
    accepted = client.post(
        "/api/v1/invitations/accept",
        headers=bearer(guest),
        json={"token": token},
    )
    assert accepted.status_code == 200
    denied_update = client.patch(
        f"/api/v1/workspaces/{workspace['id']}",
        headers=bearer(guest),
        json={"name": "Unauthorized update"},
    )
    assert denied_update.status_code == 403

    removed = client.delete(
        f"/api/v1/workspaces/{workspace['id']}/members/{accepted.json()['member_id']}",
        headers=bearer(owner),
    )
    assert removed.status_code == 204
    assert client.get(
        f"/api/v1/workspaces/{workspace['id']}",
        headers=bearer(guest),
    ).status_code == 404

    archived = client.delete(
        f"/api/v1/workspaces/{workspace['id']}",
        headers=bearer(owner),
    )
    assert archived.status_code == 204
    assert client.get(
        f"/api/v1/workspaces/{workspace['id']}",
        headers=bearer(owner),
    ).status_code == 404

    with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
        actions = set(
            db.scalars(
                select(AuditLog.action).where(
                    AuditLog.workspace_id == UUID(workspace["id"])
                )
            )
        )
    assert {
        "workspace.updated",
        "workspace.invitation_created",
        "workspace.invitation_accepted",
        "workspace.member_removed",
        "workspace.archived",
    } <= actions


def test_invitation_acceptance_and_duplicate_membership(client):
    owner = register(client, f"inviter-{id(client)}@example.com")
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Invitations"},
    ).json()
    guest = register(client, f"invitee-{id(client)}@example.com")
    invited = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": guest.json()["user"]["email"], "role": "viewer"},
    )
    assert invited.status_code == 201
    assert invited.json()["delivery_status"] == "sent"
    assert "invitation_token" not in invited.json()
    token = invitation_token_from_mail(guest.json()["user"]["email"])
    accepted = client.post(
        "/api/v1/invitations/accept",
        headers=bearer(guest),
        json={"token": token},
    )
    assert accepted.status_code == 200
    assert accepted.json()["role"] == Role.VIEWER.value
    repeated = client.post(
        "/api/v1/invitations/accept",
        headers=bearer(guest),
        json={"token": token},
    )
    assert repeated.status_code == 404

    members = client.get(
        f"/api/v1/workspaces/{workspace['id']}/members",
        headers=bearer(owner),
    )
    assert {item["email"] for item in members.json()} == {
        owner.json()["user"]["email"],
        guest.json()["user"]["email"],
    }


def test_role_enforcement_and_last_owner_protection(client):
    owner = register(client, f"role-owner-{id(client)}@example.com")
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Roles"},
    ).json()
    owner_member = client.get(
        f"/api/v1/workspaces/{workspace['id']}/members",
        headers=bearer(owner),
    ).json()[0]
    last_owner = client.patch(
        f"/api/v1/workspaces/{workspace['id']}/members/{owner_member['member_id']}",
        headers=bearer(owner),
        json={"role": "viewer"},
    )
    assert last_owner.status_code == 409
    assert last_owner.json()["detail"]["code"] == "last_owner"

    invite = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": f"viewer-{id(client)}@example.com", "role": "viewer"},
    )
    assert invite.status_code == 201
    outsider = register(client, f"nonmember-{id(client)}@example.com")
    forbidden = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(outsider),
        json={"email": f"other-{id(client)}@example.com", "role": "viewer"},
    )
    assert forbidden.status_code == 404


def test_administrator_cannot_grant_administrator_or_owner(client):
    owner = register(client, f"privilege-owner-{id(client)}@example.com")
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Administrator restrictions"},
    ).json()
    admin_email = f"privilege-admin-{id(client)}@example.com"
    invitation = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": admin_email, "role": "administrator"},
    )
    assert invitation.status_code == 201
    token = invitation_token_from_mail(admin_email)
    admin = register(client, admin_email)
    assert client.post(
        "/api/v1/invitations/accept",
        headers=bearer(admin),
        json={"token": token},
    ).status_code == 200

    denied_invitation = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(admin),
        json={"email": f"new-admin-{id(client)}@example.com", "role": "administrator"},
    )
    assert denied_invitation.status_code == 403
    admin_member = next(
        member
        for member in client.get(
            f"/api/v1/workspaces/{workspace['id']}/members",
            headers=bearer(owner),
        ).json()
        if member["email"] == admin_email
    )
    denied_promotion = client.patch(
        f"/api/v1/workspaces/{workspace['id']}/members/{admin_member['member_id']}",
        headers=bearer(admin),
        json={"role": "owner"},
    )
    assert denied_promotion.status_code == 403


def test_expired_invitation_is_rejected(client, integration_connection):
    owner = register(client, f"expired-owner-{id(client)}@example.com")
    workspace = client.post(
        "/api/v1/workspaces",
        headers=bearer(owner),
        json={"name": "Expired invitations"},
    ).json()
    invitee_email = f"expired-invitee-{id(client)}@example.com"
    invitation = client.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations",
        headers=bearer(owner),
        json={"email": invitee_email, "role": "viewer"},
    )
    assert invitation.status_code == 201
    token = invitation_token_from_mail(invitee_email)
    invitee = register(client, invitee_email)
    with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
        row = db.scalar(
            select(WorkspaceInvitation).where(
                WorkspaceInvitation.id == UUID(invitation.json()["id"])
            )
        )
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    response = client.post(
        "/api/v1/invitations/accept",
        headers=bearer(invitee),
        json={"token": token},
    )
    assert response.status_code == 404
