import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { mkdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';

const PUBLIC_PATHS = [
  '/',
  '/search/',
  '/search/?blood_group=B%2B&compatible=on',
  '/requests/',
  '/register/',
  '/login/',
  '/password-reset/',
  '/help/',
  '/terms/',
  '/privacy/',
];

const MEMBER_PATHS = [
  '/',
  '/search/?blood_group=B%2B&compatible=on',
  '/requests/',
  '/requests/new/',
  '/dashboard/',
  '/account/',
  '/password_change/',
  '/account/delete/',
];

const DEFAULT_WIDTHS = ['320', '390', '768'];
const DEFAULT_BASE = 'http://127.0.0.1:8000';
const CDP_TIMEOUT = 20_000;
let temporaryProfile;

class UsageError extends Error {}

function parseWidth(value) {
  const match = /^(\d+)(?:x(\d+))?$/i.exec(value);
  if (!match) throw new UsageError(`Invalid width "${value}"; use a number or WIDTHxHEIGHT.`);

  const width = Number(match[1]);
  const height = match[2] ? Number(match[2]) : 900;
  if (width < 1 || height < 1) throw new UsageError(`Invalid width "${value}"; dimensions must be positive.`);

  return { width, height, label: value.toLowerCase() };
}

function normalizePath(value) {
  const path = value.trim();
  if (/^[a-z]:[\\/]/i.test(path)) {
    throw new UsageError(
      `Path "${path}" looks like a Git Bash rewritten absolute path. Pass a URL path such as /help/ from PowerShell or quote it in Git Bash.`,
    );
  }
  return path.startsWith('/') ? path : `/${path}`;
}

function parseArguments(args) {
  const options = {
    base: DEFAULT_BASE,
    widths: DEFAULT_WIDTHS.map(parseWidth),
    paths: null,
    login: null,
    shot: null,
    out: '.',
  };

  for (let index = 0; index < args.length; index += 1) {
    const option = args[index];
    const value = args[index + 1];
    if (option === '--help') {
      options.help = true;
      continue;
    }
    if (!value || value.startsWith('--')) throw new UsageError(`Missing value for ${option}.`);

    if (option === '--base') {
      options.base = value;
    } else if (option === '--widths') {
      options.widths = value.split(',').map((item) => parseWidth(item.trim()));
    } else if (option === '--paths') {
      options.paths = value.split(',').map(normalizePath);
    } else if (option === '--login') {
      const separator = value.indexOf(':');
      if (separator < 1 || separator === value.length - 1) {
        throw new UsageError('Use --login uap:password.');
      }
      options.login = { uapId: value.slice(0, separator), password: value.slice(separator + 1) };
    } else if (option === '--shot') {
      const separator = value.lastIndexOf('@');
      if (separator < 1 || separator === value.length - 1) {
        throw new UsageError('Use --shot path@size.');
      }
      options.shot = {
        path: normalizePath(value.slice(0, separator)),
        width: parseWidth(value.slice(separator + 1)),
      };
    } else if (option === '--out') {
      options.out = value;
    } else {
      throw new UsageError(`Unknown option "${option}". Use --help for usage.`);
    }
    index += 1;
  }

  if (options.help) return options;
  if (options.widths.length === 0 || options.paths?.length === 0) {
    throw new UsageError('At least one width and page path are required.');
  }

  try {
    const base = new URL(options.base);
    if (!['http:', 'https:'].includes(base.protocol)) throw new Error('Unsupported protocol');
    options.base = base.href.endsWith('/') ? base.href : `${base.href}/`;
  } catch {
    throw new UsageError(`Invalid --base URL "${options.base}".`);
  }

  return options;
}

function showHelp() {
  process.stdout.write(
    'Usage: node scripts/mobile_check.mjs [--base URL] [--widths 320,390,844x390] [--paths /,/search/] [--login uap:password] [--shot path@size] [--out dir]\n',
  );
}

function browserCandidates() {
  const candidates = [];
  if (process.env.CHROME?.trim()) candidates.push(process.env.CHROME.trim().replace(/^['"]|['"]$/g, ''));

  const windowsCandidates = [
    process.env.ProgramFiles && join(process.env.ProgramFiles, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    process.env['ProgramFiles(x86)'] && join(process.env['ProgramFiles(x86)'], 'Google', 'Chrome', 'Application', 'chrome.exe'),
    process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    process.env.ProgramFiles && join(process.env.ProgramFiles, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    process.env['ProgramFiles(x86)'] && join(process.env['ProgramFiles(x86)'], 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
    process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
  ];
  const otherCandidates = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/snap/bin/chromium',
    '/usr/bin/microsoft-edge',
  ];

  for (const candidate of [...windowsCandidates, ...otherCandidates]) {
    if (candidate) candidates.push(candidate);
  }
  return [...new Set(candidates)];
}

function launchBrowser(binary, userDataDir) {
  const args = [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${userDataDir}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-background-networking',
    '--disable-extensions',
    '--disable-gpu',
    '--no-sandbox',
    'about:blank',
  ];
  const child = spawn(binary, args, { stdio: ['ignore', 'ignore', 'pipe'] });

  const listening = new Promise((resolveListening, rejectListening) => {
    let stderr = '';
    const timer = setTimeout(() => rejectListening(new Error('Timed out waiting for Chrome DevTools.')), CDP_TIMEOUT);
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => {
      stderr += chunk;
      const match = /DevTools listening on (ws:\/\/[^\s]+)/.exec(stderr);
      if (match) {
        clearTimeout(timer);
        resolveListening(match[1]);
      }
    });
    child.once('error', (error) => {
      clearTimeout(timer);
      rejectListening(error);
    });
    child.once('exit', (code) => {
      clearTimeout(timer);
      rejectListening(new Error(`Browser exited before DevTools started (code ${code ?? 'unknown'}).`));
    });
  });

  return listening.then((webSocketUrl) => ({ child, webSocketUrl })).catch((error) => {
    child.kill();
    throw new Error(`${basename(binary)}: ${error.message}`);
  });
}

async function startBrowser(userDataDir) {
  const candidates = browserCandidates();
  const available = candidates.filter((candidate) => existsSync(candidate));
  if (available.length === 0) {
    throw new Error('Chrome or Edge was not found. Set CHROME to its executable path.');
  }

  const errors = [];
  for (const candidate of available) {
    try {
      return await launchBrowser(candidate, userDataDir);
    } catch (error) {
      errors.push(error.message);
    }
  }
  throw new Error(`Could not start Chrome or Edge: ${errors.join('; ')}`);
}

class CdpConnection {
  constructor(webSocket) {
    this.webSocket = webSocket;
    this.nextId = 0;
    this.pending = new Map();
    this.listeners = new Map();
    webSocket.addEventListener('message', (event) => this.receive(event.data));
    webSocket.addEventListener('close', () => this.rejectPending(new Error('Chrome DevTools connection closed.')));
    webSocket.addEventListener('error', () => this.rejectPending(new Error('Chrome DevTools connection failed.')));
  }

  receive(data) {
    let message;
    try {
      message = JSON.parse(data.toString());
    } catch {
      return;
    }

    if (message.id !== undefined) {
      const request = this.pending.get(message.id);
      if (!request) return;
      clearTimeout(request.timer);
      this.pending.delete(message.id);
      if (message.error) request.reject(new Error(message.error.message));
      else request.resolve(message.result ?? {});
      return;
    }

    const listeners = this.listeners.get(`${message.sessionId ?? ''}:${message.method}`);
    if (listeners) {
      for (const listener of [...listeners]) listener(message.params ?? {});
    }
  }

  send(method, params = {}, sessionId) {
    const id = ++this.nextId;
    const message = { id, method, params };
    if (sessionId) message.sessionId = sessionId;

    return new Promise((resolveSend, rejectSend) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        rejectSend(new Error(`Timed out waiting for ${method}.`));
      }, CDP_TIMEOUT);
      this.pending.set(id, { resolve: resolveSend, reject: rejectSend, timer });
      try {
        this.webSocket.send(JSON.stringify(message));
      } catch (error) {
        clearTimeout(timer);
        this.pending.delete(id);
        rejectSend(error);
      }
    });
  }

  on(method, sessionId, callback) {
    const key = `${sessionId ?? ''}:${method}`;
    if (!this.listeners.has(key)) this.listeners.set(key, new Set());
    const callbacks = this.listeners.get(key);
    callbacks.add(callback);
    return () => {
      callbacks.delete(callback);
      if (callbacks.size === 0) this.listeners.delete(key);
    };
  }

  waitForEvent(method, sessionId, timeout = CDP_TIMEOUT) {
    return new Promise((resolveEvent, rejectEvent) => {
      const timer = setTimeout(() => {
        stopListening();
        rejectEvent(new Error(`Timed out waiting for ${method}.`));
      }, timeout);
      const stopListening = this.on(method, sessionId, (params) => {
        clearTimeout(timer);
        stopListening();
        resolveEvent(params);
      });
    });
  }

  rejectPending(error) {
    for (const [id, request] of this.pending) {
      clearTimeout(request.timer);
      request.reject(error);
      this.pending.delete(id);
    }
  }
}

async function connectToBrowser(webSocketUrl) {
  if (typeof WebSocket !== 'function') throw new Error('This Node version does not provide the built-in WebSocket API. Use Node 22 or newer.');
  const webSocket = new WebSocket(webSocketUrl);
  await new Promise((resolveOpen, rejectOpen) => {
    webSocket.addEventListener('open', resolveOpen, { once: true });
    webSocket.addEventListener('error', () => rejectOpen(new Error('Could not connect to Chrome DevTools.')), { once: true });
  });
  return new CdpConnection(webSocket);
}

function auditPage() {
  const failures = [];
  const addFailure = (check, element, detail) => failures.push({ check, element, detail });
  const visible = (element) => {
    if (!element || !element.getClientRects().length) return false;
    const style = getComputedStyle(element);
    return style.display !== 'none' && style.visibility !== 'hidden' && Number(style.opacity) !== 0;
  };
  const cleanText = (value) => String(value ?? '').replace(/\s+/g, ' ').trim().replace(/\d/g, '#').slice(0, 16);
  const describe = (element, text = '') => {
    const className = element?.classList?.length ? `.${element.classList[0]}` : '';
    const source = text || element?.innerText || element?.getAttribute?.('aria-label') || element?.getAttribute?.('name') || '';
    return `${element?.tagName?.toLowerCase() ?? 'document'}${className} "${cleanText(source)}"`;
  };
  const textNodes = [];
  if (document.body) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const text = node.nodeValue?.trim();
      const element = node.parentElement;
      if (!text || !element || !visible(element) || element.closest('.visually-hidden, .skip-link')) continue;
      textNodes.push({ element, text });
    }
  }

  const navigation = performance.getEntriesByType('navigation')[0];
  const status = Number(navigation?.responseStatus ?? 0);
  if (status !== 200) addFailure('http', 'document "page"', `status ${status || 'unknown'}`);

  const viewportWidth = document.documentElement.clientWidth || innerWidth;
  const scrollWidth = document.documentElement.scrollWidth;
  if (scrollWidth > innerWidth) {
    const overflowing = [...document.querySelectorAll('body *')].filter((element) => {
      if (!visible(element)) return false;
      const rectangle = element.getBoundingClientRect();
      return rectangle.right > viewportWidth + 1 && rectangle.width > 0;
    });
    const set = new Set(overflowing);
    const innermost = overflowing.filter((element) =>
      ![...element.querySelectorAll('*')].some((descendant) => set.has(descendant)),
    );
    if (innermost.length) {
      for (const element of innermost) {
        const right = Math.round(element.getBoundingClientRect().right);
        addFailure('overflow', describe(element), `right edge ${right}px exceeds ${viewportWidth}px`);
      }
    } else {
      addFailure('overflow', 'html "page"', `scrollWidth ${scrollWidth}px exceeds ${innerWidth}px`);
    }
  }

  const targetSelector = 'a[href], button, input, select, textarea, summary, [role="button"]';
  for (const element of document.querySelectorAll(targetSelector)) {
    if (element.tagName === 'INPUT' && element.type === 'hidden') continue;
    let measured = element;
    if (element.tagName === 'INPUT' && ['radio', 'checkbox'].includes(element.type)) {
      measured = element.labels?.[0] ?? element;
    }
    if (measured === element && !visible(element)) continue;
    if (!visible(measured)) continue;
    if (element.matches('a[href]') && getComputedStyle(element).display === 'inline') {
      const parent = element.parentElement;
      if (parent && ['P', 'LI', 'DD', 'TD', 'SPAN'].includes(parent.tagName)
        && parent.textContent.trim().length > element.textContent.trim().length) continue;
    }
    const rectangle = measured.getBoundingClientRect();
    const undersized = [];
    if (rectangle.width < 44) undersized.push(`width ${Math.round(rectangle.width)}px`);
    if (rectangle.height < 44) undersized.push(`height ${Math.round(rectangle.height)}px`);
    if (undersized.length) {
      const text = measured.innerText || measured.getAttribute('aria-label') || measured.getAttribute('name') || '';
      addFailure('target', describe(measured, text), `${undersized.join(', ')} (needs 44px)`);
    }
  }

  const smallTextSeen = new Set();
  for (const { element, text } of textNodes) {
    const size = Number.parseFloat(getComputedStyle(element).fontSize);
    if (size < 14) {
      const description = describe(element, element.innerText || text);
      if (!smallTextSeen.has(description)) {
        smallTextSeen.add(description);
        addFailure('small-text', description, `${size.toFixed(1)}px (needs 14px)`);
      }
    }
  }

  const parseColor = (value) => {
    const match = /^rgba?\(([^)]+)\)$/.exec(value.trim());
    if (!match) return null;
    const values = match[1].split(/[,/\s]+/).filter(Boolean).map(Number);
    if (values.length < 3 || values.slice(0, 3).some((channel) => Number.isNaN(channel))) return null;
    return [...values.slice(0, 3), values[3] ?? 1];
  };
  const luminance = (color) => {
    const channel = (value) => {
      const normalized = value / 255;
      return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(color[0]) + 0.7152 * channel(color[1]) + 0.0722 * channel(color[2]);
  };
  const contrastRatio = (first, second) => {
    const lighter = Math.max(luminance(first), luminance(second));
    const darker = Math.min(luminance(first), luminance(second));
    return (lighter + 0.05) / (darker + 0.05);
  };
  const backgroundFor = (element) => {
    for (let ancestor = element; ancestor; ancestor = ancestor.parentElement) {
      const style = getComputedStyle(ancestor);
      if (style.backgroundImage !== 'none') return null;
      const color = parseColor(style.backgroundColor);
      if (color && color[3] >= 0.99) return color;
    }
    return [255, 255, 255, 1];
  };
  for (const { element, text } of textNodes) {
    const style = getComputedStyle(element);
    const foreground = parseColor(style.color);
    const background = backgroundFor(element);
    if (!foreground || !background) continue;
    const visibleForeground = foreground.slice(0, 3).map((channel, index) => channel * foreground[3] + background[index] * (1 - foreground[3]));
    const ratio = contrastRatio(visibleForeground, background);
    const size = Number.parseFloat(style.fontSize);
    const weight = Number.parseInt(style.fontWeight, 10) || (style.fontWeight === 'bold' ? 700 : 400);
    const largeText = size >= 24 || (size >= 18.66 && weight >= 700);
    const minimum = largeText ? 3 : 4.5;
    if (ratio + 0.005 < minimum) {
      addFailure('contrast', describe(element, element.innerText || text), `${ratio.toFixed(2)}:1 (needs ${minimum}:1)`);
    }
  }

  const headings = [...document.querySelectorAll('h1, h2, h3, h4, h5, h6')].filter(visible);
  if (headings.filter((heading) => heading.tagName === 'H1').length !== 1) {
    addFailure('headings', 'document "headings"', `${headings.filter((heading) => heading.tagName === 'H1').length} visible h1 elements (needs exactly 1)`);
  }
  for (let index = 1; index < headings.length; index += 1) {
    const previous = Number(headings[index - 1].tagName.slice(1));
    const current = Number(headings[index].tagName.slice(1));
    if (current > previous + 1) {
      addFailure('headings', describe(headings[index]), `skips from h${previous} to h${current}`);
    }
  }

  for (const field of document.querySelectorAll('input, select, textarea')) {
    if (field.tagName === 'INPUT' && ['hidden', 'button', 'submit', 'reset', 'image'].includes(field.type)) continue;
    if (!field.labels?.length && !field.hasAttribute('aria-label') && !field.hasAttribute('aria-labelledby')) {
      addFailure('label', describe(field, field.getAttribute('name') || field.type), 'has no label, aria-label or aria-labelledby');
    }
  }

  const viewport = document.querySelector('meta[name="viewport"]');
  if (!viewport) {
    addFailure('viewport', 'meta "viewport"', 'missing viewport meta');
  } else {
    const content = viewport.getAttribute('content') ?? '';
    if (/user-scalable\s*=\s*no|max(?:imum)?-scale\s*=\s*1(?:\.0+)?/i.test(content)) {
      addFailure('viewport', describe(viewport, content), 'disables pinch zoom');
    }
  }

  return failures;
}

