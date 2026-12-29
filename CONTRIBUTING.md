# Contributing to OpenFOAM Workbench

Start with one change that has a reproducible effect. In a pull request,
describe the user workflow, the expected outcome, and the checks you ran. For
an OpenFOAM change, include the distribution, version, solver and Case source.
Use small fixtures with clear attribution and distribution terms.

## Where to make a change

| Area | Entry point |
| --- | --- |
| Simulation Tree and properties | [Navigation controller](frontend/src/lib/caseNavigationController.js), [tree model](frontend/src/utils/treeNavigationModel.js) and the relevant Vue panel |
| Case revisions and guarded edits | [Case access](backend/core/case_access.py), [input changes](backend/core/input_changes.py) and [native field catalog](backend/core/solver_field_catalog.py) |
| Templates | [Starter catalog](frontend/src/utils/projectTemplates.js), [template controller](frontend/src/lib/templateLibraryController.js) and [tutorial examples](examples/tutorial-projects/) |
| Parameter studies | [Parameter study workflow](docs/engineering/PARAMETER_STUDIES.md) and its existing Project System |
| Codex handoff | [Workbench plugin](plugins/openfoam-workbench/) and [Case bridge](backend/api/codex_bridge.py) |

Keep views focused on rendering and interaction. Put Case rules and
dictionary handling in backend modules. Reuse the saved Case revision for
preview and apply checks. Add a small regression check when the change
affects an existing entry point or a file saved by an earlier release.

## Verify a pull request

Follow the [Linux setup](docs/DEPLOYMENT_LINUX.md) and use
[the regression gates](docs/TESTING.md) for the affected area. The fast gate
checks frontend, backend and plugin contracts. Use the core UI gate for
browser changes. Run native mesh and solver checks only on a disposable
Case with the recorded OpenFOAM installation. Include a short summary and
the exact commit and commands in the pull request.

## A small first contribution

Try the [first channel](TUTORIAL.md). Pick one change with an observable
result, such as a missing unit, a mistranslated label or a small parsing test.
Include the steps a reviewer can repeat. Keep test evidence in a temporary
directory and use small, attributed fixtures. See [open tasks](docs/TODO.md).

## License and review

Offer original contributions under the [MIT license](LICENSE). Identify
upstream files in your change and preserve their license and attribution.
Check [third-party notices](THIRD_PARTY_NOTICES.md) before adding assets.
Do not include real credentials, local paths, student or customer data, job
databases, exported private cases or raw browser traces in a report.

Keep mechanical fluid–structure coupling out of the initial support claim.
See [supported workflows](docs/SUPPORT.md) for the boundaries of each example.
