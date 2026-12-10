import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import next from 'next'

const python = process.env.PRISM_TEST_PYTHON ?? 'python'
const webRoot = fileURLToPath(new URL('../', import.meta.url))
const repoRoot = fileURLToPath(new URL('../../', import.meta.url))

function findRelativePaths(html) {
  const paths = new Set()
  const attrPattern = /\b(?:src|href)="([^"]+)"/g
  for (const match of html.matchAll(attrPattern)) {
    const value = match[1]
    if (value.startsWith('/_next/') || /\.(?:png|svg|ico|woff2|css|js)(?:\?|$)/.test(value)) {
      paths.add(value)
    }
  }
  return [...paths]
}

function assertNoExternalOrigins(text, contextLabel) {
  assert.doesNotMatch(text, /fonts\.googleapis\.com|fonts\.gstatic\.com|va\.vercel-scripts\.com|vercel-insights/i, contextLabel)
  const externalUrls = text.match(/https?:\/\/[^\s"'`)<>]+/g) ?? []
  for (const url of externalUrls) {
    assert.match(url, /^https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/|$)|^http:\/\/www\.w3\.org\//, `${contextLabel} referenced external URL ${url}`)
  }
}

async function startBackendWithDemoEnv(t, { origin, dbPath, installDir }) {
  const showEnv = spawnSync(python, ['release/demo.py', 'show-env', '--target', 'api', '--format', 'json', '--require-install'], {
    cwd: repoRoot,
    encoding: 'utf8',
  })
  assert.equal(showEnv.status, 0, showEnv.stderr)
  const spec = JSON.parse(showEnv.stdout).api

  const env = { ...process.env }
  for (const key of spec.unset) delete env[key]
  Object.assign(env, spec.env, {
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: dbPath,
    PRISM_INSTALL_DIR: installDir,
  })

  const serve = `
import socket, sys
from dataclasses import replace
import uvicorn
from backend.main import create_app, load_settings

with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    host, port = listener.getsockname()
    settings = replace(load_settings(), host=host, port=port)
    print(f'Prism API at http://{host}:{port}', file=sys.stderr, flush=True)
    app = create_app(settings)
    uvicorn.Server(uvicorn.Config(app, access_log=False, use_colors=False)).run(sockets=[listener])
`
  const child = spawn(python, ['-c', serve], {
    cwd: repoRoot,
    env,
    stdio: ['ignore', 'ignore', 'pipe'],
  })
  const closed = new Promise((resolveClose) => child.once('close', resolveClose))
  const stop = async () => {
    if (child.exitCode === null) {
      child.kill()
      await closed
    }
  }
  t.after(stop)

  const address = await new Promise((resolveAddr, rejectAddr) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', rejectAddr)
    let output = ''
    let boundAddress
    const timer = setTimeout(() => rejectAddr(new Error(`FastAPI did not start\n${output}`)), 20_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) boundAddress = bound[1]
      if (boundAddress && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolveAddr(boundAddress)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      rejectAddr(new Error(`FastAPI exited with status ${code}\n${output}`))
    })
  })
  return { address, stop }
}

test('I3.1 release configuration removes analytics telemetry and locks demo origin, paths, and loopback scripts', async () => {
  const pkg = JSON.parse(await readFile(join(webRoot, 'package.json'), 'utf8'))
  assert.equal(pkg.dependencies?.['@vercel/analytics'], undefined)
  assert.equal(pkg.devDependencies?.['@vercel/analytics'], undefined)
  assert.match(pkg.scripts.start, /--hostname\s+127\.0\.0\.1/)

  const lockfile = await readFile(join(webRoot, 'pnpm-lock.yaml'), 'utf8')
  assert.doesNotMatch(lockfile, /@vercel\/analytics/)

  const demoConfig = JSON.parse(await readFile(join(repoRoot, 'release/demo-config.json'), 'utf8'))
  assert.equal(demoConfig.api.host, '127.0.0.1')
  assert.equal(demoConfig.api.port, 8000)
  assert.equal(demoConfig.dashboard.host, '127.0.0.1')
  assert.equal(demoConfig.dashboard.port, 3000)
  assert.equal(demoConfig.allow_mocks, false)
  assert.equal(demoConfig.next_telemetry_disabled, '1')
  assert.equal(demoConfig.install_dir, 'ML/runs/m7-200-wamm-install')
  assert.equal(demoConfig.db_path, 'demo/prism-demo.sqlite3')
})

