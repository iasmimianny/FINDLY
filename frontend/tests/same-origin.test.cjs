const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");
const requireFrontend = createRequire(path.resolve(__dirname, "../package.json"));
const ts = requireFrontend("typescript");
const { NextRequest } = requireFrontend("next/server");

function load(name) {
  const source = fs.readFileSync(path.resolve(__dirname, "../lib", name), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2017 },
  }).outputText;
  const loaded = { exports: {} };
  new Function("require", "module", "exports", compiled)(requireFrontend, loaded, loaded.exports);
  return loaded.exports;
}

const { isSameOrigin } = load("same-origin.ts");

function request(headers, url = "http://0.0.0.0:3000/api/auth/login") {
  return new NextRequest(url, { method: "POST", headers });
}

test("aceita a origem pública mesmo quando nextUrl reflete o bind interno do container", () => {
  assert.equal(
    isSameOrigin(
      request({ origin: "http://localhost:3000", host: "localhost:3000" })
    ),
    true
  );
});

test("usa X-Forwarded-Host/Proto quando o Next está atrás de proxy", () => {
  assert.equal(
    isSameOrigin(
      request({
        origin: "https://app.findly.example",
        host: "web:3000",
        "x-forwarded-host": "app.findly.example",
        "x-forwarded-proto": "https",
      })
    ),
    true
  );
});

test("rejeita origem de outro site, origem opaca ou ausente", () => {
  const base = { host: "localhost:3000" };
  assert.equal(
    isSameOrigin(request({ ...base, origin: "https://evil.example" })),
    false
  );
  assert.equal(isSameOrigin(request({ ...base, origin: "null" })), false);
  assert.equal(isSameOrigin(request(base)), false);
});

test("rejeita proto divergente do informado pelo proxy", () => {
  assert.equal(
    isSameOrigin(
      request({
        origin: "http://app.findly.example",
        host: "web:3000",
        "x-forwarded-host": "app.findly.example",
        "x-forwarded-proto": "https",
      })
    ),
    false
  );
});
