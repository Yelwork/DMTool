#!/usr/bin/env node
/**
 * Two-player smoke test for GitHub-equivalent hw-player (local main checkout).
 * Uses Chrome DevTools Protocol.
 */
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';

const BASE = process.env.HW_BASE || 'http://127.0.0.1:8780';
const ART = '/opt/cursor/artifacts';
const PORT = 9333;
const report = { steps: [], bugs: [], pass: true };

mkdirSync(ART, { recursive: true });

function log(step, ok, detail) {
  report.steps.push({ step, ok, detail });
  if (!ok) report.pass = false;
  console.log(`${ok ? 'PASS' : 'FAIL'} · ${step}: ${detail}`);
}

async function getJson(url) {
  const res = await fetch(url);
  return res.json();
}

function cdp(wsUrl) {
  let id = 0;
  const pending = new Map();
  const events = new Map();
  const ws = new WebSocket(wsUrl);
  const ready = new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve);
    ws.addEventListener('error', reject);
  });
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    } else if (msg.method) {
      const set = events.get(msg.method);
      if (set) set.forEach((fn) => fn(msg.params));
    }
  });
  async function send(method, params = {}) {
    await ready;
    const mid = ++id;
    return new Promise((resolve, reject) => {
      pending.set(mid, { resolve, reject });
      ws.send(JSON.stringify({ id: mid, method, params }));
    });
  }
  function on(method, fn) {
    if (!events.has(method)) events.set(method, new Set());
    events.get(method).add(fn);
  }
  return { send, on, ws, ready };
}

async function evalExpr(client, expression, awaitPromise = true) {
  const r = await client.send('Runtime.evaluate', {
    expression,
    awaitPromise,
    returnByValue: true,
  });
  if (r.exceptionDetails) {
    throw new Error(r.exceptionDetails.text || JSON.stringify(r.exceptionDetails));
  }
  return r.result?.value;
}

async function screenshot(client, name) {
  const { data } = await client.send('Page.captureScreenshot', { format: 'png' });
  const path = `${ART}/${name}.png`;
  writeFileSync(path, Buffer.from(data, 'base64'));
  return path;
}

async function waitFor(client, expression, timeoutMs = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const v = await evalExpr(client, expression, false);
      if (v) return v;
    } catch (_) {}
    await sleep(300);
  }
  throw new Error('timeout waiting for: ' + expression);
}

