/**
 * @file Lazy Catalog -> Schema -> Table tree picker for Subscriptions.
 *
 * Uses `GET /api/subscriptions/browse` on demand (cached by React Query) so expanding a catalog
 * fetches its schemas and expanding a schema fetches its tables. Supports single-select (inside
 * an existing Picked object card) and multi-select (batch-adding catalogs, schemas, and tables).
 */
import { useMemo, useState } from "react";
import { useSubscriptionBrowse } from "@/api/queries";
import type { SecurableKind } from "@/api/types";
import { ErrorAlert } from "@/components/ui";
import shared from "../identity/IdentityPage.module.css";
import styles from "./Subscriptions.module.css";

export interface TreeSelection {
  kind: "CATALOG" | "SCHEMA" | "TABLE";
  fullName: string;
}

export const TREE_KINDS: SecurableKind[] = ["CATALOG", "SCHEMA", "TABLE"];

function tail(name: string): string {
  return name.split(".").pop() ?? name;
}

function keyOf(item: TreeSelection): string {
  return `${item.kind}:${item.fullName}`;
}

function isCoveredByParent(selected: Map<string, TreeSelection>, fullName: string, kind: "SCHEMA" | "TABLE"): boolean {
  const parts = fullName.split(".");
  if (selected.has(`CATALOG:${parts[0]}`)) return true;
  if (kind === "TABLE" && parts.length >= 2 && selected.has(`SCHEMA:${parts[0]}.${parts[1]}`)) return true;
  return false;
}

interface SingleProps {
  mode: "single";
  value: TreeSelection | null;
  onSelect: (selection: TreeSelection) => void;
}

interface MultiProps {
  mode: "multi";
  selected: TreeSelection[];
  onChange: (selected: TreeSelection[]) => void;
}

type CatalogTreePickerProps = SingleProps | MultiProps;

export function CatalogTreePicker(props: CatalogTreePickerProps) {
  const [filter, setFilter] = useState("");
  const initialExpanded = useMemo(() => {
    const out = new Set<string>();
    if (props.mode === "single" && props.value?.fullName) {
      const parts = props.value.fullName.split(".");
      if (parts.length >= 2) out.add(`cat:${parts[0]}`);
      if (parts.length >= 3) out.add(`sch:${parts[0]}.${parts[1]}`);
    }
    return out;
  }, [props.mode, props.mode === "single" ? props.value?.fullName : ""]);

  const [expanded, setExpanded] = useState<Set<string>>(() => initialExpanded);
  const catalogs = useSubscriptionBrowse("CATALOG", null, true);
  const query = filter.trim().toLowerCase();

  const selectedMap = useMemo(() => {
    const map = new Map<string, TreeSelection>();
    if (props.mode === "multi") {
      for (const item of props.selected) map.set(keyOf(item), item);
    } else if (props.value?.fullName) {
      map.set(keyOf(props.value), props.value);
    }
    return map;
  }, [props]);

  const toggleExpand = (nodeKey: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(nodeKey)) next.delete(nodeKey);
      else next.add(nodeKey);
      return next;
    });
  };

  const handleToggle = (item: TreeSelection) => {
    if (props.mode === "single") {
      props.onSelect(item);
      return;
    }
    const k = keyOf(item);
    const next = new Map(selectedMap);
    if (next.has(k)) {
      next.delete(k);
    } else {
      // Adding a parent supersedes any already-checked descendants under it.
      if (item.kind === "CATALOG") {
        for (const [existingKey, existing] of next) {
          if (existing.fullName.startsWith(`${item.fullName}.`)) next.delete(existingKey);
        }
      } else if (item.kind === "SCHEMA") {
        for (const [existingKey, existing] of next) {
          if (existing.kind === "TABLE" && existing.fullName.startsWith(`${item.fullName}.`)) {
            next.delete(existingKey);
          }
        }
      }
      next.set(k, item);
    }
    props.onChange(Array.from(next.values()));
  };

  const allCatalogs = catalogs.data?.items ?? [];
  const visibleCatalogs = useMemo(() => {
    if (!query) return allCatalogs;
    return allCatalogs.filter((c) => c.name.toLowerCase().includes(query) || expanded.has(`cat:${c.name}`));
  }, [allCatalogs, query, expanded]);

  return (
    <div className={styles.treeWrap}>
      <div className={styles.treeHeader}>
        <input
          type="search"
          className={shared.input}
          aria-label="Filter catalogs, schemas, or tables"
          placeholder="Filter catalogs, schemas, or tables…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        {props.mode === "single" && props.value?.fullName && (
          <span className={styles.treeSelectedHint}>
            Selected: <code className={styles.mono}>{props.value.fullName}</code> ({props.value.kind.toLowerCase()})
          </span>
        )}
      </div>

      {catalogs.error && <ErrorAlert error={catalogs.error} title="Could not list catalogs" />}

      <div className={styles.treeBox} role="tree" aria-label="Catalog, schema, and table browser">
        {catalogs.isPending ? (
          <p className={styles.treeEmpty}>Loading catalogs…</p>
        ) : visibleCatalogs.length === 0 ? (
          <p className={styles.treeEmpty}>No matching catalogs.</p>
        ) : (
          visibleCatalogs.map((cat) => (
            <CatalogBranch
              key={cat.name}
              catalogName={cat.name}
              mode={props.mode}
              query={query}
              expanded={expanded}
              selectedMap={selectedMap}
              onToggleExpand={toggleExpand}
              onSelect={handleToggle}
            />
          ))
        )}
      </div>
    </div>
  );
}

