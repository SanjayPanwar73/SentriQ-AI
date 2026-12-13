# Security

- The application uses Argon2 password hashes, short-lived JWT access tokens, and rotating HTTP-only refresh cookies backed by revocable sessions.
- Owner, admin, developer and viewer permissions apply at workspace scope. Object handlers derive the workspace from the project before granting resource access.
- Project variables use Fernet encryption. Values are scoped to an environment and target, and the API returns variable metadata. Supported request templates can expand non-secret values.
- Requests use a fixed loopback demo origin or an exact, operator-registered HTTPS origin with a pinned public IPv4 address. The origin is preserved for HTTP Host and certificate validation. The runner denies redirects, constrains methods/headers, and caps request and response size and duration. Configure external targets only for APIs you administer.
- Contract validation refuses remote references and bounds size, structure and expansion. Stored history limits body size and removes common sensitive fields and bearer credentials.
- Source indexing filters well-known secret signatures and excluded paths before model use. GitHub credentials are request-local and source files enter only the selected project. Review imported files for sensitive content before using an external model.
- The demonstration runs on loopback or inside the Compose network. Production mode disables access to the faulty demo through the runner.
