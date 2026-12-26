# Security

Nexora v0.1.0 is a local-first portfolio application, not a hardened public hosting platform.

- Keep the backend on loopback and leave optional integrations disabled unless needed.
- Never commit `.env`, tokens, API keys, databases, logs, Minecraft worlds or backups.
- Create administrator credentials locally. Do not reuse passwords.
- Use scoped infrastructure credentials and keep them in the backend.
- If a credential has ever been committed or shared, revoke and rotate it. Removing it from the current working tree does not remove it from Git history.
- Start with a new, clean repository if no public history needs to be preserved.
- Do not include secrets or personal data when reporting issues. Report security findings privately to the repository maintainer where possible.

The test suite is not a substitute for a security audit.
