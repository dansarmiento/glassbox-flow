import type { JsonPatchOperation } from "../contracts/generated";

export interface JsonPatchResult {
  readonly state: Record<string, unknown>;
  readonly error: string | null;
}

export const FORBIDDEN_PROTOTYPE_KEYS: ReadonlySet<string> = new Set([
  "__proto__",
  "constructor",
  "prototype",
]);

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function assertSafeObjectKey(key: string, context: string): void {
  if (FORBIDDEN_PROTOTYPE_KEYS.has(key)) {
    throw new Error(`Forbidden prototype key "${key}" in ${context}.`);
  }
}

function defineOwnProperty(
  target: Record<string, unknown>,
  key: string,
  value: unknown,
): void {
  assertSafeObjectKey(key, "JSON object assignment");
  Object.defineProperty(target, key, {
    value,
    writable: true,
    enumerable: true,
    configurable: true,
  });
}

function parseArrayIndex(token: string): number | null {
  if (token.length === 0) {
    return null;
  }
  const idx = Number(token);
  if (!Number.isInteger(idx) || idx < 0 || String(idx) !== token) {
    return null;
  }
  return idx;
}

export function deepClone<T>(value: T): T {
  if (value === null || typeof value !== "object") {
    return value;
  }
  if (Array.isArray(value)) {
    return value.map((item) => deepClone(item)) as unknown as T;
  }
  const source = value as Record<string, unknown>;
  const result: Record<string, unknown> = {};
  for (const key of Object.keys(source)) {
    if (!Object.prototype.hasOwnProperty.call(source, key)) {
      continue;
    }
    if (FORBIDDEN_PROTOTYPE_KEYS.has(key)) {
      continue;
    }
    defineOwnProperty(result, key, deepClone(source[key]));
  }
  return result as T;
}

export function deepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) {
    return true;
  }
  if (typeof a !== typeof b || a === null || b === null) {
    return false;
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    if (a.length !== b.length) {
      return false;
    }
    for (let i = 0; i < a.length; i += 1) {
      if (!deepEqual(a[i], b[i])) {
        return false;
      }
    }
    return true;
  }
  if (isPlainObject(a) && isPlainObject(b)) {
    const keysA = Object.keys(a);
    const keysB = Object.keys(b);
    if (keysA.length !== keysB.length) {
      return false;
    }
    for (const key of keysA) {
      if (
        !Object.prototype.hasOwnProperty.call(a, key) ||
        !Object.prototype.hasOwnProperty.call(b, key)
      ) {
        return false;
      }
      if (!deepEqual(a[key], b[key])) {
        return false;
      }
    }
    return true;
  }
  return false;
}

export function decodeJsonPointer(pointer: string): string[] {
  if (pointer === "") {
    return [];
  }
  if (!pointer.startsWith("/")) {
    throw new Error(`Invalid RFC 6901 JSON Pointer "${pointer}": must start with "/".`);
  }
  const tokens = pointer
    .slice(1)
    .split("/")
    .map((segment) => segment.replace(/~1/g, "/").replace(/~0/g, "~"));

  for (const token of tokens) {
    assertSafeObjectKey(token, `RFC 6901 JSON Pointer "${pointer}"`);
  }
  return tokens;
}

function getAtTokens(root: unknown, tokens: readonly string[]): { found: boolean; value: unknown } {
  let cursor: unknown = root;
  for (const token of tokens) {
    if (Array.isArray(cursor)) {
      const idx = parseArrayIndex(token);
      if (idx === null || idx >= cursor.length) {
        return { found: false, value: undefined };
      }
      cursor = cursor[idx];
    } else if (isPlainObject(cursor)) {
      assertSafeObjectKey(token, "JSON Pointer read");
      if (!Object.prototype.hasOwnProperty.call(cursor, token)) {
        return { found: false, value: undefined };
      }
      cursor = cursor[token];
    } else {
      return { found: false, value: undefined };
    }
  }
  return { found: true, value: cursor };
}

function getAtPointer(root: unknown, pointer: string): { found: boolean; value: unknown } {
  return getAtTokens(root, decodeJsonPointer(pointer));
}

function resolveParentForWrite(
  root: Record<string, unknown>,
  tokens: readonly string[],
  createMissing: boolean,
): Record<string, unknown> | unknown[] {
  let cursor: unknown = root;
  for (let i = 0; i < tokens.length - 1; i += 1) {
    const token = tokens[i];
    if (token === undefined) {
      break;
    }
    if (Array.isArray(cursor)) {
      const idx = parseArrayIndex(token);
      if (idx === null || idx >= cursor.length) {
        throw new Error(`Array index out of bounds at "${token}".`);
      }
      cursor = cursor[idx];
    } else if (isPlainObject(cursor)) {
      assertSafeObjectKey(token, "JSON Pointer traversal");
      const hasOwnSegment = Object.prototype.hasOwnProperty.call(cursor, token);
      const next = hasOwnSegment ? cursor[token] : undefined;
      if (!hasOwnSegment || (!Array.isArray(next) && !isPlainObject(next))) {
        if (!createMissing) {
          throw new Error(`Missing parent segment "${token}".`);
        }
        const created: Record<string, unknown> = {};
        defineOwnProperty(cursor, token, created);
        cursor = created;
      } else {
        cursor = next;
      }
    } else {
      throw new Error(`Cannot traverse non-container at "${token}".`);
    }
  }
  if (Array.isArray(cursor) || isPlainObject(cursor)) {
    return cursor;
  }
  throw new Error("Target parent is not an object or array.");
}

