# Your first channel

You can try the first two steps without OpenFOAM, Codex or a server.
Open `frontend/public/demos.html` from the extracted project and choose **Channel flow**.
If Workbench is running, use the inlet slider on an empty Project.

## 1. Change the speed

The channel cross-section is 40 × 10 mm. At **0.020 m/s**, the estimated
flow is **0.48 L/min**. Move the slider one step to **0.025 m/s** and look
for **0.60 L/min**. The arrows get longer. The calculation uses a uniform
inlet, with flow equal to area times normal speed. It does not create a Case.

## 2. Compare three recorded runs

In **Parameter study**, set the minimum outlet flow to 0.45 L/min.
DP2 has the lowest pressure drop among the eligible designs. Raise the limit
to 0.60 L/min and DP3 wins. At 0.80 L/min none qualify.
These [recorded runs](docs/engineering/PARAMETER_STUDIES.md#channel-flow-acceptance)
used a 6,144-cell grid. Moving the slider only filters the three rows.

## 3. Review a plan and prepare a working copy

Open **Project → Start a plan**. Expand **Compare three recorded channel runs**.
Choose DP2 to preview 0.48 L/min. The plan uses mm and L/min. Review it,
confirm a version and prepare a case. Verify that the 0.020 m/s inlet faces
+X. Creating a copy and adopting its parameters are separate steps.

Save the reviewed plan in the new copy. Under **FOAM**, inspect which files
would change. The channel path updates teaching settings first. A matching
baseline may have no changes. See [the project walkthrough](docs/PROJECT_FIRST.md)
for the three new 576-cell startup samples and their measurement window.

## 4. Alternative route from a template

1. [Start the local app](README.md#installation). Choose **Browse only** if
   you have no runtime. Choose **Templates → Starter Templates → Channel flow**.
2. Give the case a new name, review the template and confirm **Create Case**.
   This writes a working copy. The demo slider does not set its inlet.
3. Open the analysis workspace. Check the 300 × 40 × 10 mm domain, the
   inlet and the outlet. The initial 24 × 12 × 2 grid is an estimate of
   576 cells. A mesh preview alone does not create a mesh.
4. Use **Load Case** to reopen the saved copy. If a name is taken, choose
   another name. Never replace a previous run to follow this exercise.

## 5. Continue when a runtime is ready

For the fixed teaching workflow, verify the supported stock v2206 installation
and execution permissions. Review and apply native inputs separately, then
generate and check the mesh. Start a solver only after reviewing the run limits.
Saved output, a successful mesh check and convergence answer different questions.
See [support boundaries](docs/SUPPORT.md) and [deployment](docs/DEPLOYMENT_LINUX.md).
