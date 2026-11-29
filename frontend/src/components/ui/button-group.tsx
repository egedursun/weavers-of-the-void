import * as React from 'react'
import { cn } from '@/lib/utils'

function ButtonGroup({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      role='group'
      data-slot='button-group'
      className={cn(
        'joined-controls inline-flex max-w-full min-w-0 items-stretch gap-px',
        className
      )}
      {...props}
    />
  )
}

export { ButtonGroup }