test('I3.1 production dashboard serves all pages, local fonts, icons, assets, and trained API through dashboard origin', { timeout: 180_000 }, async (t) => {
  if (!existsSync(join(webRoot, '.next/BUILD_ID'))) {
    const build = spawnSync('pnpm', ['build'], {
      cwd: webRoot,
      env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' },
      encoding: 'utf8',
      shell: process.platform === 'win32',
    })
    assert.equal(build.status, 0, build.stderr || build.stdout)
  }

  let origin = ''
  let backendUrl = ''
  const app = next({ dev: false, dir: webRoot, hostname: '127.0.0.1', port: 0 })
  const handle = app.getRequestHandler()
  await app.prepare()
  const server = createServer((req, res) => {
    process.env.PRISM_ALLOWED_ORIGIN = origin
    process.env.PRISM_BACKEND_URL = backendUrl
    void handle(req, res)
  })
  await new Promise((resolveListen) => server.listen(0, '127.0.0.1', resolveListen))
  t.after(async () => {
    await app.close()
    await new Promise((resolveClose) => server.close(resolveClose))
  })
  const address = server.address()
  assert.ok(address && typeof address === 'object')
  origin = `http://127.0.0.1:${address.port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin

  const checkedAssets = new Set()
  for (const route of ['/', '/traffic', '/threats', '/testing', '/benchmark']) {
    const res = await fetch(`${origin}${route}`)
    assert.equal(res.status, 200, `${route} returned ${res.status}`)
    const html = await res.text()
    assertNoExternalOrigins(html, `HTML ${route}`)

    for (const assetPath of findRelativePaths(html)) {
      if (checkedAssets.has(assetPath)) continue
      checkedAssets.add(assetPath)
      const assetRes = await fetch(`${origin}${assetPath}`)
      assert.equal(assetRes.status, 200, `Asset ${assetPath} returned ${assetRes.status}`)
      if (assetPath.endsWith('.css')) {
        const cssText = await assetRes.text()
        assertNoExternalOrigins(cssText, `CSS ${assetPath}`)
        for (const match of cssText.matchAll(/url\(([^)]+)\)/g)) {
          const fontRef = match[1].replace(/^["']|["']$/g, '')
          if (fontRef.startsWith('data:')) continue
          const resolvedFontUrl = new URL(fontRef, `${origin}${assetPath}`)
          assert.equal(resolvedFontUrl.origin, origin, `Expected local font origin, got ${resolvedFontUrl.href}`)
          const fontRes = await fetch(resolvedFontUrl.href)
          assert.equal(fontRes.status, 200, `Font ${resolvedFontUrl.href} returned ${fontRes.status}`)
        }
      }
    }
  }
  assert.ok(checkedAssets.size > 0, 'Expected production HTML to reference local static assets')
  assert.ok([...checkedAssets].some((p) => p.endsWith('.svg') || p.endsWith('.png')), 'Expected local icon assets')

  const installDir = resolve(repoRoot, 'ML/runs/m7-200-wamm-install')
  if (!existsSync(join(installDir, 'current'))) {
    t.skip('I1-qualified WAMM installation not present at ML/runs/m7-200-wamm-install')
    return
  }

  const dir = await mkdtemp(join(tmpdir(), 'prism-i3-release-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const backend = await startBackendWithDemoEnv(t, {
    origin,
    dbPath: join(dir, 'disposable.sqlite3'),
    installDir,
  })
  backendUrl = backend.address
  process.env.PRISM_BACKEND_URL = backendUrl

  const modelsRes = await fetch(`${origin}/api/v1/models`)
  assert.equal(modelsRes.status, 200)
  const modelsBody = await modelsRes.json()
  assert.equal(modelsBody.models.length, 3)
  for (const model of modelsBody.models) {
    assert.equal(model.status, 'ready')
    assert.equal(model.source, 'trained')
  }

  const readinessRes = await fetch(`${origin}/api/v1/readiness`)
  assert.equal(readinessRes.status, 200)
  const readiness = await readinessRes.json()
  assert.equal(readiness.service.status, 'ready')
  assert.equal(readiness.storage.status, 'ready')
  assert.equal(readiness.sample_pack.status, 'ready')
  assert.equal(readiness.benchmark_evidence.status, 'ready')

  const benchRes = await fetch(`${origin}/api/v1/benchmark`)
  assert.equal(benchRes.status, 200)
  const bench = await benchRes.json()
  assert.ok(bench.files.length > 0)
  const fileRes = await fetch(`${origin}${bench.files[0].url}`)
  assert.equal(fileRes.status, 200)
})