async function main() {
  const chrome = spawn(
    'google-chrome',
    [
      `--remote-debugging-port=${PORT}`,
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--window-size=430,900',
      '--user-data-dir=/tmp/hw-cdp-profile-a',
      'about:blank',
    ],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );
  await sleep(1200);

  let version;
  for (let i = 0; i < 20; i++) {
    try {
      version = await getJson(`http://127.0.0.1:${PORT}/json/version`);
      break;
    } catch (_) {
      await sleep(250);
    }
  }
  if (!version?.webSocketDebuggerUrl) {
    throw new Error('Chrome CDP not ready');
  }

  // Browser-level connection to create two targets
  const browser = cdp(version.webSocketDebuggerUrl);
  await browser.ready;

  async function openPage(url) {
    const { targetId } = await browser.send('Target.createTarget', { url });
    await sleep(400);
    const { webSocketDebuggerUrl } = await browser.send('Target.attachToTarget', {
      targetId,
      flatten: true,
    }).then(async () => {
      // flattened sessions use same ws with sessionId — simpler: list pages
      const pages = await getJson(`http://127.0.0.1:${PORT}/json/list`);
      const page = pages.find((p) => p.id === targetId) || pages.find((p) => p.url.includes('hw-player'));
      return page;
    });
    // Prefer list lookup
    const pages = await getJson(`http://127.0.0.1:${PORT}/json/list`);
    const page = pages.find((p) => p.id === targetId) || pages[0];
    const client = cdp(page.webSocketDebuggerUrl);
    await client.ready;
    await client.send('Page.enable');
    await client.send('Runtime.enable');
    await client.send('Page.navigate', { url });
    await sleep(1500);
    return client;
  }

  // Simpler: use two separate Chrome instances with DIFFERENT user-data-dirs
  // so we can observe if local mode fails across profiles (expected),
  // AND also test two tabs in ONE profile for local multiplayer.
  chrome.kill();
  await sleep(500);

  // ---- Same-profile two tabs (local-rtdb shared) ----
  const chrome1 = spawn(
    'google-chrome',
    [
      `--remote-debugging-port=${PORT}`,
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--window-size=430,900',
      '--user-data-dir=/tmp/hw-cdp-shared',
      `${BASE}/hw-player.html`,
    ],
    { stdio: ['ignore', 'ignore', 'ignore'] },
  );
  await sleep(1500);

  let pages = [];
  for (let i = 0; i < 30; i++) {
    try {
      pages = await getJson(`http://127.0.0.1:${PORT}/json/list`);
      if (pages.some((p) => p.type === 'page' && p.webSocketDebuggerUrl)) break;
    } catch (_) {}
    await sleep(200);
  }
  const pageAInfo = pages.find((p) => p.type === 'page');
  const clientA = cdp(pageAInfo.webSocketDebuggerUrl);
  await clientA.ready;
  await clientA.send('Page.enable');
  await clientA.send('Runtime.enable');

  // Wait asset/auth
  try {
    await waitFor(
      clientA,
      `(() => {
        const t = document.getElementById('asset-status')?.textContent || '';
        return t.includes('詞庫就緒') || t.includes('本機房') || t.includes('Embedding') || t.includes('已登入') || t.includes('雲端');
      })()`,
      45000,
    );
    const statusA = await evalExpr(clientA, `document.getElementById('asset-status')?.textContent`, false);
    const fbA = await evalExpr(clientA, `document.getElementById('fb-status')?.textContent`, false);
    log('A auth/assets', !String(statusA).includes('初始化失敗'), `asset=${statusA} | fb=${fbA}`);
    if (String(statusA).includes('configuration-not-found') && !String(statusA).includes('本機')) {
      report.bugs.push({ severity: 'high', bug: 'Firebase auth error without local fallback' });
    }
  } catch (e) {
    const statusA = await evalExpr(clientA, `document.getElementById('asset-status')?.textContent`, false).catch(() => '');
    log('A auth/assets', false, String(e.message) + ' | ' + statusA);
    report.bugs.push({ severity: 'high', bug: 'Player A failed to become ready: ' + e.message });
  }
  await screenshot(clientA, 'hw-gh-playerA-boot');

  // New room + join A
  await evalExpr(
    clientA,
    `(() => { document.getElementById('btn-new-room')?.click(); return document.getElementById('room-code')?.value; })()`,
    false,
  );
  await sleep(200);
  let roomCode = await evalExpr(clientA, `document.getElementById('room-code')?.value`, false);
  if (!roomCode) {
    roomCode = 'TEST' + Math.floor(Math.random() * 900 + 100);
    await evalExpr(
      clientA,
      `(() => { const el=document.getElementById('room-code'); el.value='${roomCode}'; el.dispatchEvent(new Event('input',{bubbles:true})); return el.value; })()`,
      false,
    );
  }
  report.roomCode = roomCode;
  await evalExpr(
    clientA,
    `(() => {
      const el=document.getElementById('player-name');
      el.value='測試甲';
      el.dispatchEvent(new Event('input',{bubbles:true}));
      document.getElementById('btn-join')?.click();
      return true;
    })()`,
    false,
  );
  await sleep(1500);
  try {
    await waitFor(
      clientA,
      `!document.getElementById('game-panel')?.classList.contains('hidden')`,
      10000,
    );
    const hostBadge = await evalExpr(
      clientA,
      `!document.getElementById('host-badge')?.classList.contains('hidden')`,
      false,
    );
    log('A join lobby', true, `room=${roomCode} hostBadge=${hostBadge}`);
  } catch (e) {
    const alertish = await evalExpr(
      clientA,
      `document.getElementById('asset-status')?.textContent + ' | ' + document.getElementById('fb-status')?.textContent`,
      false,
    ).catch(() => '');
    log('A join lobby', false, e.message + ' ' + alertish);
    report.bugs.push({ severity: 'high', bug: 'Host could not join lobby' });
  }
  await screenshot(clientA, 'hw-gh-playerA-lobby');

  // Open tab B in same browser
  const { targetId: targetB } = await (async () => {
    // connect browser websocket
    const ver = await getJson(`http://127.0.0.1:${PORT}/json/version`);
    const b = cdp(ver.webSocketDebuggerUrl);
    await b.ready;
    return b.send('Target.createTarget', { url: `${BASE}/hw-player.html` });
  })();
  await sleep(2000);
  pages = await getJson(`http://127.0.0.1:${PORT}/json/list`);
  const pageBInfo = pages.find((p) => p.id === targetB) || pages.find((p) => p.url.includes('hw-player') && p.id !== pageAInfo.id);
  if (!pageBInfo?.webSocketDebuggerUrl) {
    log('B open tab', false, 'no second page target');
    report.bugs.push({ severity: 'high', bug: 'Could not open second player tab' });
  } else {
    const clientB = cdp(pageBInfo.webSocketDebuggerUrl);
    await clientB.ready;
    await clientB.send('Page.enable');
    await clientB.send('Runtime.enable');
    try {
      await waitFor(
        clientB,
        `(() => {
          const t = document.getElementById('asset-status')?.textContent || '';
          return t.includes('詞庫') || t.includes('本機') || t.includes('Embedding') || t.includes('雲端');
        })()`,
        45000,
      );
      const statusB = await evalExpr(clientB, `document.getElementById('asset-status')?.textContent`, false);
      log('B auth/assets', !String(statusB).includes('初始化失敗'), String(statusB));
    } catch (e) {
      log('B auth/assets', false, e.message);
    }

    await evalExpr(
      clientB,
      `(() => {
        const rc=document.getElementById('room-code');
        rc.value='${roomCode}';
        rc.dispatchEvent(new Event('input',{bubbles:true}));
        const el=document.getElementById('player-name');
        el.value='測試乙';
        el.dispatchEvent(new Event('input',{bubbles:true}));
        document.getElementById('btn-join')?.click();
        return true;
      })()`,
      false,
    );
    await sleep(2000);
    try {
      await waitFor(
        clientB,
        `!document.getElementById('game-panel')?.classList.contains('hidden')`,
        10000,
      );
      const board = await evalExpr(
        clientB,
        `document.getElementById('scoreboard')?.innerText || ''`,
        false,
      );
      const both = String(board).includes('測試甲') && String(board).includes('測試乙');
      log('B join sees both', both, `scoreboard=${JSON.stringify(board).slice(0, 200)}`);
      if (!both) report.bugs.push({ severity: 'high', bug: 'Second player joined but scoreboard missing both names' });
    } catch (e) {
      log('B join lobby', false, e.message);
      report.bugs.push({ severity: 'high', bug: 'Player B could not join lobby' });
    }
    await screenshot(clientB, 'hw-gh-playerB-lobby');

    // Refresh A scoreboard
    await sleep(500);
    const boardA = await evalExpr(clientA, `document.getElementById('scoreboard')?.innerText || ''`, false);
    const bothA = String(boardA).includes('測試甲') && String(boardA).includes('測試乙');
    log('A sees both after B join', bothA, `scoreboard=${JSON.stringify(boardA).slice(0, 200)}`);
    if (!bothA) report.bugs.push({ severity: 'medium', bug: 'Host scoreboard did not update with player B' });

    // Start game
    const startVisible = await evalExpr(
      clientA,
      `!document.getElementById('host-actions')?.classList.contains('hidden')`,
      false,
    );
    if (startVisible) {
      await evalExpr(clientA, `document.getElementById('btn-start')?.click()`, false);
      await sleep(2500);
      try {
        await waitFor(
          clientA,
          `!document.getElementById('pick-box')?.classList.contains('hidden') || (document.getElementById('view-phase')?.textContent||'').includes('選')`,
          15000,
        );
        const phase = await evalExpr(clientA, `document.getElementById('view-phase')?.textContent`, false);
        const picks = await evalExpr(
          clientA,
          `document.querySelectorAll('#pick-list .hw-pick, #pick-box button').length`,
          false,
        );
        log('Start → pick_word', true, `phase=${phase} pickButtons=${picks}`);
        await screenshot(clientA, 'hw-gh-pick-word');

        // Pick first available word on A and B
        await evalExpr(
          clientA,
          `(() => { const b=document.querySelector('#pick-list .hw-pick, #pick-box button.hw-pick, #pick-box button'); if(b) b.click(); return b?.textContent||b?.dataset?.w||null; })()`,
          false,
        );
        await sleep(800);
        await evalExpr(
          clientB,
          `(() => { const b=document.querySelector('#pick-list .hw-pick, #pick-box button.hw-pick, #pick-box button'); if(b) b.click(); return b?.textContent||b?.dataset?.w||null; })()`,
          false,
        );
        await sleep(4000);
        const phase2 = await evalExpr(clientA, `document.getElementById('view-phase')?.textContent`, false);
        log('After both pick', true, `phase=${phase2}`);

        // If hinting, try submit
        const canHint = await evalExpr(
          clientA,
          `!document.getElementById('hint-box')?.classList.contains('hidden') && !document.getElementById('btn-hint')?.disabled`,
          false,
        );
        const canHintB = await evalExpr(
          clientB,
          `!document.getElementById('hint-box')?.classList.contains('hidden')`,
          false,
        );
        const hinter = canHint ? clientA : canHintB ? clientB : null;
        const hinterName = canHint ? 'A' : canHintB ? 'B' : null;
        if (hinter) {
          // dismiss dialogs
          hinter.on('Page.javascriptDialogOpening', async (p) => {
            report.bugs.push({ severity: 'medium', bug: `Alert during hint: ${p.message}` });
            await hinter.send('Page.handleJavaScriptDialog', { accept: true });
          });
          await hinter.send('Page.enable');
          await evalExpr(
            hinter,
            `(() => {
              const el=document.getElementById('hint-input');
              el.value='將軍';
              el.dispatchEvent(new Event('input',{bubbles:true}));
              document.getElementById('btn-hint')?.click();
              return true;
            })()`,
            false,
          );
          await sleep(8000);
          const hintMeta = await evalExpr(hinter, `document.getElementById('hint-meta')?.textContent`, false);
          const hintList = await evalExpr(hinter, `document.getElementById('hint-list')?.innerText`, false);
          const hintStatus = await evalExpr(hinter, `document.getElementById('hint-status')?.textContent`, false);
          const rejected = String(hintList || '').includes('詞庫內普通名詞');
          const progressed = /[1-9]/.test(String(hintMeta || '')) || /%/.test(String(hintList || ''));
          log(
            `Hint submit (${hinterName})`,
            !rejected,
            `meta=${hintMeta} status=${hintStatus} list=${JSON.stringify(hintList).slice(0, 180)} progressed=${progressed}`,
          );
          if (rejected) report.bugs.push({ severity: 'high', bug: 'Hint 將軍 rejected as not-in-lexicon (old validation)' });
          await screenshot(hinter, 'hw-gh-hint-submit');
        } else {
          log('Hint phase', false, 'neither player in hint UI yet');
          report.bugs.push({ severity: 'medium', bug: 'Did not reach hinting UI after picks' });
        }
      } catch (e) {
        log('Start → pick_word', false, e.message);
        report.bugs.push({ severity: 'high', bug: 'Start game did not reach pick_word: ' + e.message });
        await screenshot(clientA, 'hw-gh-start-fail');
      }
    } else {
      log('Start button', false, 'host-actions hidden');
      report.bugs.push({ severity: 'high', bug: 'Start game button not visible for host' });
    }
  }

  writeFileSync(`${ART}/hw-gh-two-player-report.json`, JSON.stringify(report, null, 2));
  console.log('\nSUMMARY', report.pass ? 'PASS' : 'FAIL', 'bugs=', report.bugs.length);
  console.log(JSON.stringify(report, null, 2));
  chrome1.kill();
  process.exit(report.pass ? 0 : 1);
}

main().catch((e) => {
  console.error(e);
  writeFileSync(`${ART}/hw-gh-two-player-report.json`, JSON.stringify({ pass: false, error: String(e), steps: report.steps, bugs: report.bugs }, null, 2));
  process.exit(1);
});
