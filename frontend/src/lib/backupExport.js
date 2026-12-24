/** Words for a running export's progress, from the job's ``progress``. */
export function progressText(progress) {
  if (!progress || progress.step === 'database') return 'Saving the database...'
  const counts = `${progress.done.toLocaleString()} of ${progress.total.toLocaleString()}`
  if (progress.step === 'telemetry') return `Saving telemetry: ${counts} points`
  return `Saving files: ${counts}`
}
