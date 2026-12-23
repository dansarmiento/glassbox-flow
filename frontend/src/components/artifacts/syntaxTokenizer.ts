import type { CodeLanguage } from "../../contracts/generated";

export type SyntaxTokenKind =
  | "keyword"
  | "operator"
  | "string"
  | "number"
  | "key"
  | "comment"
  | "punctuation"
  | "plain";

export interface SyntaxToken {
  readonly kind: SyntaxTokenKind;
  readonly text: string;
}

export interface TokenizedLine {
  readonly lineNumber: number;
  readonly raw: string;
  readonly tokens: readonly SyntaxToken[];
}

export const SYNTAX_TOKEN_CLASSES: Readonly<Record<SyntaxTokenKind, string>> = {
  keyword: "text-[#22D3EE]",
  operator: "text-[#22D3EE] font-semibold",
  string: "text-[#10B981]",
  number: "text-[#F59E0B] tabular-nums",
  key: "text-[#22D3EE]",
  comment: "text-slate-500 italic",
  punctuation: "text-slate-400",
  plain: "text-slate-200",
};

const SPARK_OPERATORS = new Set<string>([
  "AdaptiveSparkPlan",
  "AQEShuffleRead",
  "BroadcastExchange",
  "BroadcastHashJoin",
  "BroadcastNestedLoopJoin",
  "ColumnarToRow",
  "Exchange",
  "Expand",
  "FileScan",
  "Filter",
  "HashAggregate",
  "LocalTableScan",
  "PhotonFilter",
  "PhotonGroupingAgg",
  "PhotonHashAggregate",
  "PhotonProject",
  "PhotonShuffleExchangeSink",
  "PhotonShuffleExchangeSource",
  "PhotonSortMergeJoin",
  "Project",
  "Scan",
  "ShuffleQueryStage",
  "Sort",
  "SortMergeJoin",
  "Union",
  "WholeStageCodegen",
  "Window",
]);

const SPARK_KEYWORDS = new Set<string>([
  "Inner",
  "LeftOuter",
  "RightOuter",
  "FullOuter",
  "LeftSemi",
  "LeftAnti",
  "parquet",
  "delta",
  "orc",
  "csv",
  "json",
  "coalesced",
  "skewed",
]);

const SQL_KEYWORDS = new Set<string>([
  "ALL",
  "ALTER",
  "AND",
  "AS",
  "ASC",
  "AVG",
  "BETWEEN",
  "BY",
  "CASE",
  "CAST",
  "COALESCE",
  "COUNT",
  "CREATE",
  "CROSS",
  "DECIMAL",
  "DELETE",
  "DESC",
  "DISTINCT",
  "DROP",
  "ELSE",
  "END",
  "EXISTS",
  "EXPLAIN",
  "FORMATTED",
  "FROM",
  "FULL",
  "GROUP",
  "HAVING",
  "IN",
  "INNER",
  "INSERT",
  "INTO",
  "IS",
  "JOIN",
  "LEFT",
  "LIKE",
  "LIMIT",
  "MAX",
  "MIN",
  "NOT",
  "NULL",
  "OFFSET",
  "ON",
  "OR",
  "ORDER",
  "OUTER",
  "OVER",
  "PARTITION",
  "QUALIFY",
  "RIGHT",
  "SELECT",
  "SET",
  "SUM",
  "TABLE",
  "THEN",
  "UNION",
  "UPDATE",
  "VALUES",
  "VIEW",
  "WHEN",
  "WHERE",
  "WITH",
]);

const PYTHON_KEYWORDS = new Set<string>([
  "and",
  "as",
  "assert",
  "async",
  "await",
  "break",
  "class",
  "continue",
  "def",
  "del",
  "elif",
  "else",
  "except",
  "finally",
  "for",
  "from",
  "global",
  "if",
  "import",
  "in",
  "is",
  "lambda",
  "nonlocal",
  "not",
  "or",
  "pass",
  "raise",
  "return",
  "try",
  "while",
  "with",
  "yield",
]);

function pushToken(tokens: SyntaxToken[], kind: SyntaxTokenKind, text: string): void {
  if (text.length === 0) {
    return;
  }
  const prev = tokens[tokens.length - 1];
  if (prev && prev.kind === kind) {
    tokens[tokens.length - 1] = { kind, text: prev.text + text };
  } else {
    tokens.push({ kind, text });
  }
}

