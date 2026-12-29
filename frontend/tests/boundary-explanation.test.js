import test from 'node:test'
import assert from 'node:assert/strict'
import { boundaryImagePath, inletExplanationMarkdown } from '../src/utils/boundaryExplanation.js'

const definition = { field: 'U', direction: 'positive_x', spatial_profile: 'parabolic_y',
  temporal_profile: 'table', origin_y_m: 0, height_m: 0.04,
  time_values_s_mps: [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]] }

test('seeded inlet description derives each time interval and parabolic relation', () => {
  const text = inletExplanationMarkdown(definition)
  assert.match(text, /\*\*0-0.01 s\*\*: zero/)
  assert.match(text, /\*\*0.01-0.02 s\*\*: linear ramp to mean \*\*0.02 m\/s\*\*/)
  assert.match(text, /After \*\*0.02 s\*\*: hold \*\*0.02 m\/s\*\*/)
  assert.equal(text.match(/hold/g).length, 1)
  assert.match(text, /1.5 times the mean/)
  assert.equal(inletExplanationMarkdown({ ...definition, direction: 'negative_x' }), '')
})
test('compact schedules preserve decreasing and multiple ramps without duplicate final holds', () => {
  const text = inletExplanationMarkdown({ ...definition, time_values_s_mps: [[0, 0.03], [0.01, 0.01], [0.02, 0.02], [0.04, 0.02]] })
  assert.match(text, /0-0.01 s.*linear decrease from \*\*0.03 m\/s\*\* to mean \*\*0.01 m\/s\*\*/)
  assert.match(text, /0.01-0.02 s.*linear ramp to mean \*\*0.02 m\/s\*\*/)
  assert.equal(text.match(/hold/g).length, 1)
  const finalRamp = inletExplanationMarkdown({ ...definition, time_values_s_mps: [[0, 0], [0.01, 0.02], [0.02, 0]] })
  assert.match(finalRamp, /linear decrease to mean \*\*0 m\/s\*\*; after \*\*0.02 s\*\*: hold \*\*0 m\/s\*\*/)
})
test('arbitrary schedules are not compressed into one invented ramp', () => {
  const text = inletExplanationMarkdown({ ...definition, time_values_s_mps: [[0, 0], [1, 0.2], [2, 0.1], [3, 0.3], [4, 0.2]] })
  assert.match(text, /Piecewise-linear table: \*\*5 samples\*\*/)
  assert.match(text, /0.1|0 and 0.3/)
  assert.doesNotMatch(text, /ramps linearly/)
  const constant = inletExplanationMarkdown({ ...definition, spatial_profile: 'uniform', temporal_profile: 'constant', time_values_s_mps: [[0, 0.012]] })
  assert.match(constant, /Constant mean speed: \*\*0.012 m\/s/)
  assert.match(constant, /peak equals the mean/)
})
test('Markdown image paths only admit controlled app rasters and gallery covers', () => {
  for (const path of ['/assets/rack-abc.png', '/src/assets/real-examples/rack.png', '/api/case/gallery/cover/user_case_0123456789abcdef?v=abc123'])
    assert.equal(boundaryImagePath(path), path)
  for (const path of ['file:///etc/passwd', 'https://example.com/image.png', '//evil/image.png',
    '/assets/../image.png', '/assets/%2e%2e/image.png', '/src/assets/rack.svg', 'data:image/png;base64,AAAA',
    '/api/case/input?path=/etc/passwd', '/api/case/gallery/cover/not-managed', '/assets/a.png?secret=yes'])
    assert.equal(boundaryImagePath(path), '')
})
