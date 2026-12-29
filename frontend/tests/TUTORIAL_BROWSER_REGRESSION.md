# Tutorial browser regression

Run the ten-card matrix with the backend Python environment, the existing
frontend dependencies and a Playwright Chromium installation.

```sh
python scripts/tutorial_browser_regression.py
```

Use `--parent /path/to/receipts` to place the newly created run directory
under an existing directory. Set `CHROME_PATH` to a Chromium executable
when using a system browser. The runner prints the full artifact path.

The runner copies the current source, including uncommitted Tutorial changes,
and creates empty Case and registry directories. Both servers listen on
temporary loopback ports. Browser requests are restricted to the test origin,
and explicit mutation routes are limited to creation, Case loading and the
local UI session. Case-scoped mesh, boundary field and result reads that use
POST are allowed for that Case. Native runtime roots and external Tutorial sources are
absent from the fixture.

The browser opens Templates and exercises all ten starters. The nine packaged
presets create independent Cases, replay the creation request, reopen through
the Case picker and inspect the Plan, engineering draft, saved-input Check,
mesh and Results state. Francis-99 verifies the native import entry up to
source selection. It needs a separately available and reviewed native source.

`report.json` records each step, the observed statuses and the
before-and-after input comparison. Failure rows contain the step and error
text, with screenshots where available. `backend.log`, `browser.log` and
`identity.json` describe the isolated service. Static Check findings describe
the saved inputs. They carry no runtime qualification or CFD validation.
The runner exits nonzero for a failed workflow, an unexpected local request,
or recorded native execution in the isolated job registry.