function CatalogBranch({
  catalogName,
  mode,
  query,
  expanded,
  selectedMap,
  onToggleExpand,
  onSelect,
}: {
  catalogName: string;
  mode: "single" | "multi";
  query: string;
  expanded: Set<string>;
  selectedMap: Map<string, TreeSelection>;
  onToggleExpand: (key: string) => void;
  onSelect: (item: TreeSelection) => void;
}) {
  const nodeKey = `cat:${catalogName}`;
  const isOpen = expanded.has(nodeKey);
  const schemas = useSubscriptionBrowse("SCHEMA", catalogName, isOpen);
  const isSelected = selectedMap.has(`CATALOG:${catalogName}`);

  const schemaItems = schemas.data?.items ?? [];
  const catalogMatches = !query || catalogName.toLowerCase().includes(query);
  const visibleSchemas = useMemo(() => {
    if (!query || catalogMatches) return schemaItems;
    return schemaItems.filter(
      (s) => s.name.toLowerCase().includes(query) || expanded.has(`sch:${s.name}`),
    );
  }, [schemaItems, query, catalogMatches, expanded]);

  return (
    <div role="treeitem" aria-expanded={isOpen} aria-selected={isSelected}>
      <div className={`${styles.treeRow} ${isSelected ? styles.treeRowSelected : ""}`}>
        <button
          type="button"
          className={styles.treeChevron}
          aria-label={`${isOpen ? "Collapse" : "Expand"} catalog ${catalogName}`}
          onClick={() => onToggleExpand(nodeKey)}
        >
          {isOpen ? "▾" : "▸"}
        </button>
        {mode === "multi" ? (
          <label className={styles.treeLabel}>
            <input
              type="checkbox"
              checked={isSelected}
              onChange={() => onSelect({ kind: "CATALOG", fullName: catalogName })}
            />
            <span className={styles.treeKind}>Catalog</span>
            <span className={styles.treeName}>{catalogName}</span>
          </label>
        ) : (
          <button
            type="button"
            className={styles.treeSelectBtn}
            onClick={() => onSelect({ kind: "CATALOG", fullName: catalogName })}
          >
            <span className={styles.treeKind}>Catalog</span>
            <span className={styles.treeName}>{catalogName}</span>
          </button>
        )}
      </div>

      {isOpen && (
        <div className={styles.treeChildren} role="group">
          {schemas.isPending ? (
            <div className={styles.treeStatus}>Loading schemas…</div>
          ) : schemas.error ? (
            <div className={styles.treeStatus}>Could not load schemas</div>
          ) : visibleSchemas.length === 0 ? (
            <div className={styles.treeStatus}>No schemas</div>
          ) : (
            visibleSchemas.map((sch) => (
              <SchemaBranch
                key={sch.name}
                schemaFullName={sch.name}
                mode={mode}
                query={catalogMatches ? "" : query}
                expanded={expanded}
                selectedMap={selectedMap}
                onToggleExpand={onToggleExpand}
                onSelect={onSelect}
              />
            ))
          )}
        </div>
      )}
    </div>
  );
}

