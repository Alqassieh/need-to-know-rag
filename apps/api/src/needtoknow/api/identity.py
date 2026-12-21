"""Who is calling. For now: a development tenant and user from settings."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from needtoknow.config import Settings
from needtoknow.db.models import Classification, Tenant, User
from needtoknow.db.session import get_session
from needtoknow.domains.ingestion.upload import Uploader

DEV_ENVS = frozenset({"dev", "test"})


def get_identity(request: Request, session: Annotated[Session, Depends(get_session)]) -> Uploader:
    # TODO(phase-2): identity from session (OIDC); remove the dev tenant and user.
    settings: Settings = request.app.state.settings
    if settings.app_env not in DEV_ENVS:
        raise HTTPException(status_code=401, detail="Authentication is not configured.")

    session.execute(
        insert(Tenant)
        .values(slug=settings.dev_tenant_slug, name="Development tenant")
        .on_conflict_do_nothing(index_elements=["slug"])
    )
    tenant = session.scalars(select(Tenant).where(Tenant.slug == settings.dev_tenant_slug)).one()
    session.execute(
        insert(User)
        .values(
            tenant_id=tenant.id,
            email=settings.dev_user_email,
            display_name="Development user",
            department="engineering",
            role="admin",
            clearance=Classification.RESTRICTED,
        )
        .on_conflict_do_nothing()
    )
    user = session.scalars(
        select(User).where(
            User.tenant_id == tenant.id,
            func.lower(User.email) == settings.dev_user_email.lower(),
        )
    ).one()
    session.commit()
    return Uploader(tenant_id=tenant.id, tenant_slug=tenant.slug, user_id=user.id)
