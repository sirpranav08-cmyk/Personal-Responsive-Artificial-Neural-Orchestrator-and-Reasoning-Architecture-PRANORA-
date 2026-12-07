/**
 * VERONICA desktop shell (Electron).
 *
 * The desktop app runs the exact same UI and API as the web version:
 * it starts the local Python backend, waits for its health probe, then
 * loads the unified interface from the backend's own origin. If the
 * backend cannot start, the UI still opens and explains how to start it.
 */
const { app, BrowserWindow, shell } = require('electron');
const { spawn, spawnSync } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');

const ROOT = path.join(__dirname, '..');
const HOST = process.env.VERONICA_HOST || '127.0.0.1';
const PORT = Number(process.env.VERONICA_PORT || 8765);
const BASE_URL = `http://${HOST}:${PORT}/`;
const UI_FILE = path.join(ROOT, 'ui', 'index.html');
const LOG_DIR = path.join(ROOT, 'agent', 'data', 'logs');

let backend = null;
let mainWindow = null;

function pythonCandidates() {
  const home = process.env.USERPROFILE || process.env.HOME || '';
  const list = [];
  if (process.env.VERONICA_PYTHON) {
    list.push({ command: process.env.VERONICA_PYTHON, args: [] });
  }
  if (process.platform === 'win32') {
    list.push({ command: path.join(home, 'anaconda3', 'envs', 'ai', 'python.exe'), args: [] });
    list.push({ command: path.join(home, 'miniconda3', 'envs', 'ai', 'python.exe'), args: [] });
    list.push({ command: 'C:/ProgramData/anaconda3/envs/ai/python.exe', args: [] });
    list.push({ command: 'C:/ProgramData/miniconda3/envs/ai/python.exe', args: [] });
    list.push({ command: 'python', args: [] });
    list.push({ command: 'py', args: ['-3'] });
  } else {
    list.push({ command: 'python3', args: [] });
    list.push({ command: 'python', args: [] });
  }
  return list;
}

function resolvePython() {
  for (const candidate of pythonCandidates()) {
    if (path.isAbsolute(candidate.command) && !fs.existsSync(candidate.command)) continue;
    try {
      const probe = spawnSync(candidate.command, [...candidate.args, '--version'], {
        encoding: 'utf8', timeout: 8000, windowsHide: true,
      });
      if (probe.status === 0) return candidate;
    } catch {
      /* try the next candidate */
    }
  }
  return null;
}

function startBackend() {
  const python = resolvePython();
  if (!python) {
    console.error('[VERONICA] No usable Python interpreter was found.');
    return false;
  }
  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    const logFile = path.join(LOG_DIR, 'desktop-backend.log');
    const fd = fs.openSync(logFile, 'a');
    backend = spawn(python.command, [...python.args, '-m', 'veronica.server'], {
      cwd: ROOT,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      windowsHide: true,
      stdio: ['ignore', fd, fd],
    });
    backend.on('error', (err) => console.error('[VERONICA] Backend failed to start:', err.message));
    backend.on('exit', (code) => {
      console.log('[VERONICA] Backend exited with code', code);
      backend = null;
    });
    console.log('[VERONICA] Backend started with', python.command);
    return true;
  } catch (err) {
    console.error('[VERONICA] Could not launch the backend:', err.message);
    return false;
  }
}

function ping() {
  return new Promise((resolve) => {
    const req = http.get(BASE_URL + 'api/health', { timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForBackend(timeoutMs) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await ping()) return true;
    await wait(500);
  }
  return false;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1000,
    minHeight: 660,
    title: 'VERONICA — Powered by PRANORA',
    backgroundColor: '#04060d',
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
    },
  });

  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.on('closed', () => { mainWindow = null; });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });

  mainWindow.webContents.on('did-fail-load', (event, code, description) => {
    console.error('[VERONICA] UI failed to load:', code, description);
  });

  return mainWindow;
}

app.whenReady().then(async () => {
  const win = createWindow();

  const alreadyRunning = await ping();
  if (!alreadyRunning) startBackend();

  const ready = alreadyRunning || (await waitForBackend(60000));
  if (ready) {
    await win.loadURL(BASE_URL);
  } else {
    console.warn('[VERONICA] Backend did not become ready; loading the UI directly.');
    await win.loadFile(UI_FILE);
  }

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('before-quit', () => {
  if (backend) {
    try { backend.kill(); } catch { /* already gone */ }
    backend = null;
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
