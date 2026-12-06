// Render tests for the shared Field scaffold's describedby linkage: the hint
// and error text Field renders must be reachable from the control they
// describe (aria-describedby tied to ids derived from the control id), a
// control's own aria-describedby (a longer page-level note) must survive, a
// control beside sibling elements must still be tied (the Challenges upload
// form's input + datalist pair), and a field without hint or error must
// render the control untouched.

import { test } from 'node:test'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { startHarness, assert } from './harness.mjs'

test('Field ties its hint and error text to the control via aria-describedby', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    const html = renderToString(
      createElement(
        Field,
        { label: 'Points', htmlFor: 'f-points', hint: 'Positive adds, negative subtracts.', error: 'Enter a number.' },
        createElement('input', { id: 'f-points', className: 'input mono', type: 'number' }),
      ),
    )
    assert.ok(html.includes('id="f-points-hint"'), 'the hint div carries an id derived from the control id')
    assert.ok(html.includes('id="f-points-error"'), 'the error div carries an id derived from the control id')
    assert.ok(
      html.includes('aria-describedby="f-points-hint f-points-error"'),
      'the control is described by both the hint text and the error text',
    )
  } finally {
    await stop()
  }
})

test('Field ties its hint to a wrapped control (the select-wrap pattern)', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    const html = renderToString(
      createElement(
        Field,
        { label: 'Claimed severity', htmlFor: 'f-severity', hint: 'Optional; scoring uses ground truth.' },
        createElement(
          'div',
          { className: 'select-wrap' },
          createElement(
            'select',
            { id: 'f-severity', className: 'select' },
            createElement('option', { value: 'major' }, 'major'),
            createElement('option', { value: 'minor' }, 'minor'),
          ),
        ),
      ),
    )
    assert.ok(html.includes('id="f-severity-hint"'), 'the hint div carries an id derived from the control id')
    assert.ok(
      html.includes('aria-describedby="f-severity-hint"'),
      'the wrapped select, not the wrapper div, is described by the hint text',
    )
    assert.ok(
      !html.includes('<div class="select-wrap" aria-describedby'),
      'the wrapper div never carries the describedby meant for the select inside it',
    )
  } finally {
    await stop()
  }
})

test('Field keeps a control-provided aria-describedby and only extends it', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')

    // No hint or error on the field: the control's own note stays exactly as
    // the caller wrote it, with no scaffold id appended.
    const plain = renderToString(
      createElement(
        Field,
        { label: 'Filter by email', htmlFor: 'f-email' },
        createElement('input', { id: 'f-email', type: 'search', 'aria-describedby': 'roster-note' }),
      ),
    )
    assert.ok(
      plain.includes('aria-describedby="roster-note"'),
      'a control without hint or error keeps its own aria-describedby untouched',
    )

    // With a hint, the scaffold appends its hint id after the caller's note
    // instead of replacing it.
    const withHint = renderToString(
      createElement(
        Field,
        { label: 'Filter by email', htmlFor: 'f-email', hint: 'Matches a fragment of the email.' },
        createElement('input', { id: 'f-email', type: 'search', 'aria-describedby': 'roster-note' }),
      ),
    )
    assert.ok(
      withHint.includes('aria-describedby="roster-note f-email-hint"'),
      'a hint extends the existing aria-describedby instead of clobbering it',
    )

    // A caller note that already names the scaffold's own hint id is not
    // duplicated in the merged attribute.
    const deduped = renderToString(
      createElement(
        Field,
        { label: 'Filter by email', htmlFor: 'f-email', hint: 'Matches a fragment of the email.' },
        createElement('input', { id: 'f-email', type: 'search', 'aria-describedby': 'f-email-hint' }),
      ),
    )
    const dedupedBy = /aria-describedby="([^"]*)"/.exec(deduped)
    assert.ok(dedupedBy, 'the control carries an aria-describedby')
    assert.equal(
      dedupedBy?.[1],
      'f-email-hint',
      'a token the caller already listed collapses instead of repeating',
    )
  } finally {
    await stop()
  }
})

test('Field ties its hint to a control beside a sibling (the input + datalist pair)', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    // Two JSX children hand Field an ARRAY; the regression this pins is that
    // the array shape must not silently drop the describedby linkage
    // (Challenges' upload form renders exactly this shape).
    const html = renderToString(
      createElement(
        Field,
        { label: 'Challenge version id', htmlFor: 'f-ch-id', hint: 'Prefilled after creation; known ids kept in this browser.' },
        createElement('input', { key: 'ctl', id: 'f-ch-id', className: 'input mono-input', list: 'known-ch-ids' }),
        createElement('datalist', { key: 'known', id: 'known-ch-ids' }, createElement('option', { value: 'abc' })),
      ),
    )
    assert.ok(html.includes('id="f-ch-id-hint"'), 'the hint div carries an id derived from the control id')
    assert.ok(
      html.includes('aria-describedby="f-ch-id-hint"'),
      'the control is described by the hint text even beside a sibling element',
    )
    assert.ok(
      !html.includes('aria-describedby="known-ch-ids'),
      'the sibling datalist never receives the control describedby meant for the input',
    )
  } finally {
    await stop()
  }
})

test('Field without hint or error injects no aria-describedby', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    const html = renderToString(
      createElement(
        Field,
        { label: 'Email', htmlFor: 'f-plain', required: true },
        createElement('input', { id: 'f-plain', className: 'input mono', type: 'email' }),
      ),
    )
    assert.ok(!html.includes('aria-describedby'), 'no describedby is injected when there is nothing to describe')
  } finally {
    await stop()
  }
})
