"""App-managed mask rule registry and the metastore variant column-mask pack.

A mask rule is a ``mask_rule`` governed tag value describing how a governed column is
presented to callers who lack the required sensitivity grant (full redaction, keep email
domain, salted joinable hash, custom SQL expression, ...). The registry lives in primary
storage and is mirrored to Unity Catalog Delta tables; every change regenerates the
``apply_mask_rule`` UDF, and ``ensure_pack`` recreates the metastore ``COLUMN MASK`` policy.
Custom expressions must pass a sample-based validation that issues a short-lived HMAC token
before they can be saved, and can be drafted with a serving-endpoint LLM.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from backend.app.clients.cache import TtlCache
from backend.app.clients.sql import SqlExecutor, quote_identifier, string_literal
from backend.app.clients.workspace import WorkspaceClientFactory
from backend.app.core.config import AppConfig
from backend.app.core.errors import InvalidRequestError, NotFoundError, UpstreamError
from backend.app.models.audit import AuditEvent
from backend.app.models.data_access import DataAccessSettings
from backend.app.models.mask_rule import (
    MaskHandler,
    MaskHandlerDraft,
    MaskHandlerDraftRequest,
    MaskHandlerSampleResult,
    MaskHandlerValidateRequest,
    MaskHandlerValidateResult,
    MaskingConfigStatus,
    MaskRuleDefinition,
    MaskRuleKind,
    MaskRuleList,
    MaskRulePackStatus,
    UpsertMaskRuleRequest,
)
from backend.app.models.user import CurrentUser
from backend.app.repositories.base import StorageProvider
from backend.app.services import abac_udfs
from backend.app.services.governed_tags import GovernedTagService
from backend.app.services.mask_handler_sql import (
    build_apply_mask_rule_sql,
    build_resolve_handler_sql,
    expected_custom_keys,
    sanitize_expression,
    substitute_v,
)
from backend.app.services.tasks import step, step_detail

logger = logging.getLogger(__name__)

JOINABLE_SALT_KEY = "joinable_salt"
VALIDATION_TTL_SECONDS = 15 * 60
DEFAULT_SAMPLES = ["alice@gmail.com", "555-123-4567", "plaintext", "ABCDEFGH"]

DEFAULT_RULES: list[tuple[str, str, MaskHandler, dict]] = [
    ("full", "Full redact", MaskHandler.FULL, {}),
    ("email", "Keep email domain", MaskHandler.EMAIL, {}),
    ("phone", "Keep last 4 phone digits", MaskHandler.PHONE, {}),
    ("joinable", "Deterministic hash for joins", MaskHandler.JOINABLE, {}),
    ("keep_last_4", "Keep last 4 characters", MaskHandler.KEEP_LAST_N, {"n": 4}),
]

PROTECTED_RULE_KEYS = {"full"}


# First-start seeding of the built-in rules. The state blob lives in app settings so every
# instance and every restart sees it: absent = never tried, "pending" = started but not
# finished (retried on the next start), "done" = finished or skipped (never repeated).
def _sql_tag(key: str) -> str:
    """Governed tag name as it appears inside a single-quoted SQL literal (lowercase, escaped)."""
    return key.strip().lower().replace("'", "''")


BOOTSTRAP_KEY = "mask_rules_bootstrap"
_BOOTSTRAP_LOCK_KEY = "mask_rules_bootstrap_lock"
_BOOTSTRAP_LOCK_STALE = timedelta(minutes=10)

BOOTSTRAP_ACTOR = CurrentUser(
    user_name="system",
    email="governance-app@local",
    display_name="App bootstrap",
    is_admin=True,
)

_JSON_BLOCK = re.compile(r"\{[\s\S]*\}")


class MaskRuleService:
    """App-managed mask_rule registry mirrored to UC; regenerates apply_mask_rule for customs.

    Args:
        config: App configuration (catalog/schema names, policy name, LLM endpoint, secrets).
        sql: SQL executor used for UDF/policy DDL, grants, and validation queries.
        storage: Primary storage for mask rules, masking config, and audit events.
        governed_tags: Governed tag service used to keep ``mask_rule`` tag values in sync.
        metadata_cache: Cache whose ABAC policy entries are invalidated after policy changes.
        mirror_sql: SQL executor for UC mirror table writes; defaults to ``sql``.
        workspace: Workspace client factory for LLM drafting and SP ids for EXCEPT/grants.
        policy_exceptions: Optional ``PolicyExceptionService`` supplying EXCEPT principals.
    """

    def __init__(
        self,
        config: AppConfig,
        sql: SqlExecutor,
        storage: StorageProvider,
        governed_tags: GovernedTagService,
        metadata_cache: TtlCache | None = None,
        *,
        mirror_sql: SqlExecutor | None = None,
        workspace: WorkspaceClientFactory | None = None,
        policy_exceptions=None,
    ) -> None:
        self._config = config
        self._sql = sql
        self._mirror_sql = mirror_sql or sql
        self._storage = storage
        self._governed_tags = governed_tags
        self._metadata_cache = metadata_cache
        self._workspace = workspace
        self._policy_exceptions = policy_exceptions
        self._bootstrap_lock = threading.Lock()

    def access_tag_keys(self) -> list[str]:
        """Ordered data-access governed tag keys from saved Data access settings."""
        raw = self._storage.settings.get_all().get("data_access")
        if not raw:
            return ["access_path"]
        try:
            saved = DataAccessSettings.model_validate(raw)
        except ValidationError:
            return ["access_path"]
        return [k.lower() for k in saved.access_tag_keys]

    def sensitivity_tag_keys(self) -> list[str]:
        """Ordered sensitivity governed tag keys from saved Data access settings."""
        raw = self._storage.settings.get_all().get("data_access")
        if not raw:
            return ["sensitivity"]
        try:
            saved = DataAccessSettings.model_validate(raw)
        except ValidationError:
            return ["sensitivity"]
        return [k.lower() for k in saved.sensitivity_tag_keys]

    def tag_keys(self) -> tuple[str, str]:
        """Governed tag keys ``(mask_rule, data_type)`` from the saved Data access settings.

        Falls back to the environment defaults (``MASK_RULE_TAG_KEY``, ``DATA_TYPE_TAG_KEY``)
        when no settings are saved yet or the saved blob is invalid.
        """
        fallback = (self._config.mask_rule_tag_key.lower(), self._config.data_type_tag_key.lower())
        raw = self._storage.settings.get_all().get("data_access")
        if not raw:
            return fallback
        try:
            saved = DataAccessSettings.model_validate(raw)
        except ValidationError:
            return fallback
        return (saved.mask_rule_tag_key.lower(), saved.data_type_tag_key.lower())

    @property
    def tag_key(self) -> str:
        """The governed tag key whose values name mask rules (saved setting, else env default)."""
        return self.tag_keys()[0]

    @property
    def definitions_table(self) -> str:
        """Quoted FQN of the UC mirror of the mask rule registry."""
        return ".".join(
            quote_identifier(p)
            for p in (self._config.app_catalog, self._config.app_schema, "mask_rule_definitions")
        )

    @property
    def config_table(self) -> str:
        """Quoted FQN of the UC masking config table (holds the joinable salt)."""
        return ".".join(
            quote_identifier(p) for p in (self._config.app_catalog, self._config.app_schema, "masking_config")
        )

    @property
    def function_name(self) -> str:
        """Quoted FQN of the ``mask_variant`` UDF used by the metastore column-mask policy."""
        return ".".join(
            quote_identifier(p)
            for p in (self._config.app_catalog, self._config.abac_function_schema, "mask_variant")
        )

    @property
    def apply_function_name(self) -> str:
        """Quoted FQN of the generated ``apply_mask_rule`` presentation UDF."""
        return ".".join(
            quote_identifier(p)
            for p in (
                self._config.app_catalog,
                self._config.abac_function_schema,
                "apply_mask_rule",
            )
        )

    @property
    def resolve_function_name(self) -> str:
        """Quoted FQN of the generated ``_resolve_mask_handler`` UDF."""
        return ".".join(
            quote_identifier(p)
            for p in (
                self._config.app_catalog,
                self._config.abac_function_schema,
                "_resolve_mask_handler",
            )
        )

    def list_rules(self) -> MaskRuleList:
        """List all mask rules from primary storage.

        Returns:
            The registered rules.
        """
        rules = self._storage.mask_rules.list_rules()
        return MaskRuleList(rules=rules, total=len(rules))

    def upsert_rule(self, request: UpsertMaskRuleRequest, actor: CurrentUser) -> MaskRuleDefinition:
        """Create or replace a mask rule and push it to Unity Catalog.

        Custom rules require a validation token previously issued by ``validate_handler``
        for the same sanitized expression and actor. Side effects: saves the rule, adds its
        key to the ``mask_rule`` governed tag, resyncs the UC mirror, regenerates the
        ``apply_mask_rule`` UDFs, and records a ``mask_rule.upserted`` audit event.

        Args:
            request: Rule key, description, kind, handler, params, and (for customs) the
                expression and validation token.
            actor: The admin making the change.

        Returns:
            The saved rule.

        Raises:
            InvalidRequestError: If a custom expression fails sanitization or its validation
                token is missing, expired, or does not match.
            UpstreamError: If the governed tag update or UC SQL fails.
        """
        now = datetime.now(UTC)
        validated_at: datetime | None = None
        expression: str | None = None
        if request.kind == MaskRuleKind.CUSTOM:
            expression = sanitize_expression(request.expression or "")
            self._require_validation_token(expression, actor.user_name, request.validation_token or "")
            validated_at = now
        rule = MaskRuleDefinition(
            rule_key=request.rule_key,
            description=request.description,
            kind=request.kind,
            handler=request.handler or request.rule_key,
            expression=expression,
            params=request.params,
            validated_at=validated_at,
            updated_by=actor.user_name,
            updated_at=now,
        )
        with step("Save rule to the registry"):
            saved = self._storage.mask_rules.upsert_rule(rule)
        with step("Add rule to mask_rule tag values"):
            self._governed_tags.ensure_values(self.tag_key, [saved.rule_key])
        self.sync_to_uc()
        self.regenerate_apply_mask_rule()
        self._audit(
            "mask_rule.upserted",
            actor.user_name,
            {
                "rule_key": saved.rule_key,
                "kind": saved.kind.value,
                "handler": saved.handler,
                "params": saved.params,
            },
        )
        return saved

    def delete_rule(self, rule_key: str, actor: CurrentUser) -> None:
        """Delete a mask rule and push the change to Unity Catalog.

        The governed tag value is left in place; columns still tagged with the deleted rule
        fall back to full redaction. Resyncs the UC mirror, regenerates the
        ``apply_mask_rule`` UDFs, and records a ``mask_rule.deleted`` audit event.

        Args:
            rule_key: Rule key (case-insensitive).
            actor: The admin making the change.

        Raises:
            InvalidRequestError: If the rule is protected (``full``).
            NotFoundError: If the rule does not exist.
            UpstreamError: If UC SQL fails.
        """
        key = rule_key.strip().lower()
        if key in PROTECTED_RULE_KEYS:
            raise InvalidRequestError(f"Cannot delete protected mask rule '{key}'")
        if not self._storage.mask_rules.delete_rule(key):
            raise NotFoundError(f"Mask rule '{rule_key}' was not found")
        self.sync_to_uc()
        self.regenerate_apply_mask_rule()
        self._audit("mask_rule.deleted", actor.user_name, {"rule_key": key})

    def seed_defaults(self, actor: CurrentUser) -> MaskRuleList:
        """Add any missing built-in default rules and a joinable salt.

        Existing rules and an existing salt are left untouched. Also adds the default keys
        to the ``mask_rule`` governed tag, resyncs the UC mirror, regenerates the
        ``apply_mask_rule`` UDFs, and records a ``mask_rule.seeded`` audit event.

        Args:
            actor: The admin seeding the registry.

        Returns:
            All rules after seeding.

        Raises:
            UpstreamError: If the governed tag update or UC SQL fails.
        """
        for key, description, handler, params in DEFAULT_RULES:
            existing = self._storage.mask_rules.get_rule(key)
            if existing is not None:
                continue
            self._storage.mask_rules.upsert_rule(
                MaskRuleDefinition(
                    rule_key=key,
                    description=description,
                    kind=MaskRuleKind.BUILTIN,
                    handler=handler.value,
                    expression=None,
                    params=params,
                    updated_by=actor.user_name,
                    updated_at=datetime.now(UTC),
                )
            )
        if not self._storage.mask_rules.get_config(JOINABLE_SALT_KEY):
            self._storage.mask_rules.put_config(JOINABLE_SALT_KEY, secrets.token_hex(32), actor.user_name)
        with step("Add defaults to mask_rule tag values"):
            self._governed_tags.ensure_values(self.tag_key, [key for key, *_ in DEFAULT_RULES])
        self.sync_to_uc()
        self.regenerate_apply_mask_rule()
        self._audit("mask_rule.seeded", actor.user_name, {"count": len(DEFAULT_RULES)})
        return self.list_rules()

    def bootstrap_defaults(self, actor: CurrentUser = BOOTSTRAP_ACTOR) -> bool:
        """Seed the built-in rules once for a new app; never touch an app that has rules.

        Called at app start. An app that already has rules (an existing deployment) is marked
        done and left alone, so rules an admin removed are not brought back. A first attempt
        that fails part way (for example before the admin credentials are ready) stays
        ``pending`` and is retried on the next start; seeding only adds missing defaults. A
        shared lease keeps two app instances from seeding at once, which would otherwise risk
        two different joinable salts.

        Args:
            actor: Principal recorded on the audit events; defaults to the system actor.

        Returns:
            True when this call seeded the defaults, False when nothing needed doing or another
            instance holds the lease.

        Raises:
            UpstreamError: If the governed tag update or UC SQL fails (state stays pending).
        """
        state = self._bootstrap_state()
        if state == "done":
            return False
        if state is None and self._storage.mask_rules.list_rules():
            self._write_bootstrap_state("done", actor)
            return False

        run_id = str(uuid.uuid4())
        if not self._acquire_bootstrap_lease(run_id):
            return False
        try:
            # Re-check after taking the lease so a peer that just finished is not repeated.
            if self._bootstrap_state() == "done":
                return False
            self._write_bootstrap_state("pending", actor)
            self.seed_defaults(actor)
            self._write_bootstrap_state("done", actor)
            return True
        finally:
            self._release_bootstrap_lease(run_id)

    def _bootstrap_state(self) -> str | None:
        """Return the stored bootstrap state (``pending`` / ``done``), or None if never tried."""
        raw = self._storage.settings.get_all().get(BOOTSTRAP_KEY)
        state = raw.get("state") if isinstance(raw, dict) else None
        return str(state) if state else None

    def _write_bootstrap_state(self, state: str, actor: CurrentUser) -> None:
        """Persist the bootstrap state with a timestamp."""
        self._storage.settings.put_many(
            {BOOTSTRAP_KEY: {"state": state, "at": datetime.now(UTC).isoformat()}},
            actor.user_name,
        )

    def _acquire_bootstrap_lease(self, run_id: str) -> bool:
        """Take the seeding lease unless a non-stale lease is held by another instance."""
        with self._bootstrap_lock:
            current = self._storage.settings.get_all().get(_BOOTSTRAP_LOCK_KEY) or {}
            held_at = current.get("started_at") if isinstance(current, dict) else None
            if held_at:
                try:
                    when = datetime.fromisoformat(str(held_at).replace("Z", "+00:00"))
                except ValueError:
                    when = None
                if when is not None and datetime.now(UTC) - when < _BOOTSTRAP_LOCK_STALE:
                    return False
            self._storage.settings.put_many(
                {_BOOTSTRAP_LOCK_KEY: {"run_id": run_id, "started_at": datetime.now(UTC).isoformat()}},
                "system",
            )
            return True

    def _release_bootstrap_lease(self, run_id: str) -> None:
        """Clear the seeding lease if it still belongs to ``run_id``."""
        with self._bootstrap_lock:
            current = self._storage.settings.get_all().get(_BOOTSTRAP_LOCK_KEY) or {}
            if isinstance(current, dict) and current.get("run_id") == run_id:
                self._storage.settings.put_many({_BOOTSTRAP_LOCK_KEY: {}}, "system")

    def ensure_salt(self, actor: CurrentUser, *, rotate: bool = False) -> MaskingConfigStatus:
        """Create the joinable-hash salt if missing, or replace it when ``rotate`` is set.

        When the salt changes it is mirrored to UC, the UDFs are regenerated, and a
        ``mask_rule.salt_created`` or ``mask_rule.salt_rotated`` audit event is recorded.
        Rotating changes every joinable hash, breaking joins against previously exported
        masked values.

        Args:
            actor: The admin making the change.
            rotate: Replace an existing salt with a new random one.

        Returns:
            The masking config portion of the pack status.

        Raises:
            UpstreamError: If UC SQL or the governed tag lookup fails.
        """
        current = self._storage.mask_rules.get_config(JOINABLE_SALT_KEY)
        if current is None or rotate:
            self._storage.mask_rules.put_config(JOINABLE_SALT_KEY, secrets.token_hex(32), actor.user_name)
            self.sync_to_uc()
            self.regenerate_apply_mask_rule()
            self._audit(
                "mask_rule.salt_rotated" if rotate else "mask_rule.salt_created",
                actor.user_name,
                {},
            )
        return self.pack_status().config

    def validate_handler(
        self, request: MaskHandlerValidateRequest, actor: CurrentUser
    ) -> MaskHandlerValidateResult:
        """Dry-run a custom mask expression against sample inputs on the SQL warehouse.

        If the batch query fails, each sample is retried individually so the UI can show
        which inputs error. Only a fully successful run issues a validation token, which
        binds the sanitized expression to the actor and expires after
        ``VALIDATION_TTL_SECONDS``; ``upsert_rule`` requires it for custom rules.

        Args:
            request: Expression and optional sample inputs (defaults are used if empty).
            actor: The admin validating; bound into the token.

        Returns:
            Per-sample outputs or errors, ``ok``, and the token when ``ok`` is True.

        Raises:
            InvalidRequestError: If the expression fails sanitization.
        """
        expression = sanitize_expression(request.expression)
        samples_in = [s for s in (request.sample_inputs or DEFAULT_SAMPLES) if s is not None]
        if not samples_in:
            samples_in = list(DEFAULT_SAMPLES)
        values_sql = ", ".join(f"({string_literal(s)})" for s in samples_in)
        expr_sql = substitute_v(expression, "v")
        sql = f"SELECT v AS input, cast(({expr_sql}) AS STRING) AS output FROM VALUES {values_sql} AS t(v)"
        samples: list[MaskHandlerSampleResult] = []
        try:
            rows = self._sql.query(sql)
        except Exception:  # noqa: BLE001
            # Try per-input so the UI can show which samples fail.
            for sample in samples_in:
                try:
                    one = self._sql.query(
                        f"SELECT cast(({substitute_v(expression, string_literal(sample))}) "
                        f"AS STRING) AS output"
                    )
                    out = None if not one else one[0].get("output")
                    samples.append(
                        MaskHandlerSampleResult(input=sample, output=None if out is None else str(out))
                    )
                except Exception as one_exc:  # noqa: BLE001
                    samples.append(MaskHandlerSampleResult(input=sample, error=str(one_exc)))
            return MaskHandlerValidateResult(
                ok=False, expression=expression, samples=samples, validation_token=None
            )

        for row in rows:
            samples.append(
                MaskHandlerSampleResult(
                    input=str(row.get("input") or ""),
                    output=None if row.get("output") is None else str(row.get("output")),
                )
            )
        if any(s.error for s in samples):
            return MaskHandlerValidateResult(
                ok=False, expression=expression, samples=samples, validation_token=None
            )
        token = self._issue_validation_token(expression, actor.user_name)
        return MaskHandlerValidateResult(
            ok=True, expression=expression, samples=samples, validation_token=token
        )

    def draft_handler(self, request: MaskHandlerDraftRequest, actor: CurrentUser) -> MaskHandlerDraft:
        """Ask the configured LLM serving endpoint to draft a custom mask expression.

        The draft is sanitized but not validated or saved; callers still run
        ``validate_handler`` before ``upsert_rule``.

        Args:
            request: Natural-language prompt plus optional current expression and prior
                validation errors to iterate on.
            actor: The requesting admin; currently unused.

        Returns:
            The drafted expression, an explanation, and up to 10 sample inputs.

        Raises:
            InvalidRequestError: If no workspace client is configured or the drafted
                expression fails sanitization.
            UpstreamError: If the endpoint call fails or does not return a JSON object.
        """
        _ = actor
        if self._workspace is None:
            raise InvalidRequestError("Workspace client is not configured for LLM draft")
        system = (
            "You write Databricks SQL scalar expressions for column masking. "
            "The input string column is the identifier v. Return ONLY JSON with keys "
            "expression (string), explanation (string), sample_inputs (array of strings). "
            "The expression must be a single scalar SQL expression returning STRING. "
            "Do not use DML, semicolons, or table references. Prefer concat, sha2, lower, "
            "trim, regexp_replace, split_part, right, left, length, repeat."
        )
        user_parts = [f"Create a mask expression for: {request.prompt.strip()}"]
        if request.expression:
            user_parts.append(f"Current expression:\n{request.expression}")
        if request.errors:
            user_parts.append("Validation errors:\n" + "\n".join(request.errors))
        try:
            from databricks.sdk.service.serving import ChatMessage, ChatMessageRole

            response = self._workspace.admin().serving_endpoints.query(
                name=self._config.mask_handler_llm_endpoint,
                messages=[
                    ChatMessage(role=ChatMessageRole.SYSTEM, content=system),
                    ChatMessage(role=ChatMessageRole.USER, content="\n\n".join(user_parts)),
                ],
                max_tokens=800,
            )
            content = ""
            if response.choices:
                message = response.choices[0].message
                content = getattr(message, "content", None) or ""
        except Exception as exc:  # noqa: BLE001
            raise UpstreamError(f"LLM draft failed: {exc}") from exc

        parsed = _parse_draft_json(content)
        expression = sanitize_expression(str(parsed.get("expression") or ""))
        explanation = str(parsed.get("explanation") or "Drafted mask expression").strip()
        samples = parsed.get("sample_inputs") or DEFAULT_SAMPLES
        if not isinstance(samples, list):
            samples = list(DEFAULT_SAMPLES)
        return MaskHandlerDraft(
            expression=expression,
            explanation=explanation,
            sample_inputs=[str(s) for s in samples][:10],
        )

    @step("Sync mask registry to Unity Catalog")
    def sync_to_uc(self) -> dict[str, int]:
        """Replace the UC registry tables from Lakebase (or memory).

        Ensures the mirror tables (and SP grants) exist, deletes and re-inserts every rule,
        and merges the joinable salt into the config table. Not transactional: the
        generated UDFs may briefly see an empty registry and fall back to full redaction.

        Returns:
            ``rules`` count and ``salt_configured`` (1 or 0).

        Raises:
            UpstreamError: If UC SQL fails.
        """
        self._ensure_uc_tables()
        rules = self._storage.mask_rules.list_rules()
        salt = self._storage.mask_rules.get_config(JOINABLE_SALT_KEY)
        self._mirror_sql.execute(f"DELETE FROM {self.definitions_table}")
        for done, rule in enumerate(rules, start=1):
            step_detail(f"{done} of {len(rules)} rules")
            validated_sql = (
                f"CAST({string_literal(rule.validated_at.isoformat())} AS TIMESTAMP)"
                if rule.validated_at
                else "NULL"
            )
            self._mirror_sql.execute(
                f"""
                INSERT INTO {self.definitions_table}
                  (rule_key, description, kind, handler, expression, params,
                   validated_at, updated_by, updated_at)
                VALUES (
                  {string_literal(rule.rule_key)},
                  {string_literal(rule.description or "")},
                  {string_literal(rule.kind.value)},
                  {string_literal(rule.handler)},
                  {string_literal(rule.expression or "")},
                  {string_literal(json.dumps(rule.params))},
                  {validated_sql},
                  {string_literal(rule.updated_by or "")},
                  current_timestamp()
                )
                """
            )
        if salt is not None:
            self._mirror_sql.execute(
                f"""
                MERGE INTO {self.config_table} t
                USING (
                  SELECT {string_literal(JOINABLE_SALT_KEY)} AS config_key,
                         {string_literal(salt)} AS config_value
                ) s
                ON t.config_key = s.config_key
                WHEN MATCHED THEN UPDATE SET
                  config_value = s.config_value,
                  updated_at = current_timestamp()
                WHEN NOT MATCHED THEN INSERT (config_key, config_value, updated_by, updated_at)
                VALUES (s.config_key, s.config_value, 'app', current_timestamp())
                """
            )
        logger.info("Synced %s mask rules to UC %s", len(rules), self.definitions_table)
        return {"rules": len(rules), "salt_configured": 1 if salt else 0}

    @step("Regenerate apply_mask_rule UDFs")
    def regenerate_apply_mask_rule(self) -> None:
        """Recreate the ``_resolve_mask_handler`` and ``apply_mask_rule`` UDFs from the registry.

        Runs ``CREATE OR REPLACE FUNCTION`` DDL in Unity Catalog so new or changed custom
        expressions take effect for the existing column-mask policy.

        Raises:
            InvalidRequestError: If a stored custom expression fails sanitization.
            UpstreamError: If the DDL fails.
        """
        rules = self._storage.mask_rules.list_rules()
        resolve_sql = build_resolve_handler_sql(
            function_fqn=self.resolve_function_name,
            definitions_table=self.definitions_table,
        )
        apply_sql = build_apply_mask_rule_sql(
            function_fqn=self.apply_function_name,
            resolve_function_fqn=self.resolve_function_name,
            definitions_table=self.definitions_table,
            config_table=self.config_table,
            rules=rules,
        )
        self._sql.execute(resolve_sql)
        self._sql.execute(apply_sql)
        logger.info("Regenerated %s from %s rules", self.apply_function_name, len(rules))

    @step("Check pack status")
    def pack_status(self) -> MaskRulePackStatus:
        """Report whether the registry, tag values, policy, and UDFs are in sync.

        In sync means: a salt exists, every rule key is a ``mask_rule`` tag value, the
        metastore variant policy exists, ``mask_variant`` delegates to the mask rule, and
        ``apply_mask_rule`` contains every custom handler. Failures inspecting the UDFs are
        logged and reported as out of sync.

        Returns:
            Masking config status and the current rules.

        Raises:
            InvalidRequestError: If the ``mask_rule`` governed tag does not exist.
            UpstreamError: If the tag or the policy definitions cannot be read.
        """
        rules = self._storage.mask_rules.list_rules()
        tag_values = self._governed_tags.get_tag(self.tag_key).values
        missing = [r.rule_key for r in rules if r.rule_key not in tag_values]
        policy_name = self._config.mask_variant_policy_name
        rows = self._sql.query(
            "SELECT match_columns FROM system.information_schema.abac_policy_definitions "
            "WHERE policy_name = :name AND upper(on_securable_type) = 'METASTORE'",
            {"name": policy_name},
        )
        passes = False
        udf_in_sync = False
        try:
            sig = self._sql.query(
                "SELECT routine_definition FROM system.information_schema.routines "
                "WHERE routine_catalog = :c AND routine_schema = :s AND routine_name = 'mask_variant'",
                {"c": self._config.app_catalog, "s": self._config.abac_function_schema},
            )
            body = str(sig[0].get("routine_definition") or "") if sig else ""
            mask_rule_key = self.tag_keys()[0]
            passes = mask_rule_key in body.lower() or "apply_mask_rule" in body.lower()
            apply = self._sql.query(
                "SELECT routine_definition FROM system.information_schema.routines "
                "WHERE routine_catalog = :c AND routine_schema = :s "
                "AND routine_name = 'apply_mask_rule'",
                {"c": self._config.app_catalog, "s": self._config.abac_function_schema},
            )
            apply_body = str(apply[0].get("routine_definition") or "") if apply else ""
            customs = expected_custom_keys(rules)
            udf_in_sync = bool(apply_body) and all(key in apply_body for key in customs)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not inspect mask functions: %s", exc)
        salt = self._storage.mask_rules.get_config(JOINABLE_SALT_KEY)
        config = MaskingConfigStatus(
            joinable_salt_configured=bool(salt),
            tag_key=self.tag_key,
            tag_values=tag_values,
            missing_tag_values=missing,
            policy_name=policy_name,
            policy_exists=bool(rows),
            policy_passes_mask_rule=passes and bool(rows),
            function_name=self.function_name,
            udf_in_sync=udf_in_sync,
            in_sync=bool(salt) and not missing and bool(rows) and passes and udf_in_sync,
        )
        return MaskRulePackStatus(config=config, rules=rules)

    def ensure_pack(self, actor: CurrentUser) -> MaskRulePackStatus:
        """Seed defaults if empty, ensure salt/tag values, sync UC, recreate policy + UDF.

        Also (re)creates ``has_sensitivity``, ``mask_variant`` and the geo UDFs, then the
        metastore ``COLUMN MASK`` policies (variant, geometry, geography) with the current
        EXCEPT principals and enrollment scope. Invalidates cached ABAC policy definitions
        and records a ``mask_rule.pack_ensured`` audit event. Called after policy exception changes.

        Args:
            actor: The admin applying the pack.

        Returns:
            The pack status after applying.

        Raises:
            UpstreamError: If governed tag updates or UC SQL fail.
        """
        if not self._storage.mask_rules.list_rules():
            self.seed_defaults(actor)
        else:
            self.ensure_salt(actor, rotate=False)
            with step("Sync mask_rule tag values"):
                self._governed_tags.ensure_values(
                    self.tag_key, [r.rule_key for r in self._storage.mask_rules.list_rules()]
                )
            self.sync_to_uc()
            self.regenerate_apply_mask_rule()
        self._ensure_auth_functions()
        self._ensure_geo_functions()
        self._recreate_variant_policy()
        self._recreate_geo_policies()
        if self._metadata_cache is not None:
            self._metadata_cache.invalidate(("abac-policy-definitions",))
        self._audit("mask_rule.pack_ensured", actor.user_name, {})
        return self.pack_status()

    def _geo_function_name(self, kind: str) -> str:
        """Return the quoted FQN of the ``mask_<kind>_4326`` geo mask UDF."""
        return ".".join(
            quote_identifier(p)
            for p in (
                self._config.app_catalog,
                self._config.abac_function_schema,
                f"mask_{kind}_4326",
            )
        )

    def _policy_scope_clauses(self) -> tuple[str, str]:
        """Return the ``(WHEN, EXCEPT)`` SQL fragments shared by every mask policy.

        The ``WHEN`` fragment restricts the policy to catalogs carrying the enrollment tag;
        the ``EXCEPT`` fragment lists the exempt principals (empty string when none).
        """
        from backend.app.services.catalog_enrollment import (
            enrollment_tag_from_storage,
            enrollment_when_clause,
        )

        except_clause = ""
        principals = self._except_principals()
        if principals:
            except_clause = "\nEXCEPT " + ", ".join(f"`{p.replace('`', '')}`" for p in principals)
        enrollment_key, enrollment_value = enrollment_tag_from_storage(self._storage.settings.get_all())
        # Enrollment may be an ungoverned catalog tag when tag-policy quota is exhausted.
        try:
            self._governed_tags.ensure_values(enrollment_key, [enrollment_value])
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Could not ensure governed enrollment tag %s=%s: %s",
                enrollment_key,
                enrollment_value,
                exc,
            )
        return enrollment_when_clause(enrollment_key, enrollment_value), except_clause

    @step("Recreate column mask policy")
    def _recreate_variant_policy(self) -> None:
        """Recreate the metastore column-mask policy for non-geo sensitivity-tagged columns.

        Applies ``mask_variant`` to ``account users`` (minus EXCEPT principals) on columns
        tagged with the configured data-access tag(s), ``sensitivity``, and a non-geo
        ``data_type``, only within catalogs carrying the enrollment tag.
        """
        name = self._config.mask_variant_policy_name
        when_clause, except_clause = self._policy_scope_clauses()
        mask_rule, data_type = (_sql_tag(key) for key in self.tag_keys())
        access_tags = [_sql_tag(key) for key in self.access_tag_keys()]
        sens_tags = [_sql_tag(key) for key in self.sensitivity_tag_keys()]
        root_access_tag = access_tags[0]
        root_sens_tag = sens_tags[0]
        using_cols = ",\n              ".join(
            f"get_column_tag_value(c, '{tag}')" for tag in (*access_tags, *sens_tags, mask_rule)
        )
        self._sql.execute(
            f"""
            CREATE OR REPLACE POLICY {name} ON METASTORE
            COMMENT 'Mask sensitivity columns (non-geo); presentation via {mask_rule}'
            COLUMN MASK {self.function_name}
            TO `account users`{except_clause}
            FOR TABLES
            {when_clause}
            MATCH COLUMNS (
              has_tag('{root_access_tag}')
              AND has_tag('{root_sens_tag}')
              AND has_tag('{data_type}')
              AND NOT has_tag_value('{data_type}', 'geometry')
              AND NOT has_tag_value('{data_type}', 'geography')
            ) AS c
            ON COLUMN c
            USING COLUMNS (
              {using_cols}
            )
            """
        )

    @property
    def has_sensitivity_function_name(self) -> str:
        """Quoted FQN of the ``has_sensitivity`` authorization UDF."""
        return abac_udfs.fqn(self._config.app_catalog, self._config.abac_function_schema, "has_sensitivity")

    @property
    def identity_mirror_table(self) -> str:
        """Quoted FQN of the UC identity-attribute mirror read by ``has_sensitivity``."""
        return abac_udfs.fqn(self._config.app_catalog, self._config.app_schema, "identity_attributes")

    @step("Create auth helper functions")
    def _ensure_auth_functions(self) -> None:
        """Create or replace ``has_sensitivity`` and ``mask_variant`` from the app builders.

        Both are app-owned: ``has_sensitivity`` reads the identity mirror, and
        ``mask_variant`` delegates to the freshly regenerated ``apply_mask_rule``.
        """
        access_tags = self.access_tag_keys()
        sens_tags = self.sensitivity_tag_keys()
        self._sql.execute(
            abac_udfs.build_has_sensitivity_sql(
                self.has_sensitivity_function_name, self.identity_mirror_table
            )
        )
        self._sql.execute(
            abac_udfs.build_mask_variant_sql(
                self.function_name,
                self.has_sensitivity_function_name,
                self.apply_function_name,
                access_tag_keys=access_tags,
                sensitivity_tag_keys=sens_tags,
            )
        )

    @step("Create geo mask functions")
    def _ensure_geo_functions(self) -> None:
        """Create or replace the ``mask_geometry_4326`` / ``mask_geography_4326`` UDFs.

        Each returns the value when the caller holds the required sensitivity path,
        otherwise ``NULL``. Types are SRID-qualified (see ``abac_udfs.GEO_KINDS``).
        """
        access_tags = self.access_tag_keys()
        sens_tags = self.sensitivity_tag_keys()
        for kind in abac_udfs.GEO_KINDS:
            self._sql.execute(
                abac_udfs.build_geo_mask_sql(
                    kind,
                    self._geo_function_name(kind),
                    self.has_sensitivity_function_name,
                    access_tag_keys=access_tags,
                    sensitivity_tag_keys=sens_tags,
                )
            )

    @step("Recreate geo mask policies")
    def _recreate_geo_policies(self) -> None:
        """Recreate the geometry and geography metastore column-mask policies.

        Matches columns tagged with the configured data-access tag(s), sensitivity tag(s),
        and the corresponding ``data_type``; denied callers (``account users`` minus EXCEPT
        principals) get ``NULL``. Scoped to enrolled catalogs like the variant policy.
        """
        when_clause, except_clause = self._policy_scope_clauses()
        data_type = _sql_tag(self.tag_keys()[1])
        access_tags = [_sql_tag(key) for key in self.access_tag_keys()]
        sens_tags = [_sql_tag(key) for key in self.sensitivity_tag_keys()]
        root_access_tag = access_tags[0]
        root_sens_tag = sens_tags[0]
        using_cols = ",\n                  ".join(
            f"get_column_tag_value(c, '{tag}')" for tag in (*access_tags, *sens_tags)
        )
        for kind, name in (
            ("geometry", self._config.mask_geometry_policy_name),
            ("geography", self._config.mask_geography_policy_name),
        ):
            self._sql.execute(
                f"""
                CREATE OR REPLACE POLICY {name} ON METASTORE
                COMMENT 'Mask sensitivity {kind} columns; NULL unless sensitivity path granted'
                COLUMN MASK {self._geo_function_name(kind)}
                TO `account users`{except_clause}
                FOR TABLES
                {when_clause}
                MATCH COLUMNS (
                  has_tag('{root_access_tag}')
                  AND has_tag('{root_sens_tag}')
                  AND has_tag_value('{data_type}', '{kind}')
                ) AS c
                ON COLUMN c
                USING COLUMNS (
                  {using_cols}
                )
                """
            )

    def _except_principals(self) -> list[str]:
        """Return EXCEPT principals from policy exceptions, else the app and admin SP ids."""
        if self._policy_exceptions is not None:
            return self._policy_exceptions.except_principals()
        if self._workspace is None:
            return []
        ids = [self._workspace.app_client_id, self._workspace.admin_client_id]
        seen: list[str] = []
        for item in ids:
            if item and item not in seen:
                seen.append(item)
        return seen

    def _ensure_uc_tables(self) -> None:
        """Create or migrate the UC mirror tables, then grant the app SPs access."""
        self._mirror_sql.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.definitions_table} (
              rule_key STRING NOT NULL,
              description STRING,
              kind STRING,
              handler STRING NOT NULL,
              expression STRING,
              params STRING NOT NULL,
              validated_at TIMESTAMP,
              updated_by STRING,
              updated_at TIMESTAMP
            ) USING DELTA
            COMMENT 'UC mirror of mask rule registry for VARIANT column masks'
            """
        )
        # Older mirrors may lack new columns.
        for col, typ in (
            ("kind", "STRING"),
            ("expression", "STRING"),
            ("validated_at", "TIMESTAMP"),
        ):
            with contextlib.suppress(Exception):
                self._mirror_sql.execute(f"ALTER TABLE {self.definitions_table} ADD COLUMNS ({col} {typ})")
        self._mirror_sql.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.config_table} (
              config_key STRING NOT NULL,
              config_value STRING NOT NULL,
              updated_by STRING,
              updated_at TIMESTAMP
            ) USING DELTA
            COMMENT 'Masking config (e.g. joinable_salt) for VARIANT column masks'
            """
        )
        self._ensure_mirror_grants()

    def _ensure_mirror_grants(self) -> None:
        """Admin SQL regenerates UDFs that read the UC mirror; keep both SPs privileged.

        Best-effort: grants table SELECT/MODIFY, schema MANAGE, and function MANAGE to the
        app and admin SPs, ignoring individual grant failures.
        """
        principals: list[str] = []
        if self._workspace is not None:
            for item in (self._workspace.app_client_id, self._workspace.admin_client_id):
                if item and item not in principals:
                    principals.append(item)
        for principal in principals:
            quoted = f"`{principal}`"
            for table in (self.definitions_table, self.config_table):
                with contextlib.suppress(Exception):
                    self._sql.execute(f"GRANT SELECT, MODIFY ON TABLE {table} TO {quoted}")
            with contextlib.suppress(Exception):
                self._sql.execute(
                    f"GRANT MANAGE ON SCHEMA "
                    f"{quote_identifier(self._config.app_catalog)}."
                    f"{quote_identifier(self._config.abac_function_schema)} "
                    f"TO {quoted}"
                )
            for fn in (self.apply_function_name, self.resolve_function_name, self.function_name):
                with contextlib.suppress(Exception):
                    self._sql.execute(f"GRANT MANAGE ON FUNCTION {fn} TO {quoted}")

    def _validation_secret(self) -> bytes:
        """Return the HMAC key for validation tokens (dedicated secret, admin secret, or dev)."""
        raw = (
            self._config.mask_handler_validation_secret
            or self._config.admin_client_secret
            or "local-dev-mask-handler-secret"
        )
        return raw.encode("utf-8")

    def _issue_validation_token(self, expression: str, actor: str) -> str:
        """Return an ``<expiry>.<hmac>`` token binding the expression to the actor."""
        expires = int(time.time()) + VALIDATION_TTL_SECONDS
        payload = f"{expires}:{actor}:{expression}"
        digest = hmac.new(self._validation_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{expires}.{digest}"

    def _require_validation_token(self, expression: str, actor: str, token: str) -> None:
        """Verify a validation token for this expression and actor.

        Raises:
            InvalidRequestError: If the token is malformed, expired, or does not match.
        """
        try:
            expires_s, digest = token.split(".", 1)
            expires = int(expires_s)
        except ValueError as exc:
            raise InvalidRequestError("Invalid validation_token") from exc
        if expires < int(time.time()):
            raise InvalidRequestError("validation_token expired; validate the expression again")
        payload = f"{expires}:{actor}:{expression}"
        expected = hmac.new(self._validation_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, digest):
            raise InvalidRequestError(
                "validation_token does not match this expression; validate again before saving"
            )

    def _audit(self, event_type: str, actor: str, payload: dict) -> None:
        """Record an audit event in storage."""
        self._storage.audit.record(
            AuditEvent(
                event_id=str(uuid.uuid4()),
                event_type=event_type,
                actor=actor,
                payload=payload,
                created_at=datetime.now(UTC),
            )
        )


def _parse_draft_json(content: str) -> dict:
    """Extract the JSON object from an LLM reply, tolerating code fences and surrounding text.

    Args:
        content: Raw LLM message content.

    Returns:
        The parsed JSON object.

    Raises:
        UpstreamError: If no JSON object is found or it cannot be parsed.
    """
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    match = _JSON_BLOCK.search(text)
    if not match:
        raise UpstreamError("LLM did not return JSON with an expression")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise UpstreamError("LLM returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise UpstreamError("LLM JSON must be an object")
    return data
