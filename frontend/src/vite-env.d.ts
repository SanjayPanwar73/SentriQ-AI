/// <reference types="vite/client" />

// @monaco-editor/loader still references Monaco's pre-0.58 module path in its types.
declare module 'monaco-editor/esm/vs/editor/editor.api' {
  export * from 'monaco-editor/editor/editor.api'
}
