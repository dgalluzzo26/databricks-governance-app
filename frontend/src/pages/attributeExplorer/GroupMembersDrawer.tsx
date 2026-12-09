/**
 * @file Slide-out drawer showing direct and nested-expanded members of an account group.
 */
import { useEffect, useMemo, useState } from "react";
import { useGroupMembers } from "@/api/queries";
import type { EffectiveGroupMember, GroupDirectMember } from "@/api/types";
import { Alert, Badge, ErrorAlert, IconButton, Spinner, TablePager } from "@/components/ui";
import styles from "./GroupMembersDrawer.module.css";

interface GroupMembersDrawerProps {
  groupName: string | null;
  attributeKey?: string | null;
  attributeValue?: string;
  onClose: () => void;
}

function formatVia(viaPaths: string[][]): string {
  if (!viaPaths.length) return "Direct";
  const sorted = [...viaPaths].sort((a, b) => a.length - b.length);
  const first = sorted[0] ?? [];
  const label = first.length === 0 ? "Direct" : `via ${first.join(" → ")}`;
  return sorted.length > 1 ? `${label} (+${sorted.length - 1} other)` : label;
}

function HierarchyNode({
  groupName,
  ancestors,
  attributeKey,
  attributeValue,
}: {
  groupName: string;
  ancestors: string[];
  attributeKey?: string | null;
  attributeValue?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const lower = groupName.toLowerCase();
  const isCycle = ancestors.includes(lower);
  const query = useGroupMembers(expanded && !isCycle ? groupName : null, {
    attributeKey,
    attributeValue,
  });

  if (isCycle) {
    return (
      <div className={styles.row}>
        <div className={styles.rowTop}>
          <code className={styles.principal}>{groupName}</code>
          <Badge tone="warning">cycle</Badge>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.treeGroup}>
      <button
        type="button"
        className={styles.treeToggle}
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        <span>
          {expanded ? "▾" : "▸"} <code>{groupName}</code>
        </span>
        <Badge>GROUP</Badge>
      </button>
      {expanded && (
        <div className={styles.treeChildren}>
          {query.isPending ? (
            <Spinner label={`Loading ${groupName}…`} />
          ) : query.isError ? (
            <ErrorAlert error={query.error} title="Failed to load group" />
          ) : !query.data?.found ? (
            <div className={styles.meta}>Group not found in Account SCIM.</div>
          ) : query.data.directMembers.length === 0 ? (
            <div className={styles.meta}>No direct members.</div>
          ) : (
            query.data.directMembers.map((member) =>
              member.kind === "GROUP" ? (
                <HierarchyNode
                  key={`g:${member.id}`}
                  groupName={member.principalName}
                  ancestors={[...ancestors, lower]}
                  attributeKey={attributeKey}
                  attributeValue={attributeValue}
                />
              ) : (
                <DirectMemberRow key={`${member.kind}:${member.id}`} member={member} />
              ),
            )
          )}
        </div>
      )}
    </div>
  );
}

function DirectMemberRow({ member }: { member: GroupDirectMember }) {
  return (
    <div className={styles.row}>
      <div className={styles.rowTop}>
        <code className={styles.principal}>{member.principalName}</code>
        <Badge>{member.kind}</Badge>
      </div>
      {member.displayName && member.displayName !== member.principalName && (
        <div className={styles.meta}>{member.displayName}</div>
      )}
    </div>
  );
}

function EffectiveMemberRow({ member }: { member: EffectiveGroupMember }) {
  return (
    <div className={styles.row}>
      <div className={styles.rowTop}>
        <code className={styles.principal}>{member.principalName}</code>
        <Badge>{member.kind}</Badge>
      </div>
      <div className={styles.meta}>
        {member.displayName && member.displayName !== member.principalName
          ? `${member.displayName} · `
          : ""}
        {formatVia(member.viaPaths)}
      </div>
    </div>
  );
}

/**
 * Slide-out side drawer for inspecting members of an account group.
 */
export function GroupMembersDrawer({
  groupName,
  attributeKey,
  attributeValue,
  onClose,
}: GroupMembersDrawerProps) {
  const [tab, setTab] = useState<"effective" | "hierarchy">("effective");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<10 | 25 | 50 | 100>(25);

  const query = useGroupMembers(groupName, { attributeKey, attributeValue });

  useEffect(() => {
    setTab("effective");
    setSearch("");
    setPage(1);
  }, [groupName]);

  useEffect(() => {
    if (!groupName) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [groupName, onClose]);

  const filteredEffective = useMemo(() => {
    const items = query.data?.effectiveMembers ?? [];
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (m) =>
        m.principalName.toLowerCase().includes(q) ||
        m.displayName.toLowerCase().includes(q) ||
        m.viaPaths.some((p) => p.some((g) => g.toLowerCase().includes(q))),
    );
  }, [query.data?.effectiveMembers, search]);

  const pagedEffective = useMemo(() => {
    const start = (page - 1) * pageSize;
    return filteredEffective.slice(start, start + pageSize);
  }, [filteredEffective, page, pageSize]);

  if (!groupName) return null;

  const data = query.data;

  return (
    <>
      <div className={styles.backdrop} onClick={onClose} aria-hidden="true" />
      <aside
        className={styles.panel}
        role="dialog"
        aria-label={`Members of ${groupName}`}
      >
        <div className={styles.header}>
          <div>
            <h2 className={styles.heading}>
              <code>{groupName}</code>
            </h2>
            <p className={styles.subtitle}>
              {data?.found
                ? `${data.effectiveMembers.length} effective member${data.effectiveMembers.length === 1 ? "" : "s"} · ${data.directMembers.length} direct`
                : "Account group members"}
            </p>
          </div>
          <IconButton label="Close group members drawer" onClick={onClose}>
            ✕
          </IconButton>
        </div>

        {query.isPending && <Spinner label="Loading group members…" />}
        {query.isError && <ErrorAlert error={query.error} title="Could not load group members" />}

        {data && !data.found && (
          <Alert tone="warning" title="Group not found">
            <code>{groupName}</code> was not found in Account SCIM.
          </Alert>
        )}

        {data?.found && (
          <>
            {(data.maxDepthReached || data.truncated || data.cyclesDetected.length > 0) && (
              <Alert tone="warning" title="Partial expansion">
                {[
                  data.maxDepthReached && "Maximum nesting depth reached.",
                  data.truncated && "Member list truncated at safety limit.",
                  data.cyclesDetected.length > 0 &&
                    `Cycles skipped: ${data.cyclesDetected.join(", ")}.`,
                ]
                  .filter(Boolean)
                  .join(" ")}
              </Alert>
            )}

            <div className={styles.tabs} role="tablist" aria-label="Group member views">
              <button
                type="button"
                role="tab"
                aria-selected={tab === "effective"}
                className={`${styles.tab} ${tab === "effective" ? styles.tabActive : ""}`}
                onClick={() => setTab("effective")}
              >
                Effective ({data.effectiveMembers.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "hierarchy"}
                className={`${styles.tab} ${tab === "hierarchy" ? styles.tabActive : ""}`}
                onClick={() => setTab("hierarchy")}
              >
                Hierarchy ({data.directMembers.length})
              </button>
            </div>

            {tab === "effective" ? (
              <>
                <input
                  type="search"
                  className={styles.search}
                  placeholder="Filter members or source group…"
                  aria-label="Filter effective members"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setPage(1);
                  }}
                />
                {filteredEffective.length === 0 ? (
                  <div className={styles.empty}>
                    {data.effectiveMembers.length === 0
                      ? "No users or service principals in this group."
                      : "No members match your filter."}
                  </div>
                ) : (
                  <>
                    <div className={styles.list}>
                      {pagedEffective.map((m) => (
                        <EffectiveMemberRow key={`${m.kind}:${m.id}`} member={m} />
                      ))}
                    </div>
                    {filteredEffective.length > pageSize && (
                      <TablePager
                        total={filteredEffective.length}
                        page={page}
                        pageSize={pageSize}
                        onPageChange={setPage}
                        onPageSizeChange={(next) => {
                          setPageSize(next);
                          setPage(1);
                        }}
                      />
                    )}
                  </>
                )}
              </>
            ) : data.directMembers.length === 0 ? (
              <div className={styles.empty}>No direct members in this group.</div>
            ) : (
              <div className={styles.list}>
                {data.directMembers.map((member) =>
                  member.kind === "GROUP" ? (
                    <HierarchyNode
                      key={`g:${member.id}`}
                      groupName={member.principalName}
                      ancestors={[groupName.toLowerCase()]}
                      attributeKey={attributeKey}
                      attributeValue={attributeValue}
                    />
                  ) : (
                    <DirectMemberRow key={`${member.kind}:${member.id}`} member={member} />
                  ),
                )}
              </div>
            )}
          </>
        )}
      </aside>
    </>
  );
}