async function navigate(cdp, sessionId, url) {
  const loaded = cdp.waitForEvent('Page.loadEventFired', sessionId);
  const response = await cdp.send('Page.navigate', { url }, sessionId);
  if (response.errorText) throw new Error(`Navigation failed for ${url}: ${response.errorText}`);
  await loaded;
}

async function setViewport(cdp, sessionId, size) {
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: size.width,
    height: size.height,
    deviceScaleFactor: 1,
    mobile: Math.min(size.width, size.height) < 700,
    screenOrientation: {
      type: size.width > size.height ? 'landscapePrimary' : 'portraitPrimary',
      angle: size.width > size.height ? 90 : 0,
    },
  }, sessionId);
  await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 }, sessionId);
  await cdp.send('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-motion', value: 'reduce' }],
  }, sessionId);
}

async function evaluate(cdp, sessionId, expression) {
  const response = await cdp.send('Runtime.evaluate', {
    expression,
    awaitPromise: true,
    returnByValue: true,
  }, sessionId);
  if (response.exceptionDetails) {
    throw new Error(response.exceptionDetails.text || 'Page evaluation failed.');
  }
  return response.result?.value;
}

async function auditCurrentPage(cdp, sessionId) {
  return evaluate(cdp, sessionId, `(${auditPage.toString()})()`);
}

