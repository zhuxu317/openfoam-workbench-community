# Supplemental Co-Pilot References

Load a Case, then use the paperclip beside the Co-Pilot message input to add
images or PDFs, or paste a screenshot directly into the message input with
Ctrl+V (Cmd+V on macOS). Clipboard images use the same upload validation;
ordinary text paste remains native. A loaded Case is required. Expand
**References** to select saved batches. Selected batches
are supplied with the next message or `/check`, and retained through the plan's
continuation/recovery requests. Deselecting does not delete the originals.
Switching Cases clears selection; saved batches can be selected again later.

Upload alone does not call an AI service. Sending a message with selected
references sends normalized images and extracted text to the selected provider.
Do not attach confidential drawings unless that provider is approved for them.
The upload is evidence, not a geometry change or permission to bypass validation.

## Current Support

The live browser upload regression can be run separately with
`PREPFOAM_RUN_REFERENCE_UPLOAD_TEST=1 npx playwright test tests/copilot-references-live.spec.js`
from `frontend/` against the existing development servers. It creates fresh
`reference-upload-test-*` and `reference-isolation-test-*` directories under
`data/cases/`, retains them for inspection, and does not call a model or solver.
It verifies actual clipboard PNG conversion/storage, saved-batch reload, Case
isolation and malformed PDF rejection without a partially saved batch. Browser
clipboard events are synthetic; native OS clipboard/VS Code host forwarding is
not covered. Other endpoints are intercepted to avoid unrelated mutations.

- PNG, JPEG, WebP and PDF; maximum 3 files per upload.
- Maximum 40 MiB/file and 80 MiB/upload batch.
- PDF: first 8 pages, scaled to at most 1600 pixels on the longest side.
  The list shows processed/total pages. Split a long document deliberately when
  later pages matter; do not assume the entire PDF was read.
- Images: at most 25 million decoded pixels; normalized RGB PNG, first frame
  only for animated inputs. Originals are retained.
- At most 3 selected batches and 24 total images/pages per request.
- Extracted text is limited to 40,000 characters across selected references.
  Scanned pages are supplied visually; this feature does not promise OCR.
- Codex CLI currently supports these reference turns. They use an explicitly
  ephemeral visual session, not the existing text-only shared App Server bridge.
  Unsupported providers are rejected rather than ignoring the images.

## Storage And Failure Behavior

Each successful upload receives a case-scoped ID beneath
`.prepfoam/copilot-references/`. Original files, normalized pages, conversion
metadata and hashes are stored in an independent batch. They do not replace
Freeform's existing `source_reference_*` inputs.

The server streams file reads, converts in a fresh staging directory and publishes
the batch only after every file succeeds. Failed staging is removed. Reads check
artifact hashes; changed, missing or corrupt references must be uploaded again.
Case path validation, ID checks and symlink rejection prevent normal request-level
traversal or cross-Case reference lookup. This is not a multi-tenant authorization
system: existing Workbench server/workspace access rules still apply.

The worker has resource limits and timeouts; timeout/cancellation cleanup targets
only its new process group. It is not a container security sandbox. Production
exposure of untrusted PDF decoders still requires an appropriate OS/container
isolation policy and request/concurrency quotas.

## Verification

Ordinary endpoint tests mock conversion and model response. Separate integration
checks exercise the actual converter and optional real model transport:

```sh
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_REFERENCE_PYTHON=/path/to/viz311/bin/python \
  micromamba run -n visioncfd python -m unittest tests.test_copilot_reference_worker -v

PYTHONDONTWRITEBYTECODE=1 PREPFOAM_RUN_REFERENCE_MODEL_TEST=1 \
  micromamba run -n visioncfd python -m unittest tests.test_copilot_references.ReferenceLiveModelTests -v
```

The second command uses real Codex quota. It uploads a synthetic 512-pixel image
through the endpoint, converts it, and checks the model's visual response. A
2-pixel preliminary test returned incorrect colors; model interpretation remains
fallible even when transport succeeds. Reference dimensions and engineering
claims require human review. No test image contains private Case information.
