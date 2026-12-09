'use client'

// Adapted from Animate UI Accordion (MIT) — https://animate-ui.com/docs/primitives/base-ui/accordion
// Built on Base UI. Prism keeps the smooth height change but drives it from Base UI's
// --accordion-panel-height variable in CSS, so the global reduced-motion rule removes it.
import { Accordion as AccordionPrimitive } from '@base-ui/react/accordion'
import { ChevronDown } from 'lucide-react'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Accordion({ className, ...props }: AccordionPrimitive.Root.Props): React.ReactElement {
  return <AccordionPrimitive.Root className={cn('prism-accordion', className)} data-slot="accordion" {...props} />
}

export function AccordionItem({ className, ...props }: AccordionPrimitive.Item.Props): React.ReactElement {
  return <AccordionPrimitive.Item className={cn('prism-accordion-item', className)} data-slot="accordion-item" {...props} />
}

export function AccordionTrigger({ className, children, ...props }: AccordionPrimitive.Trigger.Props): React.ReactElement {
  return (
    <AccordionPrimitive.Header className="prism-accordion-header">
      <AccordionPrimitive.Trigger className={cn('prism-accordion-trigger', className)} data-slot="accordion-trigger" {...props}>
        {children}
        <ChevronDown className="prism-accordion-chevron" aria-hidden="true" />
      </AccordionPrimitive.Trigger>
    </AccordionPrimitive.Header>
  )
}

export function AccordionPanel({ className, children, ...props }: AccordionPrimitive.Panel.Props): React.ReactElement {
  return (
    <AccordionPrimitive.Panel className="prism-accordion-panel" data-slot="accordion-panel" {...props}>
      <div className={cn('prism-accordion-content', className)}>{children}</div>
    </AccordionPrimitive.Panel>
  )
}
