# Corporate root CA certificates

If the corporate network inspects TLS, or the internal servers (Confluence, Jira, ServiceNow) use
an internal CA, put the root CA certificate(s) here as PEM files with the `.crt` extension, e.g.
`corp-root-ca.crt`, before running `docker build` or opening the Dev Container.

The certificates are added to the system trust store of every image stage (npm, uv, HuggingFace
and the app itself). Certificate files in this folder are git-ignored (they identify your organisation's network);
only this README is committed. Only `*.crt` files are picked up by the build.