function readQuoted(line: string, start: number, quote: string): number {
  let i = start + 1;
  while (i < line.length) {
    const ch = line[i];
    if (ch === "\\" && i + 1 < line.length) {
      i += 2;
      continue;
    }
    if (ch === quote) {
      return i + 1;
    }
    i += 1;
  }
  return line.length;
}

function tokenizeJsonLine(line: string): readonly SyntaxToken[] {
  const tokens: SyntaxToken[] = [];
  let i = 0;

  while (i < line.length) {
    const ch = line[i] ?? "";

    if (ch === '"') {
      const end = readQuoted(line, i, '"');
      const rawStr = line.slice(i, end);
      let look = end;
      while (look < line.length && (line[look] === " " || line[look] === "\t")) {
        look += 1;
      }
      const isKey = line[look] === ":";
      pushToken(tokens, isKey ? "key" : "string", rawStr);
      i = end;
      continue;
    }

    if (/[{}\[\]:,]/.test(ch)) {
      pushToken(tokens, "punctuation", ch);
      i += 1;
      continue;
    }

    const numMatch = line.slice(i).match(/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/);
    if (numMatch && numMatch[0]) {
      pushToken(tokens, "number", numMatch[0]);
      i += numMatch[0].length;
      continue;
    }

    const litMatch = line.slice(i).match(/^(?:true|false|null)\b/);
    if (litMatch && litMatch[0]) {
      pushToken(tokens, "number", litMatch[0]);
      i += litMatch[0].length;
      continue;
    }

    pushToken(tokens, "plain", ch);
    i += 1;
  }

  return tokens;
}

