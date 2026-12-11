import type { AttributeDefinition } from "@/api/types";

/**
 * Purpose rules for Identity definitions. Mirrors `is_data_access_definition` on the backend:
 * the sensitivity definition composes `access_path.sensitivity` values, so it also binds the
 * access tag, but it is never a data-access definition.
 */
const SENSITIVITY_TAG = "sensitivity";

type DefinitionLike = Pick<AttributeDefinition, "key" | "governedTagKeys">;

export function isSensitivityDefinition(item: DefinitionLike): boolean {
  return (
    item.key.toLowerCase() === SENSITIVITY_TAG ||
    item.governedTagKeys.some((tag) => tag.toLowerCase() === SENSITIVITY_TAG)
  );
}

export function isDataAccessDefinition(
  item: DefinitionLike,
  accessTagKey: string | string[],
): boolean {
  const needles = (Array.isArray(accessTagKey) ? accessTagKey : [accessTagKey])
    .map((k) => k.trim().toLowerCase())
    .filter(Boolean);
  if (!needles.length || isSensitivityDefinition(item)) return false;
  const tagSet = new Set(item.governedTagKeys.map((tag) => tag.toLowerCase()));
  const keyLower = item.key.toLowerCase();
  if (keyLower === "data_access" && needles.some((n) => tagSet.has(n))) return true;
  return keyLower === needles[0] || needles.every((n) => tagSet.has(n));
}
