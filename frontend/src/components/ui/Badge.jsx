import { cn } from '@/lib/utils'

const badgeVariants = {
  default: 'bg-primary text-primary-foreground',
  secondary: 'bg-secondary text-secondary-foreground',
  destructive: 'bg-destructive text-destructive-foreground shadow-[0_0_8px_rgba(239,68,68,0.2)]',
  outline: 'border border-border bg-transparent text-foreground',
  success: 'bg-success-bg text-success shadow-[0_0_8px_rgba(34,197,94,0.2)]',
  warning: 'bg-warning-bg text-warning',
}

function Badge({ className, variant = 'default', children, ...props }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium transition-colors',
        badgeVariants[variant],
        className
      )}
      {...props}
    >
      {children}
    </span>
  )
}

export { Badge, badgeVariants }
