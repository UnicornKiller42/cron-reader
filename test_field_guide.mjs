/**
 * The five labels above the schedule box follow the current input.
 * Run: node --test test_field_guide.mjs
 */

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = path.dirname(fileURLToPath(import.meta.url));

function contentType(filePath) {
  if (filePath.endsWith(".html")) return "text/html; charset=utf-8";
  if (filePath.endsWith(".py")) return "text/plain; charset=utf-8";
  if (filePath.endsWith(".js") || filePath.endsWith(".mjs")) return "text/javascript; charset=utf-8";
  return "application/octet-stream";
}

function serve(dir) {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    const rel = decodeURIComponent(url.pathname);
    const filePath = path.normalize(path.join(dir, rel === "/" ? "index.html" : rel));
    if (!filePath.startsWith(dir)) {
      res.writeHead(403);
      res.end();
      return;
    }
    fs.readFile(filePath, (err, data) => {
      if (err) {
        res.writeHead(404);
        res.end("not found");
        return;
      }
      res.writeHead(200, { "Content-Type": contentType(filePath) });
      res.end(data);
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      resolve({ server, port: server.address().port });
    });
  });
}

function freePort() {
  return new Promise((resolve) => {
    const probe = http.createServer();
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

async function waitFor(url, tries = 50) {
  let last;
  for (let i = 0; i < tries; i += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return response;
    } catch (error) {
      last = error;
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw last || new Error(`nothing answered at ${url}`);
}

class Page {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 0;
    this.pending = new Map();
    this.consoleMessages = [];
    this.exceptions = [];
    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(JSON.stringify(message.error)));
        else resolve(message.result);
        return;
      }
      if (message.method === "Runtime.consoleAPICalled") {
        const text = message.params.args.map((arg) => arg.value ?? arg.description ?? "").join(" ");
        this.consoleMessages.push(`${message.params.type}: ${text}`);
      }
      if (message.method === "Runtime.exceptionThrown") {
        const details = message.params.exceptionDetails;
        const text = details.exception ? details.exception.description : details.text;
        this.exceptions.push(text);
      }
      if (message.method === "Log.entryAdded") {
        const entry = message.params.entry;
        this.consoleMessages.push(`log ${entry.level}: ${entry.text}`);
      }
    });
  }

  send(method, params = {}) {
    const id = ++this.nextId;
    const result = new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
    });
    this.ws.send(JSON.stringify({ id, method, params }));
    return result;
  }

  async open(url) {
    await this.send("Page.enable");
    await this.send("Runtime.enable");
    await this.send("Log.enable");
    await this.send("Page.addScriptToEvaluateOnNewDocument", {
      source: `
        window.__pageErrors = [];
        window.addEventListener("error", (event) => {
          window.__pageErrors.push(event.message);
        });
        window.addEventListener("unhandledrejection", (event) => {
          const reason = event.reason;
          window.__pageErrors.push(reason && reason.message ? reason.message : String(reason));
        });
      `,
    });
    await this.send("Page.navigate", { url });
    await this.waitFor(`document.readyState === "complete"`);
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (result.exceptionDetails) {
      const details = result.exceptionDetails;
      throw new Error(details.exception ? details.exception.description : details.text);
    }
    return result.result.value;
  }

  async waitFor(expression, timeoutMs = 20000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      if (await this.evaluate(`Boolean(${expression})`)) return;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error(`timed out waiting for ${expression}`);
  }

  fieldValues() {
    return this.evaluate(`[...document.querySelectorAll(".fields .fv")].map((slot) => slot.textContent)`);
  }

  async clickExample(label) {
    const clicked = await this.evaluate(`(() => {
      const button = [...document.querySelectorAll("[data-expr]")].find((item) => item.textContent === ${JSON.stringify(label)});
      if (!button) return "";
      button.click();
      return button.getAttribute("data-expr");
    })()`);
    assert.ok(clicked, `missing example button ${label}`);
    return clicked;
  }

  async replaceSchedule(text) {
    await this.evaluate(`document.querySelector("#schedule").focus()`);
    await this.send("Input.dispatchKeyEvent", {
      type: "keyDown",
      modifiers: 2,
      key: "a",
      code: "KeyA",
      windowsVirtualKeyCode: 65,
    });
    await this.send("Input.dispatchKeyEvent", {
      type: "keyUp",
      modifiers: 2,
      key: "a",
      code: "KeyA",
      windowsVirtualKeyCode: 65,
    });
    await this.send("Input.dispatchKeyEvent", {
      type: "keyDown",
      key: "Backspace",
      code: "Backspace",
      windowsVirtualKeyCode: 8,
    });
    await this.send("Input.dispatchKeyEvent", {
      type: "keyUp",
      key: "Backspace",
      code: "Backspace",
      windowsVirtualKeyCode: 8,
    });
    for (const character of text) {
      await this.send("Input.insertText", { text: character });
    }
  }
}

