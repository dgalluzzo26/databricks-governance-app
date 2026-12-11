/**
 * @file Self-service Subscription Catalog tab and table-level "Available via subscription" card
 * for Access Explorer.
 */
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useRequestSubscriptionAccess, useSubscriptionCatalog } from "@/api/queries";
import type { AvailableSubscription, SubscriptionCatalogItem } from "@/api/types";
import { Alert, Badge, Card, ErrorAlert, Spinner } from "@/components/ui";
import styles from "../identity/IdentityPage.module.css";
import subStyles from "../subscriptions/Subscriptions.module.css";
import {
  PHASE_LABELS,
  describePrivileges,
  describeResource,
  formatWhen,
} from "../subscriptions/subscriptionText";

function reviewerText(
  routedTo: string,
  approvers: { principalName: string; principalType: string }[],
): string {
  if (routedTo === "category_approvers" && approvers.length > 0) {
    return approvers.map((a) => a.principalName).join(", ");
  }
  return "App admins";
}

export function SubscriptionCatalogTab() {
  const { data, isPending, error } = useSubscriptionCatalog();
  const requestJoin = useRequestSubscriptionAccess();
  const [query, setQuery] = useState("");
  const [expandedObjects, setExpandedObjects] = useState<Record<string, boolean>>({});
  const [openRequestId, setOpenRequestId] = useState<string | null>(null);
  const [justification, setJustification] = useState("");
  const [submittedIds, setSubmittedIds] = useState<Record<string, boolean>>({});

  const items = data?.items ?? [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.displayName.toLowerCase().includes(q) ||
        item.name.toLowerCase().includes(q) ||
        (item.description ?? "").toLowerCase().includes(q) ||
        item.matchedObjects.some((o) => o.toLowerCase().includes(q)) ||
        item.attributes.some((a) => `${a.attributeKey}=${a.attributeValue}`.toLowerCase().includes(q)),
    );
  }, [items, query]);

  const submit = async (item: SubscriptionCatalogItem) => {
    const note = justification.trim();
    if (!note) return;
    await requestJoin.mutateAsync({ subscriptionId: item.subscriptionId, justification: note });
    setSubmittedIds((prev) => ({ ...prev, [item.subscriptionId]: true }));
    setOpenRequestId(null);
    setJustification("");
  };

  return (
    <div className={styles.stack}>
      <Card
        title="Available subscriptions"
        actions={data ? <Badge>{filtered.length}</Badge> : null}
      >
        <p className={styles.muted}>
          Browse active access bundles, see what data and attributes each provides, and request to join.
          Approved requests inherit the subscription&apos;s end date.
        </p>
        <label className={styles.fieldGrow} style={{ marginBottom: "var(--space-3)" }}>
          <span className={styles.label}>Search subscriptions</span>
          <input
            type="search"
            className={styles.input}
            placeholder="Filter by name, description, table, or attribute…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>

        {isPending && <Spinner label="Loading subscriptions" />}
        {error && <ErrorAlert error={error} title="Could not load subscriptions" />}
        {requestJoin.error && <ErrorAlert error={requestJoin.error} title="Request failed" />}

        {data && filtered.length === 0 && (
          <p className={styles.empty}>
            {items.length === 0
              ? "No requestable active subscriptions are available right now."
              : "No subscriptions match your search."}
          </p>
        )}

        {filtered.length > 0 && (
          <div className={styles.stack}>
            {filtered.map((item) => {
              const phase = PHASE_LABELS[item.phase];
              const isPendingReq = Boolean(item.pendingRequestId) || Boolean(submittedIds[item.subscriptionId]);
              const isApplying = openRequestId === item.subscriptionId;
              const objectsOpen = Boolean(expandedObjects[item.subscriptionId]);

              return (
                <section key={item.subscriptionId} className={subStyles.resourceCard}>
                  <div className={subStyles.resourceHeader}>
                    <div>
                      <strong>{item.displayName}</strong>{" "}
                      <Badge tone={phase.tone}>{phase.label}</Badge>{" "}
                      {item.isMember ? (
                        <Badge tone="success">Member</Badge>
                      ) : isPendingReq ? (
                        <Badge tone="info">Request pending</Badge>
                      ) : (
                        <Badge>Available</Badge>
                      )}
                    </div>
                    {!item.isMember && !isPendingReq && !isApplying && (
                      <button
                        type="button"
                        className={`${styles.button} ${styles.buttonPrimary}`}
                        onClick={() => {
                          setOpenRequestId(item.subscriptionId);
                          setJustification("");
                        }}
                      >
                        Request access
                      </button>
                    )}
                  </div>

                  {item.description && <p className={styles.muted}>{item.description}</p>}

                  <div className={styles.toolbar} style={{ gap: "var(--space-4)", fontSize: "0.9em" }}>
                    <span className={styles.muted}>
                      <strong>Ends:</strong> {formatWhen(item.expiresAt)}
                    </span>
                    <span className={styles.muted}>
                      <strong>Reviewed by:</strong> {reviewerText(item.routedTo, item.approvers)}
                    </span>
                  </div>

                  <div>
                    <span className={styles.label}>What it grants</span>
                    <ul style={{ margin: "4px 0 0", paddingLeft: "18px" }}>
                      {item.resources.map((r, idx) => (
                        <li key={idx}>
                          <strong>{describePrivileges(r)}</strong> on{" "}
                          {describeResource(r).replace(/^./, (c) => c.toLowerCase())}
                        </li>
                      ))}
                    </ul>
                  </div>

                  {item.attributes.length > 0 && (
                    <div className={styles.chipRow}>
                      <span className={styles.label}>Attributes conferred:</span>
                      {item.attributes.map((a) => (
                        <span key={`${a.attributeKey}:${a.attributeValue}`} className={styles.chip}>
                          <code>
                            {a.attributeKey}={a.attributeValue}
                          </code>
                        </span>
                      ))}
                    </div>
                  )}

                  {item.matchedObjects.length > 0 && (
                    <div>
                      <button
                        type="button"
                        className={styles.button}
                        onClick={() =>
                          setExpandedObjects((prev) => ({
                            ...prev,
                            [item.subscriptionId]: !prev[item.subscriptionId],
                          }))
                        }
                      >
                        {objectsOpen
                          ? `Hide matched objects (${item.matchedObjects.length})`
                          : `Show matched objects (${item.matchedObjects.length})`}
                      </button>
                      {objectsOpen && (
                        <ul
                          style={{
                            margin: "8px 0 0",
                            paddingLeft: "18px",
                            maxHeight: "180px",
                            overflowY: "auto",
                            fontSize: "0.85em",
                          }}
                        >
                          {item.matchedObjects.map((obj) => (
                            <li key={obj}>
                              <code>{obj}</code>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}

                  {isPendingReq && (
                    <Alert tone="info">
                      Your request is pending review by {reviewerText(item.routedTo, item.approvers)}.{" "}
                      <Link to="/identity?tab=requests">Track in My requests</Link>
                    </Alert>
                  )}

                  {isApplying && (
                    <div className={styles.stack} style={{ paddingTop: "var(--space-2)" }}>
                      <label className={styles.field}>
                        <span className={styles.label}>Business justification</span>
                        <input
                          className={styles.input}
                          placeholder={`Why you need access to ${item.displayName}`}
                          value={justification}
                          onChange={(e) => setJustification(e.target.value)}
                        />
                      </label>
                      <div className={styles.buttonRow}>
                        <button
                          type="button"
                          className={`${styles.button} ${styles.buttonPrimary}`}
                          disabled={!justification.trim() || requestJoin.isPending}
                          onClick={() => void submit(item)}
                        >
                          {requestJoin.isPending ? "Submitting…" : "Submit request"}
                        </button>
                        <button
                          type="button"
                          className={styles.button}
                          onClick={() => {
                            setOpenRequestId(null);
                            setJustification("");
                          }}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}

export function AvailableSubscriptionsCard({
  subscriptions,
  tableFullName,
}: {
  subscriptions: AvailableSubscription[];
  tableFullName: string;
}) {
  const requestJoin = useRequestSubscriptionAccess();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [justification, setJustification] = useState("");
  const [submittedIds, setSubmittedIds] = useState<Record<string, boolean>>({});

  if (subscriptions.length === 0) return null;

  const submit = async (sub: AvailableSubscription) => {
    const note = justification.trim();
    if (!note) return;
    await requestJoin.mutateAsync({ subscriptionId: sub.subscriptionId, justification: note });
    setSubmittedIds((prev) => ({ ...prev, [sub.subscriptionId]: true }));
    setActiveId(null);
    setJustification("");
  };

  return (
    <Card title="Available via subscription" actions={<Badge tone="info">{subscriptions.length}</Badge>}>
      <p className={styles.muted}>
        These active subscriptions already cover <code>{tableFullName}</code>. You can apply to join one
        instead of requesting individual attributes.
      </p>
      {requestJoin.error && <ErrorAlert error={requestJoin.error} title="Request failed" />}
      <div className={styles.stack}>
        {subscriptions.map((sub) => {
          const isPendingReq = Boolean(sub.pendingRequestId) || Boolean(submittedIds[sub.subscriptionId]);
          const isApplying = activeId === sub.subscriptionId;
          return (
            <div key={sub.subscriptionId} className={subStyles.resourceCard}>
              <div className={subStyles.resourceHeader}>
                <div>
                  <strong>{sub.displayName}</strong>{" "}
                  <span className={styles.muted} style={{ fontSize: "0.9em" }}>
                    · Reviewed by {reviewerText(sub.routedTo, sub.approvers)} · Ends {formatWhen(sub.expiresAt)}
                  </span>
                </div>
                {isPendingReq ? (
                  <Badge tone="info">Request pending</Badge>
                ) : !isApplying ? (
                  <button
                    type="button"
                    className={`${styles.button} ${styles.buttonPrimary}`}
                    onClick={() => {
                      setActiveId(sub.subscriptionId);
                      setJustification(`Access to ${tableFullName} via ${sub.displayName}`);
                    }}
                  >
                    Request access
                  </button>
                ) : null}
              </div>
              {sub.description && <div className={styles.muted}>{sub.description}</div>}
              {isApplying && (
                <div className={styles.stack} style={{ paddingTop: "var(--space-2)" }}>
                  <label className={styles.field}>
                    <span className={styles.label}>Business justification</span>
                    <input
                      className={styles.input}
                      value={justification}
                      onChange={(e) => setJustification(e.target.value)}
                    />
                  </label>
                  <div className={styles.buttonRow}>
                    <button
                      type="button"
                      className={`${styles.button} ${styles.buttonPrimary}`}
                      disabled={!justification.trim() || requestJoin.isPending}
                      onClick={() => void submit(sub)}
                    >
                      {requestJoin.isPending ? "Submitting…" : "Submit request"}
                    </button>
                    <button
                      type="button"
                      className={styles.button}
                      onClick={() => {
                        setActiveId(null);
                        setJustification("");
                      }}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Card>
  );
}
