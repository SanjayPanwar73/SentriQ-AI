import { lazy, Suspense, type ComponentProps } from 'react'
import { Loading } from './ui'

const LazyEditor = lazy(() => import('./CodeEditor'))

// Operation lists and test forms can load without Monaco until an editor opens.
export default function RequestCodeEditor(props: ComponentProps<typeof LazyEditor>) {
  return <Suspense fallback={<Loading label="Loading editor"/>}><LazyEditor {...props}/></Suspense>
}