test("field slots follow the schedule in the box", async () => {
  const { server, port } = await serve(root);
  const debugPort = await freePort();
  const profile = fs.mkdtempSync("/tmp/cron-reader-chrome-");
  const chrome = spawn(
    "google-chrome",
    [
      "--headless=new",
      "--no-sandbox",
      "--disable-gpu",
      "--disable-dev-shm-usage",
      "--no-first-run",
      "--no-default-browser-check",
      `--remote-debugging-port=${debugPort}`,
      `--user-data-dir=${profile}`,
      "about:blank",
    ],
    { detached: true, stdio: "ignore" }
  );

  let page;
  try {
    const version = await waitFor(`http://127.0.0.1:${debugPort}/json/version`);
    const browser = await version.json();
    const browserWs = new WebSocket(browser.webSocketDebuggerUrl);
    await once(browserWs, "open");
    const target = await new Promise((resolve, reject) => {
      const id = 1;
      const onMessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.id !== id) return;
        browserWs.removeEventListener("message", onMessage);
        if (message.error) reject(new Error(JSON.stringify(message.error)));
        else resolve(message.result);
      };
      browserWs.addEventListener("message", onMessage);
      browserWs.send(JSON.stringify({ id, method: "Target.createTarget", params: { url: "about:blank" } }));
    });
    browserWs.close();

    const targets = await (await waitFor(`http://127.0.0.1:${debugPort}/json/list`)).json();
    const created = targets.find((item) => item.id === target.targetId);
    assert.ok(created, "browser did not open a page");
    const ws = new WebSocket(created.webSocketDebuggerUrl);
    await once(ws, "open");
    page = new Page(ws);
    await page.open(`http://127.0.0.1:${port}/`);

    assert.deepEqual(await page.fieldValues(), ["*/15", "9-17", "*", "*", "1-5"]);
    assert.equal(await page.evaluate(`document.querySelector("#schedule").value`), "*/15 9-17 * * 1-5");

    await page.clickExample("Every weekday at 9:00");
    assert.deepEqual(await page.fieldValues(), ["0", "9", "*", "*", "1-5"]);

    await page.replaceSchedule("15 4");
    assert.deepEqual(await page.fieldValues(), ["15", "4", "-", "-", "-"]);

    await page.replaceSchedule("15 4 1 JUN 0");
    assert.deepEqual(await page.fieldValues(), ["15", "4", "1", "JUN", "0"]);

    await page.replaceSchedule("");
    assert.deepEqual(await page.fieldValues(), ["-", "-", "-", "-", "-"]);

    await page.waitFor(
      `document.querySelector("#loading").hidden || document.querySelector("#loading").classList.contains("error")`,
      45000
    );
    await page.replaceSchedule("15 4 1 JUN 0");
    assert.deepEqual(await page.fieldValues(), ["15", "4", "1", "JUN", "0"]);
    await page.waitFor(
      `document.querySelector("#error").hidden && document.querySelector("#summary").textContent.length > 0`
    );

    const pageErrors = await page.evaluate(`window.__pageErrors`);
    assert.deepEqual(page.exceptions, [], `script exceptions: ${page.exceptions.join("\n")}`);
    assert.deepEqual(pageErrors, [], `page errors: ${pageErrors.join("\n")}`);
    const serious = page.consoleMessages.filter((line) => /^(error|assert):/.test(line) || line.startsWith("log error:"));
    assert.deepEqual(serious, [], `console errors: ${serious.join("\n")}`);
  } finally {
    if (page) page.ws.close();
    server.close();
    try {
      process.kill(-chrome.pid, "SIGKILL");
    } catch (ignore) {
      chrome.kill("SIGKILL");
    }
    fs.rmSync(profile, { recursive: true, force: true });
  }
});
