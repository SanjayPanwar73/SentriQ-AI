# User guide

Create an account and workspace, then create a project with its environment and API origin. For the bundled demonstration use the **Try the demo** action or configure a project with `demo://faulty`.

- Import an OpenAPI 3 JSON or YAML contract or a Postman collection from API Explorer. You can also define an endpoint manually. Inspect example parameters and execution eligibility before running it.
- Use Playground to send a documented read-only request. Inspect the status, headers and response in the editor or raw view. Drag the pane divider or focus it and press the arrow keys to resize.
- In AI Generation, describe a test objective or select documented endpoints to generate drafts. Review, edit and approve them in Test Cases before execution.
- Open Test Runs for progress, response evidence, assertions, reruns and comparisons. Open Bug Reports to read the supporting evidence and track the finding status.
- Add approved cases to a saved suite or Workflow. A schedule runs reviewed cases periodically while the schedule service is running.
- Use Repository Intelligence to import source files or a GitHub branch. Search matching line ranges and use indexed files when reviewing a finding. Configure a model for assisted analysis.
- Open Settings to manage your account, sessions, workspace and project configuration.

Press Ctrl+K or Cmd+K to search pages and records in the active project. The notification center shows recent runs and findings, and stores read status in your browser.

In **Settings → Profile**, enable **Email me about failed test runs and new bug reports** and save your profile. SentriQ sends subscribed workspace members a summary of a failed run and any new bug reports from that run. The local launcher starts the scheduler that delivers these alerts. In development with neither SMTP nor the [Gmail API](DEPLOYMENT.md#gmail-on-render-free) configured, the messages appear in `.sentriq/outbox`.