async function logIn(cdp, sessionId, credentials, base) {
  await navigate(cdp, sessionId, new URL('/login/', base).href);
  const nextLoad = cdp.waitForEvent('Page.loadEventFired', sessionId);
  const submitted = await evaluate(cdp, sessionId, `(() => {
    const form = document.querySelector('form');
    if (!form) return { error: 'The login form was not found.' };
    const user = form.querySelector('input[name="uap_id"], input[name="username"], input[autocomplete="username"]');
    const password = form.querySelector('input[type="password"]');
    if (!user || !password) return { error: 'The UAP ID or password field was not found.' };
    const setValue = (field, value) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(field, value);
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    };
    setValue(user, ${JSON.stringify(credentials.uapId)});
    setValue(password, ${JSON.stringify(credentials.password)});
    form.requestSubmit();
    return { submitted: true };
  })()`);

  if (submitted?.error) throw new Error(submitted.error);
  await nextLoad;
  const currentPath = await evaluate(cdp, sessionId, 'window.location.pathname');
  if (currentPath === '/login/') throw new Error('Login failed; check the credentials and demo data.');
}

async function captureShot(cdp, sessionId, options) {
  await setViewport(cdp, sessionId, options.shot.width);
  const url = new URL(options.shot.path, options.base);
  await navigate(cdp, sessionId, url.href);
  const screenshot = await cdp.send('Page.captureScreenshot', {
    format: 'png',
    fromSurface: true,
    captureBeyondViewport: false,
  }, sessionId);
  const route = `${url.pathname}${url.search}`.replace(/^\/+|\/+$/g, '');
  const filename = `${route.replace(/[^a-zA-Z0-9._-]+/g, '-') || 'home'}-${options.shot.width.label}.png`;
  const outputDirectory = resolve(options.out);
  await mkdir(outputDirectory, { recursive: true });
  const outputPath = join(outputDirectory, filename);
  await writeFile(outputPath, Buffer.from(screenshot.data, 'base64'));
  process.stderr.write(`Screenshot saved: ${outputPath}\n`);
}

