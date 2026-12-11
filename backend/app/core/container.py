"""Process-wide dependency container that builds and owns clients, storage and services."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass

from backend.app.clients.auth import AuthStrategy, build_auth_strategy
from backend.app.clients.cache import TtlCache
from backend.app.clients.secrets import hydrate_admin_secrets
from backend.app.clients.sql import SqlExecutor
from backend.app.clients.workspace import WorkspaceClientFactory
from backend.app.core.config import AppConfig, StorageBackend
from backend.app.core.perf import MetricsRecorder
from backend.app.repositories.base import StorageProvider
from backend.app.repositories.factory import build_storage
from backend.app.services.access_explorer import AccessExplorerService
from backend.app.services.access_requests import AccessRequestService
from backend.app.services.account_groups import AccountGroupResolver
from backend.app.services.app_cost import AppCostService
from backend.app.services.app_info import AppInfoService
from backend.app.services.app_settings import AppSettingsService
from backend.app.services.attribute_explorer import AttributeExplorerService
from backend.app.services.data_access import DataAccessService
from backend.app.services.governed_tags import GovernedTagService
from backend.app.services.identity import IdentityService
from backend.app.services.identity_attributes import IdentityAttributeService
from backend.app.services.identity_uc_sync import IdentityUcSync
from backend.app.services.mask_rules import MaskRuleService
from backend.app.services.my_access import MyAccessService
from backend.app.services.performance import PerformanceService
from backend.app.services.policies import PolicyService
from backend.app.services.policy_exceptions import PolicyExceptionService
from backend.app.services.recovery import RecoveryService
from backend.app.services.request_context import RequestContextResolver
from backend.app.services.row_filters import RowFilterService
from backend.app.services.subscription_engine import SubscriptionEngine
from backend.app.services.subscriptions import SubscriptionService
from backend.app.services.tasks import TaskService
from backend.app.services.usage_access import UsageAccessService
from backend.app.services.usage_analytics import UsageAnalyticsService

logger = logging.getLogger(__name__)


@dataclass
class ServiceContainer:
    """Wires configuration, clients, storage and services once per process.

    Build with ``ServiceContainer.build``, then call ``startup`` before serving and
    ``shutdown`` on exit.

    Attributes:
        config: Deployment configuration.
        workspace: Factory for app SP, Account Admin SP and per-user workspace clients.
        auth: Strategy choosing which identity per-request API calls run as.
        sql: SQL executor running as the Account Admin SP (falls back to the app SP).
        storage: Storage provider for app state.
        request_context: Resolves the caller's identity from request headers.
        identity: User / group lookups and admin-group membership.
        app_info: Deployment info and storage health.
        app_settings: App-wide runtime switches (for example the metadata cache).
        policies: Read-only ABAC policy explorer.
        identity_attributes: Attribute definitions and assignments.
        access_requests: Access requests, approvers and renewals.
        row_filters: Row-filter dimensions and their policy pack.
        mask_rules: Mask rules and their policy pack.
        access_explorer: Per-table access analysis.
        attribute_explorer: Attribute path holders and unlocked tables.
        my_access: Signed-in user's groups, effective attributes, and resource drill-down.
        policy_exceptions: Principals exempted from the app-managed policies.
        data_access: Tag-driven group grant sync (settings, readiness, dry-run/apply).
        recovery: Recovery export preview and Git target settings.
        tasks: Tracked multi-step tasks (activity panel and admin task history).
        subscriptions: Time-boxed access bundles and their group engine.
        identity_uc_sync: Mirrors identity attributes to Unity Catalog Delta; only set for
            the Lakebase backend, otherwise None.
    """

    config: AppConfig
    workspace: WorkspaceClientFactory
    auth: AuthStrategy
    sql: SqlExecutor
    storage: StorageProvider
    request_context: RequestContextResolver
    identity: IdentityService
    app_info: AppInfoService
    app_settings: AppSettingsService
    policies: PolicyService
    identity_attributes: IdentityAttributeService
    access_requests: AccessRequestService
    row_filters: RowFilterService
    mask_rules: MaskRuleService
    access_explorer: AccessExplorerService
    attribute_explorer: AttributeExplorerService
    my_access: MyAccessService
    policy_exceptions: PolicyExceptionService
    data_access: DataAccessService
    recovery: RecoveryService
    performance: PerformanceService
    app_cost: AppCostService
    usage_analytics: UsageAnalyticsService
    usage_access: UsageAccessService
    metrics: MetricsRecorder
    tasks: TaskService
    subscriptions: SubscriptionService
    identity_uc_sync: IdentityUcSync | None = None

    @classmethod
    def build(cls, config: AppConfig, storage: StorageProvider | None = None) -> ServiceContainer:
        """Construct all clients and services for ``config``.

        Workspace clients are created lazily on first use; storage initialization and Unity
        Catalog syncs are deferred to ``startup``.

        Args:
            config: Deployment configuration.
            storage: Pre-built storage provider (e.g. for tests); when None, one is built
                from ``config.storage_backend``.

        Returns:
            A fully wired container.
        """
        workspace = WorkspaceClientFactory(config)
        # UC / SQL metadata uses the Account Admin SP when configured.
        sql = SqlExecutor(workspace.admin, config.warehouse_id)
        # App SP owns app Delta state (grants from setup); use it for the UC mirror.
        app_sql = SqlExecutor(workspace.app, config.warehouse_id)
        storage = storage or build_storage(config, workspace, sql)
        identity_cache = TtlCache(config.identity_cache_ttl_seconds)
        metadata_cache = TtlCache(config.metadata_cache_ttl_seconds)
        governed_tags = GovernedTagService(workspace, metadata_cache)
        # Lakebase is OLTP; UC Delta is the enforcement mirror for mask/row-filter UDFs.
        uc_sync = IdentityUcSync(app_sql, config) if storage.kind == StorageBackend.LAKEBASE.value else None
        identity_attributes = IdentityAttributeService(storage, governed_tags, uc_sync, sql)
        policy_exceptions = PolicyExceptionService(storage, workspace)
        row_filters = RowFilterService(
            config,
            workspace,
            sql,
            storage,
            governed_tags,
            identity_attributes,
            metadata_cache,
            policy_exceptions,
        )
        mask_rules = MaskRuleService(
            config,
            sql,
            storage,
            governed_tags,
            metadata_cache,
            mirror_sql=app_sql if storage.kind == StorageBackend.LAKEBASE.value else sql,
            workspace=workspace,
            policy_exceptions=policy_exceptions,
        )
        policy_exceptions._mask_rules = mask_rules  # noqa: SLF001
        policy_exceptions._row_filters = row_filters  # noqa: SLF001
        access_requests = AccessRequestService(storage, identity_attributes)
        data_access = DataAccessService(
            storage,
            sql,
            workspace,
            identity_attributes,
            sync_job_id=config.data_access_sync_job_id,
            metadata_cache=metadata_cache,
        )
        # Settings are read from Lakebase, so the switch is applied in startup, after the pool opens.
        app_settings = AppSettingsService(storage, metadata_cache)
        app_cost = AppCostService(sql, workspace, config, data_access)
        attribute_explorer = AttributeExplorerService(
            storage, identity_attributes, access_requests, data_access, sql, row_filters, workspace
        )
        my_access = MyAccessService(
            identity_attributes, data_access, attribute_explorer, storage.subscriptions
        )
        usage_analytics = UsageAnalyticsService(sql, workspace, config, cache=metadata_cache)
        usage_access = UsageAccessService(sql, config, cache=metadata_cache)
        subscriptions = SubscriptionService(
            storage,
            SubscriptionEngine(storage, sql, workspace, data_access, identity_attributes),
            identity_attributes,
            access_requests,
            app_settings,
            workspace,
        )
        access_requests._reconcile_subscription = subscriptions.reconcile  # noqa: SLF001
        return cls(
            config=config,
            workspace=workspace,
            auth=build_auth_strategy(config.auth_mode, workspace),
            sql=sql,
            storage=storage,
            request_context=RequestContextResolver(config, workspace, identity_cache),
            identity=IdentityService(
                workspace,
                identity_cache,
                config.admin_group,
                account_groups=AccountGroupResolver(workspace, identity_cache),
                managed_group_prefix=lambda: data_access._settings().group_prefix,  # noqa: SLF001
            ),
            app_info=AppInfoService(config, workspace, storage),
            app_settings=app_settings,
            policies=PolicyService(workspace, sql, metadata_cache),
            identity_attributes=identity_attributes,
            access_requests=access_requests,
            row_filters=row_filters,
            mask_rules=mask_rules,
            access_explorer=AccessExplorerService(
                config,
                sql,
                identity_attributes,
                mask_rules,
                row_filters,
                access_requests,
                data_access,
                metadata_cache,
                workspace,
                subscriptions=storage.subscriptions,
                app_settings=app_settings,
            ),
            attribute_explorer=attribute_explorer,
            my_access=my_access,
            policy_exceptions=policy_exceptions,
            data_access=data_access,
            recovery=RecoveryService(config, storage, workspace),
            performance=PerformanceService(storage, workspace, config),
            app_cost=app_cost,
            usage_analytics=usage_analytics,
            usage_access=usage_access,
            metrics=MetricsRecorder(
                sink=storage.performance.record_many,
                pruner=storage.performance.prune,
            ),
            tasks=TaskService(lambda: storage.tasks),
            subscriptions=subscriptions,
            identity_uc_sync=uc_sync,
        )

    def startup(
        self,
        *,
        migrate_storage: bool = True,
        sync_schedule: bool = True,
        mirror_uc: bool = True,
        mirror_in_background: bool = False,
    ) -> None:
        """Prepare external state before serving requests or running a sync Job.

        Loads Account Admin SP credentials, initializes storage, and mirrors identity
        attributes and mask rules to Unity Catalog. Failures are logged rather than raised so
        the app still starts and can report the problem in the UI.

        Args:
            migrate_storage: When False, open storage without DDL (sync Job path).
            sync_schedule: When False, skip pushing settings to the Job schedule (Job path).
            mirror_uc: When False, skip the UC mirror resync (the grants sync Job never reads it).
            mirror_in_background: Resync the UC mirror on a daemon thread so the app can serve
                requests meanwhile; incremental writes keep it current afterwards. Also
                preloads slow metadata caches on another daemon thread.
        """
        self._ensure_admin_credentials()
        try:
            self.storage.initialize(apply_ddl=migrate_storage)
        except Exception:
            # Keep serving so the UI can show the storage problem instead of a dead app.
            logger.exception("Storage backend %s failed to initialize", self.storage.kind)
        # After the pool is open, honor the persisted demo / live-metadata cache setting.
        try:
            self.app_settings.apply()
        except Exception:
            logger.exception("Could not apply app settings (metadata cache switch)")
        mirror_thread: threading.Thread | None = None
        if mirror_uc and mirror_in_background:
            mirror_thread = threading.Thread(target=self._mirror_to_uc, name="uc-mirror-resync", daemon=True)
            mirror_thread.start()
        elif mirror_uc:
            self._mirror_to_uc()
        if sync_schedule:
            self.data_access.sync_job_schedule_from_storage()
        if migrate_storage:
            # Serving path only; the sync Job does not handle requests, so it records nothing.
            self.metrics.start()
            self.tasks.start()
            self.recovery.start_scheduler()
            if self.config.mask_rules_auto_seed:
                threading.Thread(
                    target=self._bootstrap_mask_rules,
                    args=(mirror_thread,),
                    name="mask-rules-bootstrap",
                    daemon=True,
                ).start()
        if mirror_in_background:
            threading.Thread(target=self._warm_caches, name="cache-warm", daemon=True).start()

    def _bootstrap_mask_rules(self, after: threading.Thread | None) -> None:
        """Seed the built-in mask rules for a new app (logs failures; retried on the next start).

        Waits for the UC mirror resync when one is running so the two never write the mirror
        tables at the same time.
        """
        if after is not None:
            after.join()
        try:
            if self.mask_rules.bootstrap_defaults():
                logger.info("Seeded the default mask rules")
        except Exception:
            logger.exception(
                "Could not seed the default mask rules; they are retried on the next start "
                "or can be seeded from Mask rules > Seed defaults"
            )

    def _warm_caches(self) -> None:
        """Preload slow metadata (ABAC policies, enrolled catalogs) so first viewers do not wait."""
        started = time.perf_counter()
        self.policies.warm()
        self.data_access.list_enrolled_catalogs()
        logger.info("Metadata cache warm-up finished in %.1fs", time.perf_counter() - started)

    def _mirror_to_uc(self) -> None:
        """Resync identity attributes and mask rules into their UC mirrors (logs failures)."""
        started = time.perf_counter()
        if self.identity_uc_sync is not None:
            try:
                self.identity_attributes.sync_to_uc()
            except Exception:
                logger.exception(
                    "Failed to sync identity attributes to UC mirror at %s",
                    self.identity_uc_sync.location,
                )
        try:
            if self.storage.mask_rules.list_rules():
                self.mask_rules.sync_to_uc()
        except Exception:
            logger.exception("Failed to sync mask rules to UC mirror")
        logger.info("UC mirror resync finished in %.1fs", time.perf_counter() - started)

    def shutdown(self) -> None:
        """Stop background loops, flush request metrics, then release storage resources."""
        self.recovery.stop_scheduler()
        self.tasks.stop()
        self.metrics.stop()
        self.storage.close()

    def _ensure_admin_credentials(self) -> None:
        """Load Account Admin SP from the secret scope when not already injected.

        Exports ``ADMIN_SECRET_SCOPE`` if unset, hydrates credentials into the environment,
        drops the cached admin client so it is rebuilt with them, and logs whether
        metastore-level ABAC will be available.
        """
        os.environ.setdefault("ADMIN_SECRET_SCOPE", self.config.admin_secret_scope)
        loaded = hydrate_admin_secrets()
        self.workspace.invalidate_admin()
        if self.workspace.admin_configured:
            logger.info(
                "Account Admin SP ready (scope=%s, source=%s)",
                self.config.admin_secret_scope,
                ",".join(loaded) if loaded else "env",
            )
        else:
            logger.warning(
                "Account Admin SP is not configured; metastore-level ABAC requires secrets in scope %s",
                self.config.admin_secret_scope,
            )
