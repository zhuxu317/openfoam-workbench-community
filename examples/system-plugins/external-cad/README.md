# External CAD System example

In a saved Case, open Project → Add System → Import manifest and select
`system.json`. Add another instance through Installed type. Each instance owns
its dimensions, host description, design-variable declarations and export history.
No parameter is given an automatic value or selected as a design variable.

Open the instance workspace. Set Length only after identifying its native CAD
meaning; export the exchange request for a human or copy the exact request to
Codex. Operate the actual installed CAD software using its own available tools.
This plugin does not install or control NX/SolidWorks and includes no vendor files.

Register an exported STEP/STL and declare its units. Confirm parameter application
only after checking it. Open geometry draft imports the receipt into a separate
Studio draft; Commit/Apply remains a separate geometry adoption operation.
Native `.prt`, `.sldprt` and `.sldasm` files can be retained as source receipts;
they require the original software to export a supported neutral format.

For community distribution, put a validated manifest at a public GitHub
repository's root as `system.json`. Import by repository URL and full commit SHA.
Workbench reads that single data file. It does not clone, install dependencies,
run hooks or execute plugin code. A changed definition used by existing instances
needs a distinct type ID in this first version. See
`docs/engineering/CUSTOM_SYSTEMS_0119.md` for the contribution contract.
