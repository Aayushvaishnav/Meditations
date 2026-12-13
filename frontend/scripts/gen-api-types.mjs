#!/usr/bin/env node
/**
 * Generate TypeScript schema interfaces from FastAPI's OpenAPI JSON.
 *
 * Usage:
 *   node scripts/gen-api-types.mjs          # writes src/api/schema.generated.ts
 *   node scripts/gen-api-types.mjs --check  # exits non-zero if out of date
 */
import { execFileSync } from "node:child_process"
import { readFileSync, writeFileSync } from "node:fs"
import { dirname, resolve } from "node:path"
import { fileURLToPath } from "node:url"

const __dirname = dirname(fileURLToPath(import.meta.url))
const frontendDir = resolve(__dirname, "..")
const repoRoot = resolve(frontendDir, "..")
const outPath = resolve(frontendDir, "src/api/schema.generated.ts")
const checkMode = process.argv.includes("--check")

const rawJson = execFileSync(
  "uv",
  ["run", "python", "scripts/export_openapi.py", "-"],
  { cwd: resolve(repoRoot, "backend"), encoding: "utf-8", maxBuffer: 20 * 1024 * 1024 },
)
const spec = JSON.parse(rawJson)
const schemas = spec.components?.schemas ?? {}

function refName(ref) {
  return ref.replace(/^#\/components\/schemas\//, "")
}

function toTsType(node) {
  if (!node || typeof node !== "object") return "unknown"
  if (node.$ref) return `components["schemas"][${JSON.stringify(refName(node.$ref))}]`
  if (Array.isArray(node.enum)) {
    return node.enum.map((v) => JSON.stringify(v)).join(" | ")
  }
  if ("const" in node) return JSON.stringify(node.const)
  if (Array.isArray(node.anyOf)) {
    return node.anyOf.map(toTsType).join(" | ")
  }
  if (Array.isArray(node.oneOf)) {
    return node.oneOf.map(toTsType).join(" | ")
  }
  if (Array.isArray(node.allOf)) {
    return node.allOf.map(toTsType).join(" & ")
  }
  if (node.type === "null") return "null"
  if (node.type === "string") return "string"
  if (node.type === "integer" || node.type === "number") return "number"
  if (node.type === "boolean") return "boolean"
  if (node.type === "array") {
    const inner = toTsType(node.items)
    return inner.includes(" | ") ? `(${inner})[]` : `${inner}[]`
  }
  if (node.type === "object") {
    if (node.properties && Object.keys(node.properties).length > 0) {
      const req = new Set(node.required ?? [])
      const entries = Object.keys(node.properties)
        .sort()
        .map((k) => {
          const opt = req.has(k) ? "" : "?"
          return `${JSON.stringify(k)}${opt}: ${toTsType(node.properties[k])}`
        })
      return `{ ${entries.join("; ")} }`
    }
    if (node.additionalProperties && typeof node.additionalProperties === "object") {
      return `Record<string, ${toTsType(node.additionalProperties)}>`
    }
    return "Record<string, unknown>"
  }
  return "unknown"
}

const lines = [
  "/* eslint-disable */",
  "/** AUTO-GENERATED from FastAPI OpenAPI schema — do not edit by hand.",
  " *  Regenerate with: npm run api:gen",
  " */",
  "",
  "export interface components {",
  "  schemas: {",
]

for (const name of Object.keys(schemas).sort()) {
  const schema = schemas[name]
  if (schema.type === "object" && schema.properties) {
    const req = new Set(schema.required ?? [])
    lines.push(`    ${JSON.stringify(name)}: {`)
    for (const prop of Object.keys(schema.properties).sort()) {
      const opt = req.has(prop) ? "" : "?"
      lines.push(`      ${JSON.stringify(prop)}${opt}: ${toTsType(schema.properties[prop])}`)
    }
    lines.push("    }")
  } else {
    lines.push(`    ${JSON.stringify(name)}: ${toTsType(schema)}`)
  }
}

lines.push("  }")
lines.push("}")
lines.push("")

const generated = lines.join("\n")

if (checkMode) {
  let current = ""
  try {
    current = readFileSync(outPath, "utf-8")
  } catch {
    console.error("schema.generated.ts is missing. Run: npm run api:gen")
    process.exit(1)
  }
  if (current !== generated) {
    console.error("src/api/schema.generated.ts is out of date with FastAPI OpenAPI schema. Run: npm run api:gen")
    process.exit(1)
  }
  console.log("OpenAPI TypeScript schema is up to date.")
} else {
  writeFileSync(outPath, generated, "utf-8")
  console.log(`Wrote ${outPath} (${Object.keys(schemas).length} schemas).`)
}