function SchemaBranch({
  schemaFullName,
  mode,
  query,
  expanded,
  selectedMap,
  onToggleExpand,
  onSelect,
}: {
  schemaFullName: string;
  mode: "single" | "multi";
  query: string;
  expanded: Set<string>;
  selectedMap: Map<string, TreeSelection>;
  onToggleExpand: (key: string) => void;
  onSelect: (item: TreeSelection) => void;
}) {
  const nodeKey = `sch:${schemaFullName}`;
  const isOpen = expanded.has(nodeKey);
  const tables = useSubscriptionBrowse("TABLE", schemaFullName, isOpen);
  const isSelected = selectedMap.has(`SCHEMA:${schemaFullName}`);
  const covered = mode === "multi" && isCoveredByParent(selectedMap, schemaFullName, "SCHEMA");
  const shortName = tail(schemaFullName);

  const tableItems = tables.data?.items ?? [];
  const schemaMatches = !query || schemaFullName.toLowerCase().includes(query);
  const visibleTables = useMemo(() => {
    if (!query || schemaMatches) return tableItems;
    return tableItems.filter((t) => t.name.toLowerCase().includes(query));
  }, [tableItems, query, schemaMatches]);

  return (
    <div role="treeitem" aria-expanded={isOpen} aria-selected={isSelected}>
      <div className={`${styles.treeRow} ${isSelected ? styles.treeRowSelected : ""}`}>
        <button
          type="button"
          className={styles.treeChevron}
          aria-label={`${isOpen ? "Collapse" : "Expand"} schema ${schemaFullName}`}
          onClick={() => onToggleExpand(nodeKey)}
        >
          {isOpen ? "▾" : "▸"}
        </button>
        {mode === "multi" ? (
          <label className={`${styles.treeLabel} ${covered ? styles.treeCovered : ""}`}>
            <input
              type="checkbox"
              checked={isSelected || covered}
              disabled={covered}
              onChange={() => onSelect({ kind: "SCHEMA", fullName: schemaFullName })}
            />
            <span className={styles.treeKind}>Schema</span>
            <span className={styles.treeName}>{shortName}</span>
            {covered && <span className={styles.treeHint}>covered by catalog</span>}
          </label>
        ) : (
          <button
            type="button"
            className={styles.treeSelectBtn}
            onClick={() => onSelect({ kind: "SCHEMA", fullName: schemaFullName })}
          >
            <span className={styles.treeKind}>Schema</span>
            <span className={styles.treeName}>{shortName}</span>
          </button>
        )}
      </div>

      {isOpen && (
        <div className={styles.treeChildren} role="group">
          {tables.isPending ? (
            <div className={styles.treeStatus}>Loading tables…</div>
          ) : tables.error ? (
            <div className={styles.treeStatus}>Could not load tables</div>
          ) : visibleTables.length === 0 ? (
            <div className={styles.treeStatus}>No tables</div>
          ) : (
            visibleTables.map((tbl) => {
              const tblSelected = selectedMap.has(`TABLE:${tbl.name}`);
              const tblCovered = mode === "multi" && isCoveredByParent(selectedMap, tbl.name, "TABLE");
              return (
                <div
                  key={tbl.name}
                  role="treeitem"
                  aria-selected={tblSelected}
                  className={`${styles.treeRow} ${styles.treeLeafRow} ${tblSelected ? styles.treeRowSelected : ""}`}
                >
                  {mode === "multi" ? (
                    <label className={`${styles.treeLabel} ${tblCovered ? styles.treeCovered : ""}`}>
                      <input
                        type="checkbox"
                        checked={tblSelected || tblCovered}
                        disabled={tblCovered}
                        onChange={() => onSelect({ kind: "TABLE", fullName: tbl.name })}
                      />
                      <span className={styles.treeKind}>Table</span>
                      <span className={styles.treeName}>{tail(tbl.name)}</span>
                      {tblCovered && <span className={styles.treeHint}>covered by parent</span>}
                    </label>
                  ) : (
                    <button
                      type="button"
                      className={styles.treeSelectBtn}
                      onClick={() => onSelect({ kind: "TABLE", fullName: tbl.name })}
                    >
                      <span className={styles.treeKind}>Table</span>
                      <span className={styles.treeName}>{tail(tbl.name)}</span>
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
