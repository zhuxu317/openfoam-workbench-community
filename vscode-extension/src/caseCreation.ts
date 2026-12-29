import { promises as fs } from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'

import { isLoadableCaseRoot } from './caseDiscovery'


const RESERVED_CASE_ENTRIES = ['0', '0.orig', 'constant', 'system']
const PENDING_TEMPLATE_PATH = path.join('.prepfoam', 'pending-template.json')
const TUTORIAL_TEMPLATE_KIND = 'openfoam_tutorial_source'

const OPENFOAM_BANNER = String.raw`/*--------------------------------*- C++ -*----------------------------------*\
| =========                 |                                                 |
| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\    /   O peration     | Version:  v2206                                 |
|   \\  /    A nd           | Website:  www.openfoam.com                      |
|    \\/     M anipulation  |                                                 |
\*---------------------------------------------------------------------------*/`

function openfoamDictionary(objectName: string, body: string): string {
  return `${OPENFOAM_BANNER}
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      ${objectName};
}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

${body.trim()}

// ************************************************************************* //
`
}

const CONTROL_DICT = openfoamDictionary('controlDict', `
application     simpleFoam;

startFrom       startTime;

startTime       0;

stopAt          endTime;

endTime         1;

deltaT          0.001;

writeControl    timeStep;

writeInterval   100;

runTimeModifiable true;
`)

const FV_SCHEMES = openfoamDictionary('fvSchemes', `
ddtSchemes
{
    default     steadyState;
}

gradSchemes
{
    default     Gauss linear;
}

divSchemes
{
    default     none;
    div(phi,U)  bounded Gauss linearUpwind grad(U);
}

laplacianSchemes
{
    default     Gauss linear corrected;
}

interpolationSchemes
{
    default     linear;
}

snGradSchemes
{
    default     corrected;
}
`)

const FV_SOLUTION = openfoamDictionary('fvSolution', `
solvers
{
}

SIMPLE
{
    nNonOrthogonalCorrectors 0;
}
`)


export async function assertCaseCreationTargetEmpty(target: string): Promise<void> {
  for (const name of RESERVED_CASE_ENTRIES) {
    if (await fs.stat(path.join(target, name)).catch(() => undefined)) {
      throw new Error(`Cannot create a case because ${path.join(target, name)} already exists`)
    }
  }
}


export function assertTutorialWorkspaceTrusted(templateKind: string | undefined, trusted: boolean): void {
  if ([TUTORIAL_TEMPLATE_KIND, 'server_tutorial'].includes(templateKind || '') && !trusted) {
    throw new Error('Initializing from a server Tutorial requires a trusted VS Code workspace.')
  }
}


export async function createBlankCase(target: string): Promise<void> {
  await fs.mkdir(target, { recursive: true })
  await assertCaseCreationTargetEmpty(target)
  await fs.mkdir(path.join(target, '0'))
  await fs.mkdir(path.join(target, 'constant'))
  await fs.mkdir(path.join(target, 'system'))
  await Promise.all([
    fs.writeFile(path.join(target, 'system', 'controlDict'), CONTROL_DICT),
    fs.writeFile(path.join(target, 'system', 'fvSchemes'), FV_SCHEMES),
    fs.writeFile(path.join(target, 'system', 'fvSolution'), FV_SOLUTION),
  ])
}


export async function createCaseFromTemplate(target: string, template: string): Promise<void> {
  if (!(await isLoadableCaseRoot(template))) {
    throw new Error('Selected prepFOAM template is not a loadable OpenFOAM case')
  }
  await fs.mkdir(target, { recursive: true })
  await assertCaseCreationTargetEmpty(target)
  for (const name of RESERVED_CASE_ENTRIES) {
    const source = path.join(template, name)
    if (await fs.stat(source).catch(() => undefined)) {
      await fs.cp(source, path.join(target, name), { recursive: true, errorOnExist: true })
    }
  }
  const sourceBlock = path.join(template, 'system', 'blockMeshDict')
  const copiedBlock = path.join(target, 'system', 'blockMeshDict')
  const block = await fs.readFile(sourceBlock).catch(() => undefined)
  const blockFingerprint = block && await fs.stat(copiedBlock).catch(() => undefined)
    ? createHash('sha256').update(block).digest('hex')
    : undefined
  const pinnedPitzDaily = blockFingerprint === '6f1a530f010a4a97cd9feab14a37cf1579bfbfa44d223c6c5e47e79854a6a5f5'
  const version = template.split(path.sep).find((part) => /^OpenFOAM-v[0-9A-Za-z.]+$/i.test(part)) || 'unknown'
  const provenance = {
    schema_version: 1,
    ...(pinnedPitzDaily
      ? { template_id: 'openfoam-v2206-incompressible-simplefoam-pitzdaily' }
      : {}),
    source: pinnedPitzDaily ? 'openfoam-official-tutorial' : 'server-tutorial-copy',
    source_path: template,
    ...(blockFingerprint ? { source_blockmesh_sha256: blockFingerprint } : {}),
    openfoam_version: version,
    created_at: new Date().toISOString(),
    created_by: 'prepfoam-vscode',
  }
  const destination = path.join(target, '.prepfoam', 'tutorial-source.json')
  await fs.mkdir(path.dirname(destination), { recursive: true })
  await fs.writeFile(destination, `${JSON.stringify(provenance, null, 2)}\n`)
}


export async function writePendingTemplate(target: string, templateKey: string): Promise<void> {
  if (templateKey !== 'ai_freeform') throw new Error(`Unsupported pending template: ${templateKey}`)
  const marker = path.join(target, PENDING_TEMPLATE_PATH)
  await fs.mkdir(path.dirname(marker), { recursive: true })
  await fs.writeFile(marker, `${JSON.stringify({ templateKey }, null, 2)}\n`)
}


export async function readPendingTemplate(target: string): Promise<string | undefined> {
  const marker = path.join(target, PENDING_TEMPLATE_PATH)
  try {
    const payload = JSON.parse(await fs.readFile(marker, 'utf8')) as { templateKey?: unknown }
    return payload.templateKey === 'ai_freeform' ? payload.templateKey : undefined
  } catch {
    return undefined
  }
}


export async function clearPendingTemplate(target: string): Promise<void> {
  await fs.unlink(path.join(target, PENDING_TEMPLATE_PATH)).catch(() => undefined)
}