function formatFailures(runs) {
  const grouped = new Map();
  for (const run of runs) {
    for (const failure of run.failures) {
      const key = `${failure.check}\0${failure.element}\0${failure.detail}`;
      if (!grouped.has(key)) {
        grouped.set(key, {
          ...failure,
          runIndexes: new Set(),
          pages: [],
          widths: [],
        });
      }
      const group = grouped.get(key);
      group.runIndexes.add(run.index);
      if (!group.pages.includes(run.path)) group.pages.push(run.path);
      if (!group.widths.includes(run.width)) group.widths.push(run.width);
    }
  }

  const output = [];
  for (const failure of grouped.values()) {
    const everyPage = failure.runIndexes.size === runs.length;
    const pages = everyPage
      ? 'every page'
      : `${failure.pages.slice(0, 4).join(', ')}${failure.pages.length > 4 ? `, +${failure.pages.length - 4} more` : ''}`;
    output.push(
      `FAIL ${failure.check}: ${failure.element} ${failure.detail}  [@${failure.widths.join(',')}; ${pages}]`,
    );
  }
  return output;
}

async function run(options) {
  if (options.help) {
    showHelp();
    return;
  }

  const publicPaths = options.paths ?? PUBLIC_PATHS;
  const memberPaths = options.login ? MEMBER_PATHS : [];
  const runs = [];
  let runIndex = 0;
  temporaryProfile = mkdtempSync(join(tmpdir(), 'uap-mobile-check-'));
  process.once('exit', () => {
    if (temporaryProfile) rmSync(temporaryProfile, { recursive: true, force: true });
  });

  let browser;
  let cdp;
  let targetId;
  try {
    browser = await startBrowser(temporaryProfile);
    cdp = await connectToBrowser(browser.webSocketUrl);
    const target = await cdp.send('Target.createTarget', { url: 'about:blank' });
    targetId = target.targetId;
    const attached = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
    const sessionId = attached.sessionId;
    await cdp.send('Page.enable', {}, sessionId);
    await cdp.send('Runtime.enable', {}, sessionId);

    for (const size of options.widths) {
      await setViewport(cdp, sessionId, size);
      for (const path of publicPaths) {
        await navigate(cdp, sessionId, new URL(path, options.base).href);
        runs.push({ index: runIndex++, path, width: size.label, failures: await auditCurrentPage(cdp, sessionId) });
      }
    }

    if (options.login) {
      await logIn(cdp, sessionId, options.login, options.base);
      for (const size of options.widths) {
        await setViewport(cdp, sessionId, size);
        for (const path of memberPaths) {
          await navigate(cdp, sessionId, new URL(path, options.base).href);
          runs.push({ index: runIndex++, path, width: size.label, failures: await auditCurrentPage(cdp, sessionId) });
        }
      }
    }

    if (options.shot) await captureShot(cdp, sessionId, options);
  } finally {
    if (cdp && targetId) {
      try {
        await cdp.send('Target.closeTarget', { targetId });
      } catch {
        // The browser may already have exited.
      }
    }
    if (cdp?.webSocket.readyState === WebSocket.OPEN) cdp.webSocket.close();
    if (browser?.child && browser.child.exitCode === null) {
      browser.child.kill();
      await Promise.race([
        new Promise((resolveExit) => browser.child.once('exit', resolveExit)),
        new Promise((resolveTimeout) => setTimeout(resolveTimeout, 3000)),
      ]);
    }
    if (temporaryProfile) {
      await rm(temporaryProfile, { recursive: true, force: true });
      temporaryProfile = null;
    }
  }

  const output = formatFailures(runs);
  if (output.length) {
    process.stdout.write(`${output.join('\n')}\n${output.length} problem(s).\n`);
    process.exitCode = 1;
  } else {
    process.stdout.write('OK: no problems found.\n');
  }
}

async function main() {
  let options;
  try {
    options = parseArguments(process.argv.slice(2));
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 2;
    return;
  }

  try {
    await run(options);
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 2;
  }
}

main();