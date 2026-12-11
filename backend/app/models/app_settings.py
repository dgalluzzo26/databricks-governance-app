"""App-wide runtime settings (not tied to data-access sync)."""

from __future__ import annotations

from pydantic import Field, field_validator

from backend.app.models.base import ApiModel


class AppSettings(ApiModel):
    """Admin-editable app runtime settings.

    Attributes:
        disable_metadata_cache: When true, shared Unity Catalog metadata reads (Access Explorer,
            Attribute Explorer, policy lists, enrolled catalogs) bypass the in-process cache so
            tag and policy changes show up on the next request. Intended for demos; leave false
            in normal use.
        subscriptions_require_admin_approval: When true, subscriptions created by approvers
            wait for an app admin to approve them. Admin-created subscriptions are always
            approved on creation.
        subscription_max_days: Longest allowed subscription window (start to end), in days.
        hidden_schemas: Schema names (case-insensitive) hidden from Access Explorer's tree
            browser and table search (for example, staging schemas like ``ssz``).
    """

    disable_metadata_cache: bool = False
    subscriptions_require_admin_approval: bool = True
    subscription_max_days: int = Field(default=365, ge=1, le=3650)
    hidden_schemas: list[str] = Field(default_factory=list)

    @field_validator("hidden_schemas")
    @classmethod
    def _normalize_hidden_schemas(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            cleaned = (item or "").strip().lower()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
        return out