function tokenizeSparkPlanLine(line: string): readonly SyntaxToken[] {
  const tokens: SyntaxToken[] = [];
  if (/^\s*==.*==\s*$/.test(line)) {
    return [{ kind: "comment", text: line }];
  }

  let i = 0;
  while (i < line.length) {
    const rest = line.slice(i);
    const ch = line[i] ?? "";

    if (ch === "'" || ch === '"') {
      const end = readQuoted(line, i, ch);
      pushToken(tokens, "string", line.slice(i, end));
      i = end;
      continue;
    }

    const skewMatch = rest.match(/^(?:isSkew=(?:true|false)|isFinalPlan=(?:true|false))\b/);
    if (skewMatch && skewMatch[0]) {
      pushToken(tokens, "number", skewMatch[0]);
      i += skewMatch[0].length;
      continue;
    }

    const treeMatch = rest.match(/^(?:\+-|:-)/);
    if (treeMatch && treeMatch[0]) {
      pushToken(tokens, "punctuation", treeMatch[0]);
      i += treeMatch[0].length;
      continue;
    }

    const identMatch = rest.match(/^[A-Za-z_][A-Za-z0-9_]*/);
    if (identMatch && identMatch[0]) {
      const word = identMatch[0];
      const nextChar = line[i + word.length];
      if (SPARK_OPERATORS.has(word)) {
        pushToken(tokens, "operator", word);
      } else if (word === "true" || word === "false") {
        pushToken(tokens, "number", word);
      } else if (nextChar === "=") {
        pushToken(tokens, "key", word);
      } else if (SPARK_KEYWORDS.has(word)) {
        pushToken(tokens, "keyword", word);
      } else {
        pushToken(tokens, "plain", word);
      }
      i += word.length;
      continue;
    }

    const numMatch = rest.match(/^\d+(?:\.\d+)?/);
    if (numMatch && numMatch[0]) {
      pushToken(tokens, "number", numMatch[0]);
      i += numMatch[0].length;
      continue;
    }

    if (/[()\[\],=#|:]/.test(ch)) {
      pushToken(tokens, "punctuation", ch);
      i += 1;
      continue;
    }

    pushToken(tokens, "plain", ch);
    i += 1;
  }

  return tokens;
}

function tokenizeSqlLine(line: string): readonly SyntaxToken[] {
  const tokens: SyntaxToken[] = [];
  let i = 0;

  while (i < line.length) {
    const rest = line.slice(i);
    const ch = line[i] ?? "";

    if (rest.startsWith("--")) {
      pushToken(tokens, "comment", rest);
      break;
    }

    if (rest.startsWith("/*")) {
      const closeIdx = rest.indexOf("*/", 2);
      const len = closeIdx === -1 ? rest.length : closeIdx + 2;
      pushToken(tokens, "comment", rest.slice(0, len));
      i += len;
      continue;
    }

    if (ch === "'" || ch === '"') {
      const end = readQuoted(line, i, ch);
      pushToken(tokens, "string", line.slice(i, end));
      i = end;
      continue;
    }

    const identMatch = rest.match(/^[A-Za-z_][A-Za-z0-9_]*/);
    if (identMatch && identMatch[0]) {
      const word = identMatch[0];
      const upper = word.toUpperCase();
      if (upper === "TRUE" || upper === "FALSE") {
        pushToken(tokens, "number", word);
      } else if (SQL_KEYWORDS.has(upper)) {
        pushToken(tokens, "keyword", word);
      } else {
        pushToken(tokens, "plain", word);
      }
      i += word.length;
      continue;
    }

    const numMatch = rest.match(/^\d+(?:\.\d+)?/);
    if (numMatch && numMatch[0]) {
      pushToken(tokens, "number", numMatch[0]);
      i += numMatch[0].length;
      continue;
    }

    if (/[(),.;=<>!+\-*/]/.test(ch)) {
      pushToken(tokens, "punctuation", ch);
      i += 1;
      continue;
    }

    pushToken(tokens, "plain", ch);
    i += 1;
  }

  return tokens;
}

function tokenizePythonLine(line: string): readonly SyntaxToken[] {
  const tokens: SyntaxToken[] = [];
  let i = 0;

  while (i < line.length) {
    const rest = line.slice(i);
    const ch = line[i] ?? "";

    if (ch === "#") {
      pushToken(tokens, "comment", rest);
      break;
    }

    const prefixedStr = rest.match(/^[fFrRbBuU]{1,2}(["'])/);
    if (prefixedStr && prefixedStr[1]) {
      const quoteIdx = i + prefixedStr[0].length - 1;
      const end = readQuoted(line, quoteIdx, prefixedStr[1]);
      pushToken(tokens, "string", line.slice(i, end));
      i = end;
      continue;
    }

    if (ch === "'" || ch === '"') {
      const end = readQuoted(line, i, ch);
      pushToken(tokens, "string", line.slice(i, end));
      i = end;
      continue;
    }

    const identMatch = rest.match(/^[A-Za-z_][A-Za-z0-9_]*/);
    if (identMatch && identMatch[0]) {
      const word = identMatch[0];
      if (word === "True" || word === "False" || word === "None") {
        pushToken(tokens, "number", word);
      } else if (PYTHON_KEYWORDS.has(word)) {
        pushToken(tokens, "keyword", word);
      } else {
        pushToken(tokens, "plain", word);
      }
      i += word.length;
      continue;
    }

    const numMatch = rest.match(/^\d+(?:\.\d+)?/);
    if (numMatch && numMatch[0]) {
      pushToken(tokens, "number", numMatch[0]);
      i += numMatch[0].length;
      continue;
    }

    if (/[()\[\]{},.:;=<>!+\-*/@]/.test(ch)) {
      pushToken(tokens, "punctuation", ch);
      i += 1;
      continue;
    }

    pushToken(tokens, "plain", ch);
    i += 1;
  }

  return tokens;
}

export function tokenizeCode(
  codeText: string,
  language: CodeLanguage,
): readonly TokenizedLine[] {
  const lines = codeText.replace(/\r\n/g, "\n").split("\n");
  return lines.map((raw, idx) => {
    let tokens: readonly SyntaxToken[];
    switch (language) {
      case "json_tool":
        tokens = tokenizeJsonLine(raw);
        break;
      case "spark_plan":
        tokens = tokenizeSparkPlanLine(raw);
        break;
      case "sql":
        tokens = tokenizeSqlLine(raw);
        break;
      case "python":
        tokens = tokenizePythonLine(raw);
        break;
    }
    return {
      lineNumber: idx + 1,
      raw,
      tokens,
    };
  });
}
