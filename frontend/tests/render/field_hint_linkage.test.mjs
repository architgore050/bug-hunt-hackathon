// Render tests for the shared Field scaffold's describedby linkage: the hint
// and error text Field renders must be reachable from the control they
// describe (aria-describedby tied to ids derived from the control id), a
// control's own aria-describedby (a longer page-level note) must survive, a
// control beside sibling elements must still be tied (the Challenges upload
// form's input + datalist pair), and a field without hint or error must
// render the control untouched; the control's element identity must survive
// the invalid-to-valid transition (its key may not depend on whether a
// description is showing).

import { test } from 'node:test'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { startHarness, assert } from './harness.mjs'

/** Depth-first search for the element whose props.id matches, through arrays and nested children. */
function findControl(node, id) {
  if (Array.isArray(node)) {
    for (const child of node) {
      const hit = findControl(child, id)
      if (hit) return hit
    }
    return null
  }
  if (node === null || node === undefined || typeof node !== 'object' || !('props' in node)) return null
  if (node.props && node.props.id === id) return node
  return findControl(node.props.children, id)
}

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
    // (Challenges' upload form renders exactly this shape - with keyless
    // children, which is why none are given here either).
    const html = renderToString(
      createElement(
        Field,
        { label: 'Challenge version id', htmlFor: 'f-ch-id', hint: 'Prefilled after creation; known ids kept in this browser.' },
        createElement('input', { id: 'f-ch-id', className: 'input mono-input', list: 'known-ch-ids' }),
        createElement('datalist', { id: 'known-ch-ids' }, createElement('option', { value: 'abc' })),
      ),
    )
    assert.ok(html.includes('id="f-ch-id-hint"'), 'the hint div carries an id derived from the control id')
    assert.ok(
      html.includes('aria-describedby="f-ch-id-hint"'),
      'the control is described by the hint text even beside a sibling element',
    )
    // The sibling datalist itself must stay undescribed. Assert against the
    // rendered datalist element's own opening tag instead of grepping the
    // whole markup for a describedby value that merely fails to start with
    // the datalist id: an implementation that attached the hint id to the
    // datalist would sail through the weaker check.
    const datalistTag = /<datalist\b[^>]*>/.exec(html)
    assert.ok(datalistTag, 'the sibling datalist element is rendered')
    assert.ok(
      datalistTag[0].includes('id="known-ch-ids"'),
      'the matched opening tag is the known-ids datalist itself',
    )
    assert.ok(
      !/\baria-describedby\b/.test(datalistTag[0]),
      'the sibling datalist element carries no aria-describedby of its own',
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

test('Field preserves the control element identity across the invalid-to-valid transition', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    // FlagPanel's Category field (frontend/src/components/workspace/FlagPanel.tsx):
    // a select inside the select-wrap pattern with a dynamic validation error
    // and no permanent hint. Blur it -> the error appears; pick a category ->
    // the error clears. React reconciles by type + key, so the select stays
    // mounted in place across that transition exactly when its key does not
    // change between the described and the undescribed render - a key that
    // appears and disappears with the description remounts the control and
    // the focused select loses focus the moment the error clears.
    // renderToString cannot observe remounts, so the component (a pure
    // function, no hooks) is invoked directly and its element tree inspected.
    const children = () =>
      createElement(
        'div',
        { className: 'select-wrap' },
        createElement('select', { id: 'flag-category-0', className: 'select' }, createElement('option', { value: '' }, 'Select category')),
      )
    const invalid = Field({
      label: 'Category', htmlFor: 'flag-category-0', required: true,
      error: 'Select a category.', children: children(),
    })
    const valid = Field({
      label: 'Category', htmlFor: 'flag-category-0', required: true,
      error: null, children: children(),
    })
    const invalidControl = findControl(invalid, 'flag-category-0')
    const validControl = findControl(valid, 'flag-category-0')
    assert.ok(invalidControl, 'the select element exists in the invalid state')
    assert.ok(validControl, 'the select element exists in the valid state')
    assert.ok(
      invalidControl.props['aria-describedby'] === 'flag-category-0-error',
      'the invalid state ties the error text to the select',
    )
    assert.ok(
      validControl.props['aria-describedby'] === undefined,
      'the valid state leaves the select undescribed',
    )
    assert.equal(
      validControl.key, invalidControl.key,
      'the select keeps the same key in both states, so React reconciles it in place instead of remounting it',
    )
    assert.equal(
      invalidControl.key, 'flag-category-0',
      'the stable key is the control id (the fallback for keyless production controls)',
    )
  } finally {
    await stop()
  }
})

test('Field preserves a keyless control beside a sibling across the invalid-to-valid transition', async () => {
  const { load, stop } = await startHarness()
  try {
    const { Field } = await load('/src/ui/components.tsx')
    // The Challenges upload form's shape: the input and datalist arrive as a
    // keyless sibling pair. Same invariant as the select-wrap case above: the
    // key on the control (synthesized from its id - the production fallback)
    // must not change when the description appears or clears. Both states are
    // also rendered through renderToString with console.error captured: the
    // rebuilt array must stay clear of React's dev-mode unique-key warning.
    const children = () => [
      createElement('input', { id: 'f-ch-id', className: 'input mono-input', list: 'known-ch-ids' }),
      createElement('datalist', { id: 'known-ch-ids' }, createElement('option', { value: 'abc' })),
    ]
    const invalidControl = findControl(Field({
      label: 'Challenge version id', htmlFor: 'f-ch-id',
      error: 'Enter the version id.', children: children(),
    }), 'f-ch-id')
    const validControl = findControl(Field({
      label: 'Challenge version id', htmlFor: 'f-ch-id', error: null, children: children(),
    }), 'f-ch-id')
    assert.ok(invalidControl && validControl, 'the input element exists in both states')
    assert.ok(
      invalidControl.props['aria-describedby'] === 'f-ch-id-error',
      'the invalid state ties the error text to the input',
    )
    assert.equal(
      validControl.key, invalidControl.key,
      'the input keeps the same key in both states, so React reconciles it in place instead of remounting it',
    )
    assert.equal(invalidControl.key, 'f-ch-id', 'the keyless control falls back to its id as the stable key')

    const warnings = []
    const originalError = console.error
    console.error = (...args) => warnings.push(args.map(String).join(' '))
    try {
      // The pair is handed over as createElement VARARGS, the way this file's
      // other multi-child renders (and production JSX, both runtimes) pass
      // static children: React pre-validates varargs/jsxs children, while a
      // hand-built children-prop array is a dynamic array whose keyless
      // members (the datalist sibling) warn by design - the pin here is the
      // pair the scaffold rebuilds, not React's rules for dynamic arrays.
      const invalidHtml = renderToString(createElement(
        Field,
        { label: 'Challenge version id', htmlFor: 'f-ch-id', error: 'Enter the version id.' },
        ...children(),
      ))
      const validHtml = renderToString(createElement(
        Field,
        { label: 'Challenge version id', htmlFor: 'f-ch-id', error: null },
        ...children(),
      ))
      assert.ok(invalidHtml.includes('aria-describedby="f-ch-id-error"'), 'the rendered invalid state ties the error')
      assert.ok(validHtml.includes('id="f-ch-id"'), 'the rendered valid state still renders the input')
    } finally {
      console.error = originalError
    }
    assert.equal(warnings.length, 0, `no React dev-mode key warnings for the pair: ${warnings.join(' | ')}`)
  } finally {
    await stop()
  }
})
