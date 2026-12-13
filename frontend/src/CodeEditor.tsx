import Editor, { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import 'monaco-editor/esm/vs/language/json/monaco.contribution'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution'
import 'monaco-editor/esm/vs/basic-languages/javascript/javascript.contribution'
import 'monaco-editor/esm/vs/basic-languages/typescript/typescript.contribution'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import JsonWorker from 'monaco-editor/esm/vs/language/json/json.worker?worker'
import { useSyncExternalStore } from 'react'
import { Loading } from './ui'

const editorHost = globalThis as typeof globalThis & {
  MonacoEnvironment?: { getWorker: (moduleId: string, label: string) => Worker }
}
editorHost.MonacoEnvironment = {
  getWorker: (_moduleId, label) => label === 'json' ? new JsonWorker() : new EditorWorker(),
}
loader.config({ monaco })

monaco.editor.defineTheme('sentriq-dark', {
  base: 'vs-dark', inherit: true, rules: [],
  colors: { 'editor.background': '#0C0E13', 'editorLineNumber.foreground': '#8B8C9D', 'editor.selectionBackground': '#373973' },
})
monaco.editor.defineTheme('sentriq-light', {
  base: 'vs', inherit: true, rules: [],
  colors: { 'editor.background': '#F8F9FC', 'editorLineNumber.foreground': '#62657A', 'editor.selectionBackground': '#DDDFFF' },
})

function subscribe(listener: () => void) {
  const observer = new MutationObserver(listener)
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  return () => observer.disconnect()
}

type CodeEditorProps = {
  value: string
  onChange?: (value: string) => void
  language?: 'json' | 'javascript' | 'typescript' | 'python' | 'text'
  readOnly?: boolean
  height?: string | number
  label: string
}

export default function CodeEditor({ value, onChange, language = 'json', readOnly = !onChange, height = 264, label }: CodeEditorProps) {
  const light = useSyncExternalStore(subscribe, () => document.documentElement.dataset.theme === 'light', () => false)
  return <div className="sentriq-code-editor" data-editor>
    <Editor height={height} value={value} language={language === 'text' ? 'plaintext' : language}
      theme={light ? 'sentriq-light' : 'sentriq-dark'}
      onChange={next => onChange?.(next ?? '')}
      loading={<Loading label="Loading editor" />}
      options={{
        ariaLabel: label,
        readOnly,
        automaticLayout: true,
        fontSize: 13,
        fontFamily: '"JetBrains Mono", monospace',
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        wordWrap: 'on',
        folding: true,
        glyphMargin: false,
        lineNumbersMinChars: 3,
        overviewRulerLanes: 0,
        accessibilitySupport: 'auto',
        padding: { top: 12, bottom: 12 },
      }} />
  </div>
}
