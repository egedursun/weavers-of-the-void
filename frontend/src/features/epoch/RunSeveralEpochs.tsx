import { useId, useState } from 'react'
import { ChevronDown, FastForward } from 'lucide-react'
import { toast } from 'sonner'
import { formatDuration, plural } from '@/lib/units'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { FieldTile } from '@/components/domain'
import { Label, Muted, Text } from '@/components/typography'
import { useRunEpochs } from './api'
import {
  FEWEST_EPOCHS_IN_A_RUN,
  MOST_EPOCHS_IN_A_RUN,
  QUICK_EPOCH_RUNS,
  epochCount,
} from './epochRun'

const WHOLE_RANGE = `whole number from ${FEWEST_EPOCHS_IN_A_RUN} to ${MOST_EPOCHS_IN_A_RUN}`
const RANGE_HINT = `A ${WHOLE_RANGE}.`
const RANGE_REFUSAL = `Choose a ${WHOLE_RANGE}`

type RunSeveralEpochsProps = {
  size?: 'sm' | 'default'
  halfEpoch: number | null
  averageSeconds: number | null
}

export function RunSeveralEpochs({
  size = 'default',
  halfEpoch,
  averageSeconds,
}: RunSeveralEpochsProps) {
  const run = useRunEpochs()
  const fieldId = useId()
  const hintId = useId()
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(String(QUICK_EPOCH_RUNS[0]))
  const count = epochCount(text)
  const invalid = text.trim() !== '' && count === null
  const picked = QUICK_EPOCH_RUNS.find((value) => String(value) === text.trim())

  const start = () => {
    if (count === null || run.isPending) return
    run.mutate(count, {
      onSuccess: () => {
        setOpen(false)
        toast.success(`${plural(count, 'epoch')} begin, one after another`)
      },
      onError: (error) => toast.error(error.message),
    })
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          size={size === 'sm' ? 'icon-sm' : 'icon'}
          aria-label='Run several epochs'
        >
          <ChevronDown />
        </Button>
      </PopoverTrigger>
      <PopoverContent align='end' className='flex w-80 min-w-0 flex-col gap-3'>
        <div className='flex min-w-0 flex-col gap-0.5'>
          <Label variant='overline'>Run several epochs</Label>
          <Muted variant='caption'>
            Each epoch begins when the last one ends. Stop ends the run at a
            safe point, and the epochs already run stay.
          </Muted>
        </div>
        <ToggleGroup
          type='single'
          variant='outline'
          size='sm'
          value={picked === undefined ? '' : String(picked)}
          onValueChange={(next) => {
            if (next) setText(next)
          }}
          aria-label='Quick choice of epochs'
        >
          {QUICK_EPOCH_RUNS.map((value) => (
            <ToggleGroupItem
              key={value}
              value={String(value)}
              aria-label={plural(value, 'epoch')}
            >
              {value}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <FieldTile id={fieldId} label='Epochs to run'>
          <Input
            id={fieldId}
            act={run}
            type='number'
            inputMode='numeric'
            min={FEWEST_EPOCHS_IN_A_RUN}
            max={MOST_EPOCHS_IN_A_RUN}
            step={1}
            value={text}
            aria-invalid={invalid || undefined}
            aria-describedby={hintId}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                start()
              }
            }}
          />
          <Text
            id={hintId}
            variant='caption'
            tone={invalid ? 'destructive' : 'muted'}
            role={invalid ? 'alert' : undefined}
          >
            {invalid ? `${RANGE_REFUSAL}.` : RANGE_HINT}
          </Text>
        </FieldTile>
        {halfEpoch !== null && (
          <Muted variant='caption'>
            {`Epoch ${halfEpoch} was interrupted; it resumes first and counts as the first of them.`}
          </Muted>
        )}
        <Button
          act={run}
          disabled={count === null}
          disabledReason={RANGE_REFUSAL}
          onClick={start}
        >
          <FastForward />
          {count === null ? 'Run the epochs' : `Run ${plural(count, 'epoch')}`}
        </Button>
        {count !== null && averageSeconds !== null && (
          <Muted variant='caption'>
            {`About ${formatDuration(averageSeconds * count)} at the recent pace; later epochs take longer as the world grows.`}
          </Muted>
        )}
      </PopoverContent>
    </Popover>
  )
}
