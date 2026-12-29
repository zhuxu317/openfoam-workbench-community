# Install OpenFOAM Workbench with a coding assistant

Copy the [installation prompt](../README.md#installation) into a session with terminal access on the machine where Workbench will run.

## Deployment task

1. **Check the host.** Identify the OS, Git authentication, Python 3.11 or 3.12, Node.js 22 or newer, npm, and available disk space. Use the requested release tag or the public preview tag `v0.12.7-preview` in a new directory. Preserve existing checkouts.
2. **Install in a fresh checkout.** On macOS, Linux or inside WSL, use `python3 scripts/quickstart.py --install`. The launcher installs only project-local web dependencies and listens on loopback. For a configured checkout, use `python3 scripts/quickstart.py` without the install flag. If another installation or an existing service is present, verify its identity before reuse. See [manual setup](DEPLOYMENT_LINUX.md#1-web-only-installation).
3. **Verify the first launch.** Wait for the verified URL, open it in a browser, and try the inlet slider. Report the URL and how to stop the two services. The first example works without a solver. Keep any existing Case, settings and drafts. If you cannot install the prerequisites, open `frontend/public/demos.html` locally and report what remains to be installed.
4. **Offer a next step.** The user can choose a template or open a Case. Ask before installing system tools, changing an environment binding, importing user data or launching any native job. Remote setups need a separate choice of host and access method.
