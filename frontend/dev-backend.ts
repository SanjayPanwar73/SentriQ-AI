import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { createConnection } from 'node:net'
import { join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import type { Plugin, ViteDevServer } from 'vite'

const repository = fileURLToPath(new URL('../', import.meta.url))
export const localApiOrigin = 'http://127.0.0.1:8000'

type Launcher = {
  child: ReturnType<typeof spawn>
  servers: Set<ViteDevServer>
  finished: Promise<void>
  stopping: boolean
  error?: string
}

// Vite config reloads construct the next server before disposing of the old one.
const development = globalThis as typeof globalThis & { sentriqDevLauncher?: Launcher }

async function apiState(): Promise<'ready' | 'absent' | 'starting' | 'other-service'> {
  try {
    const response = await fetch(localApiOrigin + '/api/v1/health', {
      redirect: 'manual', signal: AbortSignal.timeout(2000),
    })
    if (response.ok) {
      const service = await response.json().catch(() => null)
      return service?.status === 'ok' && service?.service === 'SentriQ' ? 'ready' : 'other-service'
    }
    await response.body?.cancel()
    return response.status >= 500 ? 'starting' : 'other-service'
  } catch (error) {
    const cause = (error as { cause?: { code?: string } }).cause
    return cause?.code === 'ECONNREFUSED' ? 'absent' : 'starting'
  }
}

function startLauncher(): Launcher {
  const windows = process.platform === 'win32'
  const interpreter = join(repository, '.venv', windows ? 'Scripts' : 'bin', windows ? 'python.exe' : 'python')
  const python = existsSync(interpreter) ? interpreter : windows ? 'python' : 'python3'
  const child = spawn(python, ['scripts/local.py', '--backend-only', '--stop-on-stdin-close'], {
    cwd: repository, stdio: ['pipe', 'inherit', 'inherit'],
  })
  const launcher: Launcher = { child, servers: new Set(), finished: Promise.resolve(), stopping: false }
  development.sentriqDevLauncher = launcher
  child.on('error', error => { launcher.error = `Could not start Python: ${error.message}` })
  child.stdin?.on('error', () => { /* The launcher can exit before its input pipe closes. */ })
  launcher.finished = new Promise(resolve => {
    child.once('close', code => {
      if (development.sentriqDevLauncher === launcher) development.sentriqDevLauncher = undefined
      launcher.error ??= `The SentriQ launcher stopped (exit code ${code ?? 'unknown'}).`
      resolve()
      if (!launcher.stopping) {
        for (const server of launcher.servers) {
          if (!server.httpServer?.listening) continue
          server.config.logger.error(`${launcher.error} Restart npm run dev to start the services again.`)
          void server.close()
        }
      }
    })
  })
  return launcher
}

export function sentriqDevBackend(): Plugin {
  let server: ViteDevServer | undefined
  let launcher: Launcher | undefined
  let monitor: ReturnType<typeof setInterval> | undefined

  async function stop() {
    if (monitor) clearInterval(monitor)
    const disposed = server
    server = undefined
    if (!disposed || !launcher) return
    launcher.servers.delete(disposed)
    if (!launcher.servers.size) {
      launcher.stopping = true
      launcher.child.stdin?.end()
      await launcher.finished
    }
  }

  function useLauncher(owned: Launcher, devServer: ViteDevServer) {
    launcher = owned
    owned.servers.add(devServer)
  }

  function monitorExternalApi(devServer: ViteDevServer) {
    const { hostname, port } = new URL(localApiOrigin)
    monitor = setInterval(() => {
      const socket = createConnection({ host: hostname, port: Number(port) })
      socket.once('connect', () => socket.destroy())
      socket.once('error', (error: NodeJS.ErrnoException) => {
        if (error.code !== 'ECONNREFUSED' || !devServer.httpServer?.listening) return
        devServer.config.logger.error('The separately started SentriQ API stopped. Restart npm run dev to start it automatically.')
        void devServer.close()
      })
      socket.setTimeout(1000, () => socket.destroy())
    }, 4000).unref()
  }

  return {
    name: 'sentriq-dev-backend',
    apply: (_config, { command, mode }) => command === 'serve' && mode !== 'test' && !process.env.VITEST,
    async configureServer(devServer) {
      if (!devServer.httpServer) return
      server = devServer
      try {
        const previous = development.sentriqDevLauncher
        if (previous?.stopping) await previous.finished
        else if (previous) useLauncher(previous, devServer)
        let state = await apiState()
        if (state === 'starting' && !launcher) {
          devServer.config.logger.info('Waiting for the existing SentriQ API on port 8000…')
        }

        const deadline = Date.now() + 125_000
        while (state !== 'ready') {
          if (state === 'other-service') throw new Error('Port 8000 is already serving a different application.')
          if (launcher?.error) throw new Error(launcher.error)
          if (Date.now() >= deadline) throw new Error('SentriQ API on port 8000 did not become healthy. Check the backend startup logs and database connection.')
          if (state === 'absent' && !launcher) {
            const active = development.sentriqDevLauncher
            if (active?.stopping) await active.finished
            else {
              if (!active) devServer.config.logger.info('Starting the SentriQ API and demo services…')
              useLauncher(active ?? startLauncher(), devServer)
            }
          }
          await pause(500)
          state = await apiState()
        }
        if (launcher?.error) throw new Error(launcher.error)
        const active = development.sentriqDevLauncher
        if (!launcher && active && !active.stopping) useLauncher(active, devServer)
        if (!launcher) monitorExternalApi(devServer)
        devServer.config.logger.info('SentriQ API is ready on port 8000.')
      } catch (error) {
        await stop()
        throw error
      }
    },
    closeBundle: stop,
  }
}
