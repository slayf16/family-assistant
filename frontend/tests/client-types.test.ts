import { spawnSync } from 'node:child_process'
import {
  appendFileSync, cpSync, existsSync, lstatSync, mkdtempSync,
  readFileSync, rmSync, symlinkSync, unlinkSync, writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, join, resolve } from 'node:path'
import { expect, it } from 'vitest'

const root = resolve(import.meta.dirname, '../..')

// Include Make helpers wherever the project places them. Never follow local links
// or copy runtime data, dependency trees, private configuration or build output.
const excluded = new Set([
  '.git', '.metrics', '.local', '.cache', '.vite', '__pycache__', 'dashboard.html',
  'node_modules', 'target', 'dist', 'build', 'coverage',
])

function projectInput(file: string) {
  const name = basename(file)
  if (excluded.has(name)) return false
  if (name.startsWith('.env') && name !== '.env.example') return false
  if (/\.(crt|pem|key|ogg|oga|opus|wav|m4a|mp3|flac|ics|safetensors|gguf|onnx|pt|pth)$/.test(name)) {
    return false
  }
  return !lstatSync(file).isSymbolicLink()
}

function make(cwd: string, target: 'generate-client' | 'check-client-types') {
  const result = spawnSync('make', [target], {
    cwd,
    encoding: 'utf8',
    timeout: 15_000,
  })
  if (result.error) throw result.error
  return { status: result.status, output: result.stdout + result.stderr }
}

it('AC-10/11: generates deterministically and diagnoses both kinds of drift without fixing files', () => {
  const workspace = mkdtempSync(join(tmpdir(), 'fe-001-client-'))
  const generated = join(workspace, 'frontend/src/api/generated.ts')
  const schema = join(workspace, 'contracts/openapi.yaml')
  try {
    cpSync(root, workspace, { recursive: true, filter: projectInput })
    symlinkSync(join(root, 'frontend/node_modules'), join(workspace, 'frontend/node_modules'), 'dir')

    function expectSuccess(target: 'generate-client' | 'check-client-types') {
      const result = make(workspace, target)
      expect(result.status, result.output).toBe(0)
    }

    function expectDrift() {
      const stored = existsSync(generated) ? readFileSync(generated, 'utf8') : null
      const contract = readFileSync(schema, 'utf8')
      const result = make(workspace, 'check-client-types')
      expect(result.status, result.output).toBeGreaterThan(0)
      expect(result.output).toContain('make generate-client')
      expect(readFileSync(schema, 'utf8')).toBe(contract)
      expect(existsSync(generated) ? readFileSync(generated, 'utf8') : null).toBe(stored)
    }

    const originalSchema = readFileSync(schema, 'utf8')
    if (existsSync(generated)) unlinkSync(generated)
    expectSuccess('generate-client')
    const originalTypes = readFileSync(generated, 'utf8')
    expect(originalTypes).toContain('getHealth')
    expectSuccess('generate-client')
    expect(readFileSync(generated, 'utf8')).toBe(originalTypes)
    expect(readFileSync(schema, 'utf8')).toBe(originalSchema)
    expectSuccess('check-client-types')

    appendFileSync(generated, '\n// stale generated types\n')
    expectDrift()
    writeFileSync(generated, originalTypes)

    const alteredSchema = originalSchema.replace('enum: [ok]', 'enum: [mock_ready]')
    expect(alteredSchema).not.toBe(originalSchema)
    writeFileSync(schema, alteredSchema)
    expectDrift()
    expectSuccess('generate-client')
    expect(readFileSync(generated, 'utf8')).toContain('mock_ready')
    expectSuccess('check-client-types')

    unlinkSync(generated)
    expectDrift()
    writeFileSync(schema, originalSchema)
    writeFileSync(generated, originalTypes)
    expectSuccess('check-client-types')
  } finally {
    rmSync(workspace, { recursive: true, force: true })
  }
}, 60_000)
