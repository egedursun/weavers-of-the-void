import { jobRecord, worldState } from '@/test-utils/fixtures'
import { failure } from '@/test-utils/mockServer'
import { renderScreen } from '@/test-utils/renderScreen'
import { describe, expect, it } from 'vitest'
import { userEvent } from 'vitest/browser'
import { CompleteEpochButton } from './CompleteEpochButton'
import { epochCount, plannedEpochs, seriesPlace } from './epochRun'

const ESTIMATE = {
  samples: 5,
  average_epoch_seconds: 600,
  running: false,
  overrun: false,
}

const IDLE = {
  'GET /api/state': worldState(),
  'GET /api/epochs/current/estimate': ESTIMATE,
  'GET /api/jobs': [],
}

async function openMenu(routes: Record<string, unknown> = {}) {
  const rendered = await renderScreen(<CompleteEpochButton />, {
    ...IDLE,
    'POST /api/epochs/run': { job_id: 'series-1' },
    ...routes,
  })
  const chevron = rendered.screen.getByRole('button', {
    name: 'Run several epochs',
  })
  await expect.element(chevron).toBeEnabled()
  await chevron.click()
  return rendered
}

describe('epoch count', () => {
  it('takes a whole number from 2 to 100 and nothing else', () => {
    expect(['2', '3', ' 10 ', '100', '05'].map(epochCount)).toEqual([
      2, 3, 10, 100, 5,
    ])
    expect(
      ['', '1', '0', '101', '-4', '2.5', '1e2', 'ten', '+3', ' '].map(
        epochCount
      )
    ).toEqual([null, null, null, null, null, null, null, null, null, null])
  })

  it('reads a series only from a running job that plans more than one epoch', () => {
    expect(plannedEpochs(jobRecord({ params: { epochs: 5 } }) as never)).toBe(5)
    expect(plannedEpochs(jobRecord() as never)).toBeNull()
    expect(
      plannedEpochs(jobRecord({ params: { epochs: 1 } }) as never)
    ).toBeNull()
    expect(
      plannedEpochs(jobRecord({ params: { epochs: '5' } }) as never)
    ).toBeNull()
    expect(
      seriesPlace(
        jobRecord({
          params: { epochs: 5 },
          stage: 'Epoch 2 of 5 · Fate',
        }) as never
      )
    ).toBe('Epoch 2 of 5')
    expect(seriesPlace(jobRecord({ params: { epochs: 5 } }) as never)).toBe(
      'Epoch 1 of 5'
    )
    expect(
      seriesPlace(jobRecord({ stage: 'Epoch 2 of 5' }) as never)
    ).toBeNull()
  })
})

describe('run several epochs', () => {
  it('opens beside the epoch button with quick choices and runs the chosen count', async () => {
    const { screen, server } = await openMenu()
    await expect
      .element(screen.getByText('Run several epochs'))
      .toBeInTheDocument()
    await expect
      .element(screen.getByText('A whole number from 2 to 100.'))
      .toBeInTheDocument()
    for (const count of [3, 5, 10])
      await expect
        .element(screen.getByRole('radio', { name: `${count} epochs` }))
        .toBeInTheDocument()
    await screen.getByRole('radio', { name: '5 epochs' }).click()
    await expect
      .element(screen.getByRole('spinbutton', { name: 'Epochs to run' }))
      .toHaveValue(5)
    await expect
      .element(
        screen.getByText('About 50 min at the recent pace', { exact: false })
      )
      .toBeInTheDocument()
    await screen.getByRole('button', { name: 'Run 5 epochs' }).click()
    await expect
      .element(screen.getByText('5 epochs begin, one after another'))
      .toBeInTheDocument()
    expect(
      server.callsTo('POST /api/epochs/run').map((call) => call.body)
    ).toEqual([{ epochs: 5 }])
    expect(server.callsTo('POST /api/epochs/current/complete')).toHaveLength(0)
  })

  it('runs any typed count from 2 to 100, also with Enter', async () => {
    const { screen, server } = await openMenu()
    const field = screen.getByRole('spinbutton', { name: 'Epochs to run' })
    await field.fill('100')
    await expect
      .element(screen.getByRole('button', { name: 'Run 100 epochs' }))
      .toBeEnabled()
    await field.fill('42')
    await field.click()
    await userEvent.keyboard('{Enter}')
    await expect
      .element(screen.getByText('42 epochs begin, one after another'))
      .toBeInTheDocument()
    expect(
      server.callsTo('POST /api/epochs/run').map((call) => call.body)
    ).toEqual([{ epochs: 42 }])
  })

  it('refuses a count outside 2 to 100 with a reason and sends nothing', async () => {
    const { screen, server } = await openMenu()
    const field = screen.getByRole('spinbutton', { name: 'Epochs to run' })
    for (const typed of ['1', '101', '0', '2.5']) {
      await field.fill(typed)
      await expect
        .element(screen.getByRole('alert'))
        .toHaveTextContent('Choose a whole number from 2 to 100.')
      const run = screen.getByRole('button', { name: 'Run the epochs' })
      await expect.element(run).toHaveAttribute('aria-disabled', 'true')
      await expect
        .element(run)
        .toHaveAttribute(
          'aria-description',
          'Choose a whole number from 2 to 100'
        )
      await run.click({ force: true })
      await field.click()
      await userEvent.keyboard('{Enter}')
    }
    await field.fill('')
    await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: 'Run the epochs' }))
      .toHaveAttribute('aria-disabled', 'true')
    expect(server.callsTo('POST /api/epochs/run')).toHaveLength(0)
  })

  it('says a half epoch resumes first and counts as the first', async () => {
    const { screen } = await openMenu({
      'GET /api/state': worldState({ half_epoch: { epoch: 3, phase: 4 } }),
    })
    await expect
      .element(
        screen.getByText(
          'Epoch 3 was interrupted; it resumes first and counts as the first of them.'
        )
      )
      .toBeInTheDocument()
  })

  it('shows a refusal from the server and keeps the choice open', async () => {
    const { screen, server } = await openMenu({
      'POST /api/epochs/run': failure(409, 'An epoch is already running.'),
    })
    await screen.getByRole('button', { name: 'Run 3 epochs' }).click()
    await expect
      .element(screen.getByText('An epoch is already running.'))
      .toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: 'Run 3 epochs' }))
      .toBeInTheDocument()
    expect(server.callsTo('POST /api/epochs/run')).toHaveLength(1)
  })

  it('names the epoch of a running series and blocks another with a reason', async () => {
    const { screen } = await renderScreen(<CompleteEpochButton />, {
      'GET /api/state': worldState({ epoch_running: true }),
      'GET /api/epochs/current/estimate': ESTIMATE,
      'GET /api/jobs': [
        jobRecord({
          params: { epochs: 5, label: '5 epochs in a row' },
          stage: 'Epoch 2 of 5 · Fate and the chronicler',
        }),
      ],
    })
    await expect
      .element(screen.getByRole('button', { name: 'Running · Epoch 2 of 5' }))
      .toHaveAttribute('aria-disabled', 'true')
    await expect
      .element(screen.getByRole('button', { name: 'Run several epochs' }))
      .toHaveAttribute('aria-description', 'Wait until the running epoch ends')
  })

  it('keeps the several-epochs control in place, disabled with a reason, without a world', async () => {
    const { screen } = await renderScreen(<CompleteEpochButton />, {
      ...IDLE,
      'GET /api/state': worldState({ world: null }),
    })
    await expect
      .element(screen.getByRole('button', { name: 'Run several epochs' }))
      .toHaveAttribute(
        'aria-description',
        'Create a world before completing an epoch'
      )
  })
})
