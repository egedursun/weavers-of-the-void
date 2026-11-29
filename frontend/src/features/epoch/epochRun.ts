import { type Job } from './api'

export const FEWEST_EPOCHS_IN_A_RUN = 2
export const MOST_EPOCHS_IN_A_RUN = 100
export const QUICK_EPOCH_RUNS = [3, 5, 10] as const

const WHOLE_NUMBER = /^\d+$/

export function epochCount(text: string): number | null {
  const trimmed = text.trim()
  if (!WHOLE_NUMBER.test(trimmed)) return null
  const value = Number(trimmed)
  return value >= FEWEST_EPOCHS_IN_A_RUN && value <= MOST_EPOCHS_IN_A_RUN
    ? value
    : null
}

export function plannedEpochs(job: Job): number | null {
  const value = job.params.epochs
  return typeof value === 'number' && Number.isInteger(value) && value > 1
    ? value
    : null
}

export function seriesPlace(job: Job): string | null {
  const planned = plannedEpochs(job)
  if (planned === null) return null
  const place = job.stage?.split(' · ')[0]
  return place && place.startsWith('Epoch ') ? place : `Epoch 1 of ${planned}`
}