function setAtPointer(
  root: Record<string, unknown>,
  pointer: string,
  value: unknown,
  mode: "add" | "replace",
): Record<string, unknown> {
  const tokens = decodeJsonPointer(pointer);
  if (tokens.length === 0) {
    if (isPlainObject(value)) {
      return deepClone(value);
    }
    throw new Error("Root JSON Patch replacement must be a JSON object.");
  }

  const leaf = tokens[tokens.length - 1];
  if (leaf === undefined) {
    return root;
  }

  // Lenient upsert on replace ensures STATE_DELTA without prior STATE_SNAPSHOT succeeds.
  const parent = resolveParentForWrite(root, tokens, true);
  const clonedValue = deepClone(value);

  if (Array.isArray(parent)) {
    if (leaf === "-") {
      parent.push(clonedValue);
    } else {
      const idx = parseArrayIndex(leaf);
      if (idx === null) {
        throw new Error(`Invalid array index "${leaf}".`);
      }
      if (mode === "add") {
        if (idx >= parent.length) {
          parent.push(clonedValue);
        } else {
          parent.splice(idx, 0, clonedValue);
        }
      } else {
        if (idx >= parent.length) {
          parent.push(clonedValue);
        } else {
          parent[idx] = clonedValue;
        }
      }
    }
  } else if (isPlainObject(parent)) {
    assertSafeObjectKey(leaf, "JSON Pointer write");
    const hasOwnLeaf = Object.prototype.hasOwnProperty.call(parent, leaf);
    if (hasOwnLeaf || mode === "add" || mode === "replace") {
      defineOwnProperty(parent, leaf, clonedValue);
    }
  } else {
    throw new Error("Target parent is not an object or array.");
  }

  return root;
}

function removeAtPointer(root: Record<string, unknown>, pointer: string): unknown {
  const tokens = decodeJsonPointer(pointer);
  if (tokens.length === 0) {
    return root;
  }
  const leaf = tokens[tokens.length - 1];
  if (leaf === undefined) {
    return undefined;
  }

  let cursor: unknown = root;
  for (let i = 0; i < tokens.length - 1; i += 1) {
    const token = tokens[i];
    if (token === undefined) {
      return undefined;
    }
    if (Array.isArray(cursor)) {
      const idx = parseArrayIndex(token);
      if (idx === null || idx >= cursor.length) {
        return undefined;
      }
      cursor = cursor[idx];
    } else if (isPlainObject(cursor)) {
      assertSafeObjectKey(token, "JSON Pointer removal");
      if (!Object.prototype.hasOwnProperty.call(cursor, token)) {
        return undefined;
      }
      cursor = cursor[token];
    } else {
      return undefined;
    }
  }

  if (Array.isArray(cursor)) {
    const idx = parseArrayIndex(leaf);
    if (idx === null || idx >= cursor.length) {
      return undefined;
    }
    const [removed] = cursor.splice(idx, 1);
    return removed;
  }
  if (isPlainObject(cursor)) {
    assertSafeObjectKey(leaf, "JSON Pointer removal");
    if (Object.prototype.hasOwnProperty.call(cursor, leaf)) {
      const removed = cursor[leaf];
      delete cursor[leaf];
      return removed;
    }
  }
  return undefined;
}

/**
 * Immutable RFC 6902 JSON Patch applier.
 * Uses lenient upsert for `replace` so STATE_DELTA events arriving without a
 * prior STATE_SNAPSHOT still reconstruct state deterministically.
 */
export function applyJsonPatch(
  base: Readonly<Record<string, unknown>> | null | undefined,
  ops: readonly JsonPatchOperation[],
): Record<string, unknown> {
  let current: Record<string, unknown> = base ? deepClone(base) : {};

  for (const op of ops) {
    switch (op.op) {
      case "add": {
        current = setAtPointer(current, op.path, op.value, "add");
        break;
      }
      case "replace": {
        current = setAtPointer(current, op.path, op.value, "replace");
        break;
      }
      case "remove": {
        removeAtPointer(current, op.path);
        break;
      }
      case "move": {
        if (!op.from) {
          throw new Error('RFC 6902 "move" operation requires a "from" pointer.');
        }
        decodeJsonPointer(op.path);
        const existing = getAtPointer(current, op.from);
        if (!existing.found) {
          throw new Error(`RFC 6902 "move" source path "${op.from}" not found.`);
        }
        const movedValue = removeAtPointer(current, op.from);
        current = setAtPointer(current, op.path, movedValue, "add");
        break;
      }
      case "copy": {
        if (!op.from) {
          throw new Error('RFC 6902 "copy" operation requires a "from" pointer.');
        }
        decodeJsonPointer(op.path);
        const existing = getAtPointer(current, op.from);
        if (!existing.found) {
          throw new Error(`RFC 6902 "copy" source path "${op.from}" not found.`);
        }
        current = setAtPointer(current, op.path, existing.value, "add");
        break;
      }
      case "test": {
        const existing = getAtPointer(current, op.path);
        if (!existing.found || !deepEqual(existing.value, op.value)) {
          throw new Error(`RFC 6902 "test" assertion failed at path "${op.path}".`);
        }
        break;
      }
    }
  }

  return current;
}

export function applyJsonPatchSafe(
  base: Readonly<Record<string, unknown>> | null | undefined,
  ops: readonly JsonPatchOperation[],
): JsonPatchResult {
  try {
    return {
      state: applyJsonPatch(base, ops),
      error: null,
    };
  } catch (err) {
    return {
      state: base ? deepClone(base) : {},
      error: err instanceof Error ? err.message : "Failed to apply JSON patch.",
    };
  }
}
