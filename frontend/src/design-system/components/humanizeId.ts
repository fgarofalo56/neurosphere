/**
 * PRP-142: a readable name derived from a canonical id, for an entity without a catalog name.
 * Takes the last non-empty segment (ids are `<cloud>:<customer>:<deployment>:...`, and paths may
 * use `/`), turns `-`, `_` and `.` into spaces, splits camelCase and capitalises the first letter:
 * `commercial:acme:prod:domain:viewer-only` gives `Viewer only`.
 *
 * Created by PRP-142 item 1 because the domain picker needs it; item 2 owns this file.
 */
export function humanizeId(id: string): string {
  const segments = id.split(/[:/]/).filter((s) => s.trim() !== "");
  const last = segments.at(-1)?.trim() ?? "";
  const words = last
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[-_.]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (words === "") return id.trim();
  const lower = /^[A-Z0-9 ]+$/.test(words) ? words : words.toLowerCase();
  return `${lower.charAt(0).toUpperCase()}${lower.slice(1)}`;
}
