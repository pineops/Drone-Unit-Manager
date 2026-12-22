/**
 * Toast notification system with auto-dismiss and type-based styling.
 * Renders floating notifications in the bottom-right corner of the viewport.
 */
import React, { createContext, useContext, useState, useCallback, useMemo, useRef, useEffect } from 'react'
import { X, CheckCircle, AlertTriangle, Info, XCircle } from 'lucide-react'

const ToastContext = createContext()

/**
 * Hook to access toast notification methods.
 * @returns {{ success: Function, error: Function, warning: Function, info: Function }}
 */
export function useToast() {
  return useContext(ToastContext)
}

/**
 * Provides toast notification functionality to the component tree.
 * Manages a stack of toast messages with automatic timeout removal.
 * @param {Object} props
 * @param {React.ReactNode} props.children - Child components.
 * @returns {JSX.Element}
 */
export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const timeoutRef = useRef({})

  useEffect(() => {
    // The timer map is one object for the provider's lifetime (entries are
    // added and removed, the object is never replaced), so this is the map the
    // cleanup will see.
    const timers = timeoutRef.current
    return () => {
      Object.values(timers).forEach(clearTimeout)
    }
  }, [])

  /**
   * Remove a toast by its ID and clear its timeout.
   * @param {number} id - Toast identifier.
   */
  const removeToast = useCallback((id) => {
    clearTimeout(timeoutRef.current[id])
    delete timeoutRef.current[id]
    setToasts(prev => prev.filter(t => t.id !== id))
  }, [])

  /**
   * Add a new toast notification to the stack.
   * @param {string} message - Text to display.
   * @param {'info'|'success'|'warning'|'error'} [type='info'] - Toast severity.
   * @param {number} [duration=5000] - Auto-dismiss delay in ms (0 to persist).
   */
  const addToast = useCallback((message, type = 'info', duration = 5000) => {
    const id = Date.now()
    setToasts(prev => [...prev, { id, message, type }])
    if (duration > 0) {
      timeoutRef.current[id] = setTimeout(() => removeToast(id), duration)
    }
  }, [removeToast])

  const toast = useMemo(() => ({
    success: (msg) => addToast(msg, 'success'),
    error: (msg) => addToast(msg, 'error'),
    warning: (msg) => addToast(msg, 'warning'),
    info: (msg) => addToast(msg, 'info'),
  }), [addToast])

  const icons = { success: CheckCircle, error: XCircle, warning: AlertTriangle, info: Info }
  const colors = {
    success: 'bg-green-500/10 border-green-500/30 text-green-400',
    error: 'bg-red-500/10 border-red-500/30 text-red-400',
    warning: 'bg-amber-500/10 border-amber-500/30 text-amber-400',
    info: 'bg-blue-500/10 border-blue-500/30 text-blue-400',
  }

  return (
    <ToastContext.Provider value={toast}>
      {children}
      {/* A polite live region, so screen readers announce each toast; an error
          toast is an alert and interrupts. */}
      <div aria-live="polite" className="fixed bottom-4 right-4 z-[100] flex flex-col gap-2 max-w-sm">
        {toasts.map(t => {
          const Icon = icons[t.type]
          return (
            <div key={t.id} role={t.type === 'error' ? 'alert' : undefined}
              className={`flex items-start gap-3 px-4 py-3 rounded-lg border ${colors[t.type]} shadow-lg animate-in slide-in-from-right`}>
              <Icon className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
              <p className="text-sm flex-1">{t.message}</p>
              <button onClick={() => removeToast(t.id)} className="shrink-0" aria-label="Close"><X className="w-4 h-4" /></button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}
