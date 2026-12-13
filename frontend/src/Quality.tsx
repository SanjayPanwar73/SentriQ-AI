import type { Project } from './api'
import { Cases, Suites } from './Cases'
import { Explorer, Playground } from './Explorer'
import { Bugs, Runs } from './Evidence'

export default function Quality({ page, project }: { page: string; project: Project }) {
  switch (page) {
    case 'explorer': return <Explorer project={project} />
    case 'playground': return <Playground project={project} />
    case 'tests': return <Cases project={project} />
    case 'suites': return <Suites project={project} />
    case 'bugs': return <Bugs project={project} />
    default: return <Runs project={project} />
  }
}
